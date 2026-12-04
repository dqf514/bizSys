"""OA 表单附件：安全上传、归属校验、绑定单据与受权下载。"""

import re
import uuid
from pathlib import Path
from urllib.parse import quote

from fastapi import UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.config import settings
from app.core.exceptions import BizException
from app.core.upload import read_upload_limited
from app.modules.auth.models import User
from app.modules.oa.models import OaAttachment, OaInstance
from app.modules.oa.schemas import FormFieldIn

ATTACHMENT_TYPES = {"file", "image", "smart_receipt"}
INLINE_TYPES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/bmp",
    "application/pdf",
}
MAGIC = {
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "gif": (b"GIF87a", b"GIF89a"),
    "webp": (b"RIFF",),
    "bmp": (b"BM",),
    "pdf": (b"%PDF-",),
    "zip": (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"),
}

#: OOXML（docx / xlsx / pptx）本质是 ZIP 包，必须含 `[Content_Types].xml`。
#: 旧实现对这三类 `magic=None` → **完全跳过内容校验**，把任意字节改个扩展名就能传上来。
OOXML_EXTS = frozenset({"docx", "xlsx", "pptx"})
OOXML_REQUIRED_ENTRY = "[Content_Types].xml"
#: 旧版 Office（doc / xls / ppt）是 OLE2 复合文档，固定 8 字节文件头。
OLE2_EXTS = frozenset({"doc", "xls", "ppt"})
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _verify_content(ext: str, data: bytes) -> None:
    """按扩展名校验文件内容（不通过抛 `GENERIC_PARAM`）。

    - 图片 / pdf / zip：文件头魔数；
    - docx / xlsx / pptx：ZIP 魔数 **且** 能被 zipfile 打开 **且** 含 `[Content_Types].xml`
      （只验 `PK\\x03\\x04` 不够 —— 任意 zip 都能过）；
    - doc / xls / ppt：OLE2 复合文档文件头。
    """
    import io
    import zipfile

    if ext in OOXML_EXTS:
        if not data.startswith(MAGIC["zip"]):
            raise BizException(R.GENERIC_PARAM, "文件内容与扩展名不符")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            raise BizException(R.GENERIC_PARAM, "文件内容与扩展名不符（不是合法的 Office 文档）") from exc
        if OOXML_REQUIRED_ENTRY not in names:
            raise BizException(R.GENERIC_PARAM, "文件内容与扩展名不符（缺少 OOXML 结构）")
        return
    if ext in OLE2_EXTS:
        if not data.startswith(OLE2_MAGIC):
            raise BizException(R.GENERIC_PARAM, "文件内容与扩展名不符")
        return
    magic = MAGIC.get(ext)
    if magic and not any(data.startswith(signature) for signature in magic):
        raise BizException(R.GENERIC_PARAM, "文件内容与扩展名不符")


def attachment_policy() -> dict:
    return {
        "maxMb": settings.upload_max_mb,
        "extensions": sorted(settings.upload_ext_set),
        "accept": ",".join(f".{ext}" for ext in sorted(settings.upload_ext_set)),
    }


def save_attachment(db: Session, file: UploadFile, user: User, image_only: bool = False) -> OaAttachment:
    original = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not original:
        raise BizException(R.GENERIC_PARAM, "请选择文件")
    ext = original.rsplit(".", 1)[-1].lower() if "." in original else ""
    if ext not in settings.upload_ext_set:
        raise BizException(R.GENERIC_PARAM, f"不支持的文件类型：{ext or '无扩展名'}")
    if image_only and ext not in {"jpg", "jpeg", "png", "gif", "webp", "bmp"}:
        raise BizException(R.GENERIC_PARAM, "图片控件仅支持 jpg/jpeg/png/gif/webp/bmp")
    data = read_upload_limited(file, settings.upload_max_mb * 1024 * 1024)
    if not data:
        raise BizException(R.GENERIC_PARAM, "文件为空")
    _verify_content(ext, data)

    storage_name = f"{uuid.uuid4().hex}.{ext}"
    root = Path(settings.upload_dir).resolve() / "oa"
    root.mkdir(parents=True, exist_ok=True)
    target = root / storage_name
    target.write_bytes(data)
    row = OaAttachment(
        storage_name=storage_name,
        file_name=original[:255],
        content_type=(file.content_type or "application/octet-stream")[:128],
        size=len(data),
        uploader_id=user.id,
        create_by=user.id,
    )
    db.add(row)
    db.flush()
    return row


def attachment_out(row: OaAttachment) -> dict:
    return {
        "id": row.id,
        "name": row.file_name,
        "url": f"/api/v1/oa/attachments/{row.id}",
        "size": row.size,
        "contentType": row.content_type,
        "instanceId": row.instance_id,
    }


def _iter_attachment_values(fields: list[FormFieldIn], data: dict):
    for field in fields:
        if field.type in ATTACHMENT_TYPES and field.key:
            yield field.label, data.get(field.key)
        if field.type == "table" and field.key:
            columns = [c for c in field.columns if c.type in ATTACHMENT_TYPES]
            if not columns:
                continue
            rows = data.get(field.key)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                for column in columns:
                    yield f"{field.label}·{column.label}", row.get(column.key)


def bind_attachments(db: Session, fields: list[FormFieldIn], data: dict, user: User, instance: OaInstance) -> None:
    """只允许绑定本人尚未使用的新附件，阻止把他人附件 ID 塞进申请单。"""
    for label, value in _iter_attachment_values(fields, data):
        if not isinstance(value, list):
            continue
        for item in value:
            if not isinstance(item, dict) or not isinstance(item.get("id"), int):
                continue
            row = db.get(OaAttachment, item["id"])
            if (
                not row
                or row.deleted
                or (row.uploader_id != user.id and row.instance_id != instance.id)
                or row.instance_id not in (None, instance.id)
            ):
                raise BizException(R.AUTH_FORBIDDEN, f"{label} 含无权使用或已绑定的附件", http_status=403)
            row.instance_id = instance.id
            item.update(attachment_out(row))


def remove_unbound_attachment(db: Session, attachment_id: int, user: User) -> None:
    """删除尚未绑定单据的附件。

    P2：软删走 `recycle.soft_delete`（B11「所有删除动作都有回收体系」）——
    旧实现直接 `row.deleted = 1`，不进回收站、不可恢复。
    注意：磁盘文件仍**立即 unlink**（与全站「软删即删盘」的历史口径一致，
    回收站恢复后拿不回文件，已在 `recycle.py` 的已知边界里标注）。
    """
    from app.common import recycle

    row = db.get(OaAttachment, attachment_id)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if row.uploader_id != user.id or row.instance_id is not None:
        raise BizException(R.AUTH_FORBIDDEN, "仅上传人可删除尚未提交的附件", http_status=403)
    recycle.soft_delete(db, OaAttachment, row, user=user, module="oa", resource="OaAttachment")
    target = Path(settings.upload_dir).resolve() / "oa" / row.storage_name
    if target.is_file():
        target.unlink()


def attachment_response(db: Session, attachment_id: int, user: User) -> FileResponse:
    from app.modules.oa import service as oa_service

    row = db.get(OaAttachment, attachment_id)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "附件不存在")
    allowed = row.uploader_id == user.id
    if not allowed and row.instance_id:
        instance = db.get(OaInstance, row.instance_id)
        allowed = bool(instance and not instance.deleted and oa_service._can_view(db, instance, user))
    if not allowed:
        raise BizException(R.AUTH_FORBIDDEN, "无权访问该附件", http_status=403)
    target = Path(settings.upload_dir).resolve() / "oa" / row.storage_name
    if not target.is_file() or not re.fullmatch(r"[a-f0-9]{32}\.[a-z0-9]{1,8}", row.storage_name):
        raise BizException(R.GENERIC_NOT_FOUND, "附件文件不存在")
    content_type = row.content_type if row.content_type in INLINE_TYPES else "application/octet-stream"
    disposition = "inline" if content_type in INLINE_TYPES else "attachment"
    return FileResponse(
        target,
        media_type=content_type,
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row.file_name)}",
            "X-Content-Type-Options": "nosniff",
        },
    )
