"""反馈截图：安全上传（仅图片 + 魔数校验）、归属绑定与受权下载。

复用 OA 附件的口径（`oa/attachments.py`）：扩展名白名单 → 分块限长读取 →
**文件头魔数校验**（防止改扩展名上传任意字节）→ UUID 存储名 → 下载走归属鉴权 +
`X-Content-Type-Options: nosniff`。区别是这里**只收图片**（反馈场景就是截图）。
"""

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
from app.core.upload import max_upload_bytes, read_upload_limited
from app.modules.auth.models import User
from app.modules.feedback import service as svc
from app.modules.feedback.models import FeedbackAttachment
from app.modules.oa import attachments as oa_att

#: 允许的截图格式（与 `oa/attachments.py::MAGIC` 的图片子集一致）
IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "gif", "webp", "bmp"})
#: 单张截图上限（MB）。截图不该有 50MB，取 `min(系统上限, 10)`。
MAX_SCREENSHOT_MB = 10
INLINE_TYPES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp", "image/bmp"})
_STORAGE_RE = re.compile(r"[a-f0-9]{32}\.[a-z0-9]{1,8}")
UPLOAD_SUBDIR = "feedback"


def max_mb() -> int:
    return max(1, min(int(settings.upload_max_mb or MAX_SCREENSHOT_MB), MAX_SCREENSHOT_MB))


def attachment_policy() -> dict:
    exts = sorted(IMAGE_EXTS & settings.upload_ext_set) or sorted(IMAGE_EXTS)
    return {
        "maxMb": max_mb(),
        "extensions": exts,
        "accept": ",".join(f".{ext}" for ext in exts),
    }


def save_screenshot(db: Session, file: UploadFile, user: User) -> FeedbackAttachment:
    original = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not original:
        raise BizException(R.GENERIC_PARAM, "请选择图片")
    ext = original.rsplit(".", 1)[-1].lower() if "." in original else ""
    if ext not in IMAGE_EXTS or ext not in settings.upload_ext_set:
        raise BizException(R.GENERIC_PARAM, "仅支持 jpg/jpeg/png/gif/webp/bmp 格式的截图")
    data = read_upload_limited(file, max_upload_bytes(max_mb()))
    if not data:
        raise BizException(R.GENERIC_PARAM, "图片为空")
    oa_att._verify_content(ext, data)  # 文件头魔数：改扩展名传不上来

    storage_name = f"{uuid.uuid4().hex}.{ext}"
    root = Path(settings.upload_dir).resolve() / UPLOAD_SUBDIR
    root.mkdir(parents=True, exist_ok=True)
    (root / storage_name).write_bytes(data)
    row = FeedbackAttachment(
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


def attachment_out(row: FeedbackAttachment) -> dict:
    return {
        "id": row.id,
        "name": row.file_name,
        "url": f"/api/v1/feedback/attachments/{row.id}",
        "size": row.size,
        "contentType": row.content_type,
        "feedbackId": row.feedback_id,
        "replyId": row.reply_id,
    }


def remove_unbound(db: Session, attachment_id: int, user: User) -> None:
    """删除尚未绑定反馈单 / 回复的截图（仅上传人）。磁盘文件立即 unlink。"""
    from app.common import recycle

    row = db.get(FeedbackAttachment, attachment_id)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "截图不存在")
    if row.uploader_id != user.id or row.feedback_id is not None or row.reply_id is not None:
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "仅上传人可删除尚未提交的截图", http_status=403)
    recycle.soft_delete(db, FeedbackAttachment, row, user=user, module="feedback", resource="FeedbackAttachment")
    target = Path(settings.upload_dir).resolve() / UPLOAD_SUBDIR / row.storage_name
    if target.is_file():
        target.unlink()


def attachment_response(db: Session, attachment_id: int, user: User) -> FileResponse:
    row = db.get(FeedbackAttachment, attachment_id)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "截图不存在")
    if row.feedback_id:
        svc.assert_can_view(db, svc.load(db, row.feedback_id), user)
    elif row.uploader_id != user.id:
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "无权访问该截图", http_status=403)
    target = Path(settings.upload_dir).resolve() / UPLOAD_SUBDIR / row.storage_name
    if not target.is_file() or not _STORAGE_RE.fullmatch(row.storage_name):
        raise BizException(R.GENERIC_NOT_FOUND, "截图文件不存在")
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
