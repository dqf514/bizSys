"""全站统一附件（0.30.0）：一张 `sys_attachment` 表 + 一套校验 / 存储 / 归属 / 下载 / 删除口径。

背景：此前 7 个域各自实现了一遍附件（合同 / 往来单位 / 报告 / OA / 反馈 / 知识库 / AI 知识），
校验强度、删除语义、下载响应头、归属鉴权**四套口径互不一致**（有的只验扩展名不验内容、
有的软删即删盘、有的下载不带 `nosniff`、有的下载不校验父单据权限）。本模块把它们收成一份。

## 表设计

`sys_attachment` **不继承 `BaseModel`** —— 主键是复合键 `(domain, id)`：

- 存量附件 id 已被写进业务数据（`oa_instance.data` 的 JSON、`rpt_report.file_id` /
  `pdf_file_id`、`kb_document.file_id`、`kb_version.file_id`、`crm_customer.license_file_id`），
  全局重排 id 等于要求同步改写这些引用 —— 风险远大于收益。**按域保留原 id**，引用零改动。
- `id` 声明 `autoincrement=True`，并额外建一个 `id` 单列索引（MySQL 要求自增列必须是某个
  索引的首列）；迁移回填时显式写 id，自增计数器自动越过存量最大值，不会撞号。

归属是**多态列**（`owner_type` / `owner_id` + `ref_type` / `ref_id`），不建外键 —— 外键会让
回收站的 `_purge_children` 反向扫描、也会把 7 个域绑死在一张表上。

## 口径（七个域统一）

| 维度 | 口径 |
| --- | --- |
| 校验 | 扩展名白名单（域内可再收窄）+ **内容魔数**（图片/pdf/zip/OOXML/OLE2/rar/7z）；无签名格式跳过而非拒绝 |
| 存储 | `uploads/<storage_dir>/<uuid4hex>.<ext>`，`storage_name` 必须匹配守卫正则 |
| 归属 | 上传即归上传人；绑定单据时**拒绝他人附件、拒绝已绑定附件** |
| 下载 | `FileResponse` + `Content-Disposition` + `X-Content-Type-Options: nosniff`，鉴权由各域适配层负责 |
| 删除 | 一律 `recycle.soft_delete` 进回收站，**不再即时 unlink**（恢复后文件还在）；磁盘文件在**彻底删除**时才清 |

未纳入本模块的附件：招投标报名 / 投标附件（走门户上传的列路径）、访客与门户上传、用户头像。
"""

from __future__ import annotations

import hashlib
import io
import re
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core import response as R
from app.core.config import settings
from app.core.db import Base
from app.core.exceptions import BizException
from app.core.upload import max_upload_bytes, read_upload_limited

# ---- 域（= 主键的第一列，也是 uploads 下的默认子目录）----
DOMAIN_CONTRACT = "contract"
DOMAIN_PARTNER = "partner"
DOMAIN_REPORT = "report"
DOMAIN_OA = "oa"
DOMAIN_FEEDBACK = "feedback"
DOMAIN_KNOWLEDGE = "knowledge"
DOMAIN_AI = "ai"
#: 计量与校准（B1a）：证书 PDF / 图片，`owner_type="metrology_cert"`
DOMAIN_METROLOGY = "metrology"

#: 可直接内联展示的 content-type（其余一律按附件下载，防 XSS）
INLINE_TYPES = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
        "image/bmp",
        "application/pdf",
    }
)

#: 文件头魔数（扩展名 → 允许的文件头集合）
MAGIC: dict[str, tuple[bytes, ...]] = {
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "gif": (b"GIF87a", b"GIF89a"),
    "webp": (b"RIFF",),
    "bmp": (b"BM",),
    "pdf": (b"%PDF-",),
    "zip": (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"),
    "rar": (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00"),
    "7z": (b"7z\xbc\xaf\x27\x1c",),
}

#: OOXML（docx / xlsx / pptx）本质是 ZIP 包，必须含 `[Content_Types].xml`。
OOXML_EXTS = frozenset({"docx", "xlsx", "pptx"})
OOXML_REQUIRED_ENTRY = "[Content_Types].xml"
#: 旧版 Office（doc / xls / ppt）是 OLE2 复合文档，固定 8 字节文件头。
OLE2_EXTS = frozenset({"doc", "xls", "ppt"})
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

#: 存储名守卫：只允许 `uuid4hex` 或 `uuid4hex.ext`，杜绝 `../` 穿越
STORAGE_NAME_RE = re.compile(r"[a-f0-9]{32}(?:\.[a-z0-9]{1,8})?")
STORAGE_DIR_RE = re.compile(r"[a-z0-9_]{1,32}")


class Attachment(Base):
    """统一附件表（复合主键 `domain` + `id`，按域保留存量 id）。"""

    __tablename__ = "sys_attachment"
    __table_args__ = (
        # MySQL 要求自增列必须是某个索引的首列 —— 复合主键里 id 排第二，单列索引补位
        Index("ix_sys_attachment_id", "id"),
        Index("ix_sys_attachment_owner", "domain", "owner_type", "owner_id"),
        Index("ix_sys_attachment_ref", "domain", "ref_type", "ref_id"),
        Index("ix_sys_attachment_uploader", "uploader_id"),
        Index("ix_sys_attachment_storage", "storage_dir", "storage_name"),
    )

    domain: Mapped[str] = mapped_column(String(32), primary_key=True)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    #: 多态归属（`contract` / `customer` / `report` / `oa_instance` / `feedback` / `kb_document` / `ai_knowledge`）
    owner_type: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    owner_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    #: 二级引用（如反馈答复 `feedback_reply`）
    ref_type: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    ref_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    uploader_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    uploader_name: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    ext: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    storage_dir: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    storage_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    sort_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: 域内扩展字段（JSON 文本）。MySQL 的 TEXT **不能带 DEFAULT**，故 nullable + 应用层兜底
    extra: Mapped[str | None] = mapped_column(Text, nullable=True)
    create_time: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    create_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    update_time: Mapped[datetime | None] = mapped_column(DateTime, onupdate=func.now(), nullable=True)
    update_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    @property
    def is_deleted(self) -> bool:
        return bool(self.deleted)


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------


def clean_file_name(raw: str | None) -> str:
    """去掉路径成分的原始文件名（兼容 Windows 客户端上传的 `C:\\dir\\a.pdf`）。"""
    return (raw or "").replace("\\", "/").rsplit("/", 1)[-1].strip()


def ext_of(file_name: str) -> str:
    return file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""


def verify_content(ext: str, data: bytes, *, code: int = R.GENERIC_PARAM) -> None:
    """按扩展名校验文件内容（不通过抛 `code`）。

    - 图片 / pdf / zip / rar / 7z：文件头魔数；
    - docx / xlsx / pptx：ZIP 魔数 **且** 能被 zipfile 打开 **且** 含 `[Content_Types].xml`
      （只验 `PK\\x03\\x04` 不够 —— 任意 zip 都能过）；
    - doc / xls / ppt：OLE2 复合文档文件头；
    - 其余无固定签名的格式（txt / md / csv / rtf / wps / et / dps…）：**跳过**而不是拒绝。
    """
    ext = (ext or "").lower()
    if ext in OOXML_EXTS:
        if not data.startswith(MAGIC["zip"]):
            raise BizException(code, "文件内容与扩展名不符")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            raise BizException(code, "文件内容与扩展名不符（不是合法的 Office 文档）") from exc
        if OOXML_REQUIRED_ENTRY not in names:
            raise BizException(code, "文件内容与扩展名不符（缺少 OOXML 结构）")
        return
    if ext in OLE2_EXTS:
        if not data.startswith(OLE2_MAGIC):
            raise BizException(code, "文件内容与扩展名不符")
        return
    magic = MAGIC.get(ext)
    if magic and not any(data.startswith(signature) for signature in magic):
        raise BizException(code, "文件内容与扩展名不符")


def ensure_ext(
    file_name: str,
    allowed: set[str] | frozenset[str],
    *,
    code: int = R.GENERIC_PARAM,
    image_only: bool = False,
) -> str:
    """扩展名白名单校验，返回小写扩展名。"""
    ext = ext_of(file_name)
    if ext not in allowed:
        raise BizException(code, f"不支持的文件类型：{ext or '无扩展名'}")
    if image_only and ext not in {"jpg", "jpeg", "png", "gif", "webp", "bmp"}:
        raise BizException(code, "图片控件仅支持 jpg/jpeg/png/gif/webp/bmp")
    return ext


def read_upload(
    file: UploadFile,
    max_bytes: int | None = None,
    *,
    code: int = R.GENERIC_PARAM,
    message: str = "",
) -> bytes:
    """分块读取上传内容（内存峰值恒定 64KB），空文件直接拒绝。"""
    data = read_upload_limited(file, max_upload_bytes() if max_bytes is None else max_bytes, code=code, message=message)
    if not data:
        raise BizException(code, "文件为空")
    return data


def policy(allowed_ext: set[str] | frozenset[str], max_mb: int) -> dict:
    """下发给前端的附件策略（前端 `accept` 直接用 `accept` 字段）。"""
    exts = sorted({e.lower() for e in allowed_ext if e})
    return {"maxMb": max_mb, "extensions": exts, "accept": ",".join(f".{ext}" for ext in exts)}


# ---------------------------------------------------------------------------
# 存储
# ---------------------------------------------------------------------------


# 存储根目录缓存（`filehub.storage_root` 落 sys_config；写配置即失效，另有 15s TTL 兜底多进程）
_root_cache: tuple[float, Path] | None = None
_known_roots: set[Path] = set()  # 本进程配置过的所有存储根（切回默认根后仍能找到旧根里的文件）
_ROOT_CACHE_TTL = 15.0


def invalidate_root_cache() -> None:
    global _root_cache
    _root_cache = None


def current_storage_root(db=None) -> Path:
    """当前生效的存储根目录（文件管理设置里的 `filehub.storage_root` 优先，空则回落系统 `upload_dir`）。

    为 NAS 接入准备：NAS 挂载到宿主机目录后，管理员在「文件管理 → 文件设置」把存储根目录
    指到该挂载目录即可让新文件落 NAS；老文件读取时 `abs_path` 会回退默认 `upload_dir` 查找，
    切换目录不影响存量文件下载。
    """
    import time

    global _root_cache
    now = time.monotonic()
    if db is None and _root_cache is not None and now - _root_cache[0] < _ROOT_CACHE_TTL:
        return _root_cache[1]
    raw = ""
    try:
        from app.modules.settings.models import SysConfig

        def _q(session) -> str:
            return (
                session.scalar(
                    select(SysConfig.value).where(
                        SysConfig.key == "filehub.storage_root", SysConfig.deleted == 0
                    )
                )
                or ""
            )

        if db is not None:
            raw = _q(db)
        else:
            from app.core.db import SessionLocal

            with SessionLocal() as session:
                raw = _q(session)
    except Exception:  # noqa: BLE001 —— 配置读取异常不阻断文件读取，回落默认根
        raw = ""
    root = Path(raw.strip()).resolve() if raw.strip() else Path(settings.upload_dir).resolve()
    _known_roots.add(root)
    _known_roots.add(Path(settings.upload_dir).resolve())
    _root_cache = (now, root)
    return root


def upload_root() -> Path:
    return current_storage_root()


def new_storage_name(ext: str) -> str:
    return f"{uuid.uuid4().hex}.{ext}" if ext else uuid.uuid4().hex


def write_bytes(data: bytes, *, storage_dir: str, storage_name: str) -> Path:
    root = upload_root() / storage_dir
    root.mkdir(parents=True, exist_ok=True)
    target = root / storage_name
    target.write_bytes(data)
    return target


def abs_path(row: Attachment) -> Path:
    """附件绝对路径；存储名 / 目录名不合法时直接当「文件不存在」。"""
    if not STORAGE_DIR_RE.fullmatch(row.storage_dir or "") or not STORAGE_NAME_RE.fullmatch(row.storage_name or ""):
        raise BizException(R.GENERIC_NOT_FOUND, "附件文件不存在")
    cur_root = current_storage_root()
    roots: list[Path] = []
    for r in [cur_root, Path(settings.upload_dir).resolve(), *sorted(_known_roots, key=str)]:
        if r not in roots:
            roots.append(r)
    # 切换过存储根目录时优先取新根，找不到再回退默认根（存量文件不因切换根目录而丢失）
    for r in roots:
        candidate = r / row.storage_dir / row.storage_name
        if candidate.is_file():
            return candidate
    return roots[0] / row.storage_dir / row.storage_name


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# 读写
# ---------------------------------------------------------------------------


def create(
    db: Session,
    *,
    domain: str,
    data: bytes,
    file_name: str,
    content_type: str = "",
    uploader: Any = None,
    storage_dir: str | None = None,
    owner_type: str = "",
    owner_id: int | None = None,
    ref_type: str = "",
    ref_id: int | None = None,
    category: str = "",
    remark: str = "",
    sort_no: int = 0,
    extra: str = "",
    ext: str | None = None,
) -> Attachment:
    """落盘 + 登记一行附件（**不 commit**，由调用方 router 收口）。"""
    name = clean_file_name(file_name)
    if not name:
        raise BizException(R.GENERIC_PARAM, "请选择文件")
    ext = (ext_of(name) if ext is None else ext.lower())[:16]
    row = Attachment(
        domain=domain,
        owner_type=owner_type,
        owner_id=owner_id,
        ref_type=ref_type,
        ref_id=ref_id,
        uploader_id=getattr(uploader, "id", None),
        uploader_name=(getattr(uploader, "name", "") or "")[:64],
        file_name=name[:255],
        ext=ext,
        content_type=(content_type or "application/octet-stream")[:128],
        size=len(data),
        storage_dir=storage_dir or domain,
        storage_name=new_storage_name(ext),
        sha256=sha256_of(data),
        category=category[:32],
        remark=remark[:500],
        sort_no=sort_no,
        extra=extra or None,
        create_by=getattr(uploader, "id", None),
    )
    write_bytes(data, storage_dir=row.storage_dir, storage_name=row.storage_name)
    db.add(row)
    db.flush()
    return row


def save_upload(
    db: Session,
    file: UploadFile,
    *,
    domain: str,
    allowed_ext: set[str] | frozenset[str],
    uploader: Any = None,
    max_bytes: int | None = None,
    image_only: bool = False,
    code: int = R.GENERIC_PARAM,
    storage_dir: str | None = None,
    owner_type: str = "",
    owner_id: int | None = None,
    category: str = "",
    remark: str = "",
) -> Attachment:
    """上传端点的统一入口：文件名清洗 → 扩展名白名单 → 分块读 → 内容魔数 → 落盘登记。"""
    name = clean_file_name(file.filename)
    if not name:
        raise BizException(code, "请选择文件")
    ext = ensure_ext(name, allowed_ext, code=code, image_only=image_only)
    data = read_upload(file, max_bytes, code=code)
    verify_content(ext, data, code=code)
    return create(
        db,
        domain=domain,
        data=data,
        file_name=name,
        content_type=file.content_type or "",
        uploader=uploader,
        storage_dir=storage_dir,
        owner_type=owner_type,
        owner_id=owner_id,
        category=category,
        remark=remark,
        ext=ext,
    )


def get(db: Session, domain: str, attachment_id: int) -> Attachment | None:
    row = db.get(Attachment, (domain, int(attachment_id)))
    if row is None or row.deleted:
        return None
    return row


def require(
    db: Session,
    domain: str,
    attachment_id: int,
    *,
    code: int = R.GENERIC_NOT_FOUND,
    message: str = "附件不存在",
) -> Attachment:
    row = get(db, domain, attachment_id)
    if row is None:
        raise BizException(code, message)
    return row


def list_of(
    db: Session,
    domain: str,
    *,
    owner_type: str | None = None,
    owner_id: int | None = None,
    ref_type: str | None = None,
    ref_id: int | None = None,
    category: str | None = None,
) -> list[Attachment]:
    """按归属列查询（`deleted = 0`），排序固定 `sort_no, id`。"""
    stmt = select(Attachment).where(Attachment.domain == domain, Attachment.deleted == 0)
    if owner_type is not None:
        stmt = stmt.where(Attachment.owner_type == owner_type)
    if owner_id is not None:
        stmt = stmt.where(Attachment.owner_id == owner_id)
    if ref_type is not None:
        stmt = stmt.where(Attachment.ref_type == ref_type)
    if ref_id is not None:
        stmt = stmt.where(Attachment.ref_id == ref_id)
    if category is not None:
        stmt = stmt.where(Attachment.category == category)
    return list(db.scalars(stmt.order_by(Attachment.sort_no, Attachment.id)).all())


def map_of(db: Session, domain: str, owner_type: str, owner_ids: list[int]) -> dict[int, list[Attachment]]:
    """批量取归属映射（列表页避免 N+1）。"""
    if not owner_ids:
        return {}
    stmt = (
        select(Attachment)
        .where(
            Attachment.domain == domain,
            Attachment.deleted == 0,
            Attachment.owner_type == owner_type,
            Attachment.owner_id.in_(owner_ids),
        )
        .order_by(Attachment.sort_no, Attachment.id)
    )
    out: dict[int, list[Attachment]] = {}
    for row in db.scalars(stmt).all():
        out.setdefault(int(row.owner_id or 0), []).append(row)
    return out


def bind(
    db: Session,
    rows: list[Attachment],
    *,
    owner_type: str,
    owner_id: int,
    user: Any = None,
    ref_type: str = "",
    ref_id: int | None = None,
    require_uploader: bool = True,
    allow_same_owner: bool = True,
    code: int = R.AUTH_FORBIDDEN,
    label: str = "附件",
) -> None:
    """把「未绑定的上传件」绑到单据上。

    拒绝三种越权：别人的附件、已绑到别的单据的附件、已绑到本单据但不是本人上传的附件
    （`allow_same_owner=False` 时连"本单据已有的附件"也不许重新绑定）。
    """
    uid = getattr(user, "id", None)
    for row in rows:
        same_owner = row.owner_type == owner_type and row.owner_id == owner_id
        if row.owner_type and row.owner_id is not None and not (same_owner and allow_same_owner):
            raise BizException(code, f"{label} 含已绑定的附件", http_status=403)
        if require_uploader and uid is not None and row.uploader_id not in (None, uid) and not same_owner:
            raise BizException(code, f"{label} 含无权使用的附件", http_status=403)
        row.owner_type = owner_type
        row.owner_id = owner_id
        if ref_type:
            row.ref_type = ref_type
            row.ref_id = ref_id
        row.update_time = datetime.now()
    if rows:
        db.flush()


# ---------------------------------------------------------------------------
# 输出 / 下载
# ---------------------------------------------------------------------------


def base_out(row: Attachment, url: str) -> dict:
    return {
        "id": row.id,
        "name": row.file_name,
        "url": url,
        "size": row.size,
        "contentType": row.content_type,
    }


def file_response(row: Attachment, *, inline: bool = False) -> FileResponse:
    """统一下载响应：守卫存储名 + `nosniff` + UTF-8 文件名。"""
    target = abs_path(row)
    if not target.is_file():
        raise BizException(R.GENERIC_NOT_FOUND, "附件文件不存在")
    content_type = row.content_type or "application/octet-stream"
    disposition = "inline" if inline and content_type in INLINE_TYPES else "attachment"
    return FileResponse(
        target,
        media_type=content_type,
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row.file_name)}",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ---------------------------------------------------------------------------
# 删除（回收站 + 彻底删除时删盘）
# ---------------------------------------------------------------------------


def soft_delete(
    db: Session,
    row: Attachment,
    *,
    user: Any = None,
    module: str = "",
    resource: str = "Attachment",
) -> Any:
    """软删进回收站 —— **不删磁盘文件**（回收站恢复后文件必须还在）。"""
    from app.common import recycle

    return recycle.soft_delete(
        db,
        Attachment,
        row,
        user=user,
        title=row.file_name,
        module=module or row.domain,
        resource=resource,
        meta={"domain": row.domain},
    )


def unlink_quietly(row: Attachment) -> None:
    try:
        path = abs_path(row)
    except BizException:
        return
    if path.is_file():
        try:
            path.unlink()
        except OSError:  # noqa: PERF203 - 删盘失败不阻断业务（行已删，残留文件由清库兜底）
            pass


def purge_attachment(db: Session, row_id: int, domain: str = "") -> None:
    """彻底删除钩子：先删磁盘文件，行本身由 `recycle.purge_entry` 删除。"""
    row = None
    if domain:
        row = db.get(Attachment, (domain, int(row_id)))
    if row is None:
        row = db.scalars(select(Attachment).where(Attachment.id == int(row_id)).limit(1)).first()
    if row is not None:
        unlink_quietly(row)


def register_purge_hook() -> None:
    from app.common import recycle

    recycle.register_purge_hook("sys_attachment", purge_attachment)


register_purge_hook()

__all__ = [
    "DOMAIN_AI",
    "DOMAIN_CONTRACT",
    "DOMAIN_FEEDBACK",
    "DOMAIN_KNOWLEDGE",
    "DOMAIN_OA",
    "DOMAIN_PARTNER",
    "DOMAIN_REPORT",
    "INLINE_TYPES",
    "Attachment",
    "abs_path",
    "base_out",
    "bind",
    "clean_file_name",
    "create",
    "ensure_ext",
    "ext_of",
    "file_response",
    "get",
    "list_of",
    "map_of",
    "new_storage_name",
    "policy",
    "purge_attachment",
    "read_upload",
    "register_purge_hook",
    "require",
    "save_upload",
    "sha256_of",
    "soft_delete",
    "unlink_quietly",
    "upload_root",
    "verify_content",
    "write_bytes",
]
