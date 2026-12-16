"""数模资产与 CAM 域路由（模型中心 0.36.0）。

三类单据的九件套（列表 / 计数 / 元数据 / 导出 / 详情 / 新建 / 编辑 / 删除 / 流转）由
`modelcenter/ledger.py::register_routes` 装配；这里额外提供数模文件的**上传 / 下载**。

数模文件**不走统一附件**（GB 级，且要保留版本链与校验和）：落 `uploads/digital_asset/`，
软删不删盘，回收站彻底删除时由 `recycle.register_purge_hook("das_asset_file", …)` 清盘。
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.core import response as R
from app.core.config import settings
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.digitalasset import service as svc
from app.modules.digitalasset.flows import ASSET_FILE_FLOW, SCAN_FLOW, TOOLPATH_FLOW
from app.modules.digitalasset.models import AssetFile, CamToolpath, ScanCheck
from app.modules.modelcenter.ledger import Ledger, load, register_routes

router = APIRouter(prefix="/digitalasset", tags=["数模资产与 CAM"], route_class=EnvelopeRoute)

#: 流式读文件 / 算校验和的分块大小
_CHUNK = 1024 * 1024


def _storage_root() -> Path:
    return (Path(settings.upload_dir) / svc.ASSET_STORAGE_DIR).resolve()


def _resolve_stored(path: str) -> Path:
    """把库里存的相对路径解析成绝对路径，并强制它落在数模目录内。"""
    root = _storage_root()
    target = (Path(settings.upload_dir) / path).resolve()
    if root != target and root not in target.parents:
        raise BizException(R.DIGITAL_ASSET_FILE_INVALID, "数模文件路径非法")
    return target


# ---------------- 数模上传 / 下载（必须声明在九件套之前） ----------------


@router.post("/asset-files/upload", name="digitalasset_asset_file_upload")
async def upload_asset_file(
    request: Request,
    file: UploadFile = File(...),
    asset_id: str = Form(...),
    revision_no: str = Form(...),
    current: User = Depends(require_perm("digitalasset:assetFile:edit")),
    db: Session = Depends(get_db),
):
    """把数模文件挂到已建好的版本行上（multipart 字段用 snake_case，本仓惯例）。

    只允许挂到**草稿**行 —— 已确认 / 已冻结的版本不允许换文件（版本链的意义就在这里）。
    """
    row = db.scalar(
        select(AssetFile).where(
            AssetFile.asset_id == asset_id.strip(),
            AssetFile.revision_no == revision_no.strip(),
            AssetFile.deleted == 0,
        )
    )
    if row is None:
        raise BizException(R.DIGITAL_ASSET_NOT_FOUND, f"数模 {asset_id} 的版本 {revision_no} 不存在")
    if row.status != "draft":
        raise BizException(R.DIGITAL_ASSET_INVALID_STATE, "只有草稿状态的版本可以上传 / 替换数模文件")

    raw_name = Path(file.filename or "").name
    # 0.58.0：白名单/大小走全站上传设置中心（digital_asset 模块，未配置时回落数模专用环境变量）
    from app.common import upload_policy

    _da_p = upload_policy.resolve(db, "digital_asset")
    ext = Path(raw_name).suffix.lower().lstrip(".")
    if not ext or ext not in _da_p.allowed_ext:
        raise BizException(
            R.DIGITAL_ASSET_FILE_INVALID,
            f"不支持的数模格式：{ext or '（无扩展名）'}（可选：{'、'.join(sorted(_da_p.allowed_ext))}）",
        )

    root = _storage_root()
    root.mkdir(parents=True, exist_ok=True)
    storage_name = f"{uuid.uuid4().hex}.{ext}"
    target = root / storage_name
    limit = int(_da_p.max_mb) * 1024 * 1024
    digest = hashlib.sha256()
    size = 0
    try:
        with target.open("wb") as out:
            while True:
                chunk = await file.read(_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise BizException(
                        R.DIGITAL_ASSET_FILE_INVALID,
                        f"数模文件超过上限 {_da_p.max_mb} MB",
                    )
                digest.update(chunk)
                out.write(chunk)
    except BizException:
        target.unlink(missing_ok=True)
        raise
    except OSError as exc:
        target.unlink(missing_ok=True)
        raise BizException(R.DIGITAL_ASSET_FILE_INVALID, f"数模文件写入失败：{exc}") from exc

    # 替换文件时旧文件**不删盘**（版本链里可能还有别处引用），留给回收站 / 清库处理
    row.file_path = f"{svc.ASSET_STORAGE_DIR}/{storage_name}"
    row.file_name = raw_name[:255]
    row.file_size_mb = round(size / 1024 / 1024, 2)
    row.checksum_sha256 = digest.hexdigest()
    row.update_by = current.id
    row.version = int(row.version or 0) + 1
    db.flush()
    audit(
        db,
        user_id=current.id,
        module="digitalasset",
        action="digitalasset_asset_file_upload",
        biz_type=ASSET_FILE_FLOW.code,
        biz_id=row.id,
        detail={"assetId": row.asset_id, "revisionNo": row.revision_no, "size": size, "sha256": row.checksum_sha256},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return svc.asset_file_out(row)


@router.get("/asset-files/{rid}/download", name="digitalasset_asset_file_download")
def download_asset_file(
    rid: int,
    current: User = Depends(require_perm("digitalasset:assetFile:export")),
    db: Session = Depends(get_db),
):
    """下载数模文件（带归属鉴权，路径必须落在数模目录内）。"""
    row = load(db, _ASSET_LEDGER, rid)
    if not row.file_path:
        raise BizException(R.DIGITAL_ASSET_FILE_INVALID, "该版本尚未上传数模文件")
    target = _resolve_stored(row.file_path)
    if not target.is_file():
        raise BizException(R.DIGITAL_ASSET_FILE_INVALID, "数模文件不存在或已被清理")
    filename = row.file_name or f"{row.asset_id}_{row.revision_no}{target.suffix}"
    # `filename=` 由 Starlette 按 RFC 5987 编码；这里只补 nosniff
    return FileResponse(
        target,
        filename=filename,
        media_type="application/octet-stream",
        headers={"X-Content-Type-Options": "nosniff"},
    )


# ---------------- 三类单据的九件套 ----------------

_ASSET_LEDGER = Ledger(
    model=AssetFile,
    flow=ASSET_FILE_FLOW,
    path="/asset-files",
    perm_prefix="digitalasset:assetFile",
    module="digitalasset",
    audit_prefix="digitalasset_asset_file",
    not_found=R.DIGITAL_ASSET_NOT_FOUND,
    invalid_state=R.DIGITAL_ASSET_INVALID_STATE,
    out=svc.asset_file_out,
    fields=svc.ASSET_FILE_FIELDS,
    create=svc.create_asset_file,
    update=svc.update_asset_file,
    guard_delete=svc.guard_asset_file_delete,
    locked_states=("frozen", "void"),
    search_cols=("asset_id", "revision_no", "project_no", "change_reason", "file_name"),
    filter_cols=frozenset({"project_no", "source_format", "encrypted_flag", "asset_id"}),
    range_cols=frozenset({"create_time"}),
    export_cols=(
        {"key": "assetId", "label": "资产码", "width": 18},
        {"key": "revisionNo", "label": "版本号", "width": 10},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "sourceFormat", "label": "源格式", "width": 12},
        {"key": "fileSizeMb", "label": "大小(MB)", "width": 12},
        {"key": "checksumSha256", "label": "校验和", "width": 30},
        {"key": "parentRevision", "label": "父版本", "width": 10},
        {"key": "changeReason", "label": "变更原因", "width": 30},
        {"key": "encryptedFlag", "label": "加密", "width": 8},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="数模资产",
)

_TOOLPATH_LEDGER = Ledger(
    model=CamToolpath,
    flow=TOOLPATH_FLOW,
    path="/cam-toolpaths",
    perm_prefix="digitalasset:toolpath",
    module="digitalasset",
    audit_prefix="digitalasset_toolpath",
    not_found=R.DIGITAL_ASSET_NOT_FOUND,
    invalid_state=R.DIGITAL_ASSET_INVALID_STATE,
    out=svc.toolpath_out,
    fields=svc.TOOLPATH_FIELDS,
    create=svc.create_toolpath,
    update=svc.update_toolpath,
    locked_states=("released", "void"),
    search_cols=("toolpath_no", "asset_id", "machine_id", "tool_no", "post_version"),
    filter_cols=frozenset({"asset_id", "machine_id", "tool_no", "fixture_id"}),
    range_cols=frozenset({"create_time"}),
    export_cols=(
        {"key": "toolpathNo", "label": "刀路编号", "width": 18},
        {"key": "assetId", "label": "数模资产码", "width": 18},
        {"key": "assetRevision", "label": "版本号", "width": 10},
        {"key": "machineId", "label": "机台", "width": 14},
        {"key": "toolNo", "label": "刀具", "width": 14},
        {"key": "travelLimitCheck", "label": "行程校验", "width": 12},
        {"key": "collisionCheck", "label": "碰撞校验", "width": 12},
        {"key": "overcutCheck", "label": "过切校验", "width": 12},
        {"key": "postVersion", "label": "后处理版本", "width": 16},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="CAM刀路",
)

_SCAN_LEDGER = Ledger(
    model=ScanCheck,
    flow=SCAN_FLOW,
    path="/scan-checks",
    perm_prefix="digitalasset:scan",
    module="digitalasset",
    audit_prefix="digitalasset_scan",
    not_found=R.DIGITAL_ASSET_NOT_FOUND,
    invalid_state=R.DIGITAL_ASSET_INVALID_STATE,
    out=svc.scan_out,
    fields=svc.SCAN_FIELDS,
    create=svc.create_scan,
    update=svc.update_scan,
    locked_states=("done",),
    search_cols=("scan_no", "project_no", "asset_id", "inspector"),
    filter_cols=frozenset({"project_no", "asset_id", "scan_device", "result"}),
    range_cols=frozenset({"create_time"}),
    export_cols=(
        {"key": "scanNo", "label": "扫描单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "assetId", "label": "数模资产码", "width": 18},
        {"key": "assetRevision", "label": "版本号", "width": 10},
        {"key": "scanDevice", "label": "扫描设备", "width": 14},
        {"key": "deviationMax", "label": "最大偏差(mm)", "width": 14},
        {"key": "pointCount", "label": "点数", "width": 12},
        {"key": "inspector", "label": "检验人", "width": 12},
        {"key": "result", "label": "比对结论", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="扫描比对",
)

register_routes(router, _ASSET_LEDGER)
register_routes(router, _TOOLPATH_LEDGER)
register_routes(router, _SCAN_LEDGER)


# ---------------- 回收站彻底删除时清盘 ----------------


def _purge_asset_file(db: Session, row_id: int, domain: str = "") -> None:
    """回收站彻底删除数模行时删掉磁盘文件（软删不删盘 —— 恢复后文件还在）。

    钩子签名 `(db, row_id, domain="")`；此时行还没被 `purge_entry` 删掉，仍可读到 `file_path`。
    """
    row = db.get(AssetFile, row_id)
    path = (getattr(row, "file_path", "") or "").strip() if row is not None else ""
    if not path:
        return
    try:
        target = _resolve_stored(path)
    except BizException:
        return
    target.unlink(missing_ok=True)


recycle.register_purge_hook("das_asset_file", _purge_asset_file)
