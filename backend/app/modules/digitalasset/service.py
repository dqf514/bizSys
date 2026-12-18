"""数模资产与 CAM 域的业务规则（模型中心 0.36.0）。

**service 不 commit**（事务边界在 router）；首参是同步 `Session`。

三类单据的写入规则：

- **数模资产**：`asset_id` 不传则自动取 `AF` 号；唯一键是 `(asset_id, revision_no)`
  —— **资产码跨版本共用**，所以不能只校验资产码；`file_path` 必须是相对路径且不含 `..`
  （落盘根目录由上传端点决定，这里只防穿越）。
- **刀路**：`toolpath_no` 手填必填；引用数模时 `(asset_id, asset_revision)` 组合必须存在。
- **扫描比对**：`scan_no` 自动取 `SM` 号；引用数模同理；单号不允许改。

删除保护：数模资产被刀路 / 扫描比对 / 增材任务 / 销毁单引用时**禁删**（后两张表由后续
批次落地，表不存在时跳过 —— 与产能看板的降级同口径）。
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.digitalasset.flows import ASSET_FILE_FLOW, SCAN_FLOW, TOOLPATH_FLOW
from app.modules.digitalasset.models import AssetFile, CamToolpath, ScanCheck
from app.modules.modelcenter import refs
from app.modules.modelcenter.crud import apply_values, assert_unique, bump, check_relative_path
from app.modules.modelcenter.fieldspec import Field, validate_fields
from app.modules.modelcenter.ledger import out_base
from app.modules.modelcenter.numbers import next_unique_no

SOURCE_FORMATS = {"alias": "Alias", "catia": "CATIA", "step": "STEP", "stl": "STL", "pointcloud": "点云"}
CHECK_RESULTS = {"pass": "通过", "fail": "不通过", "unchecked": "未校验"}
YES_NO = {"yes": "是", "no": "否"}
SCAN_DEVICES = {"structured_light": "结构光", "laser": "激光", "blue_light": "蓝光", "cmm": "三坐标"}
SCAN_RESULTS = {"pass": "合格", "fail": "超差"}

#: 校验和与路径的长度上限（与模型列宽一致）
_SHA_LEN = 64
_PATH_LEN = 500

ASSET_FILE_FIELDS = (
    Field("asset_id", "数模资产码", max_len=64),
    Field("revision_no", "版本号", required=True, max_len=32),
    Field("project_no", "项目编号", ref="project", max_len=32),
    Field("source_format", "源格式", kind="select", required=True, options=SOURCE_FORMATS),
    Field("file_size_mb", "文件大小(MB)", kind="number"),
    Field("checksum_sha256", "校验和", max_len=_SHA_LEN),
    Field("parent_revision", "父版本号", max_len=32),
    Field("change_reason", "变更原因", kind="textarea"),
    Field("affected_cam", "受影响刀路", kind="textarea"),
    Field("encrypted_flag", "是否加密", kind="select", options=YES_NO),
    Field("file_path", "数模文件", max_len=_PATH_LEN),
    Field("file_name", "文件名", max_len=255),
    Field("remark", "备注", max_len=500),
)

TOOLPATH_FIELDS = (
    Field("toolpath_no", "刀路编号", required=True, max_len=64),
    Field("asset_id", "数模资产码", required=True, ref="asset", max_len=64),
    Field("asset_revision", "数模版本号", max_len=32),
    Field("fixture_id", "工装", kind="soft_ref", ref="fixture"),
    Field("machine_id", "机台", kind="soft_ref", required=True),
    Field("tool_no", "刀具", required=True, ref="tool", max_len=64),
    Field("stock_length", "毛坯长度", kind="number"),
    Field("travel_limit_check", "行程校验", kind="select", options=CHECK_RESULTS),
    Field("collision_check", "碰撞校验", kind="select", options=CHECK_RESULTS),
    Field("overcut_check", "过切校验", kind="select", options=CHECK_RESULTS),
    Field("simulation_time", "仿真时长", kind="number"),
    Field("post_version", "后处理版本", max_len=64),
    Field("nc_checksum", "NC 校验和", max_len=_SHA_LEN),
    Field("remark", "备注", max_len=500),
)

SCAN_FIELDS = (
    Field("scan_no", "扫描单号", max_len=32),
    Field("project_no", "项目编号", ref="project", max_len=32),
    Field("asset_id", "数模资产码", required=True, ref="asset", max_len=64),
    Field("asset_revision", "数模版本号", max_len=32),
    Field("scan_device", "扫描设备", kind="select", options=SCAN_DEVICES),
    Field("deviation_max", "最大偏差(mm)", kind="number"),
    Field("point_count", "点数", kind="int"),
    Field("report_path", "比对报告", max_len=_PATH_LEN),
    Field("inspector", "检验人", max_len=64),
    Field("result", "比对结论", kind="select", options=SCAN_RESULTS),
    Field("remark", "备注", max_len=500),
)


# ---------------- 出参 ----------------


def asset_file_out(row: AssetFile) -> dict:
    return out_base(
        row,
        ASSET_FILE_FLOW,
        {
            "assetId": row.asset_id,
            "revisionNo": row.revision_no,
            "projectNo": row.project_no or "",
            "sourceFormat": row.source_format or "",
            "fileSizeMb": float(row.file_size_mb) if row.file_size_mb is not None else None,
            "checksumSha256": row.checksum_sha256 or "",
            "parentRevision": row.parent_revision or "",
            "changeReason": row.change_reason or "",
            "affectedCam": row.affected_cam or "",
            "encryptedFlag": row.encrypted_flag or "",
            "filePath": row.file_path or "",
            "fileName": row.file_name or "",
            "remark": row.remark or "",
        },
    )


def toolpath_out(row: CamToolpath) -> dict:
    return out_base(
        row,
        TOOLPATH_FLOW,
        {
            "toolpathNo": row.toolpath_no,
            "assetId": row.asset_id,
            "assetRevision": row.asset_revision or "",
            "fixtureId": row.fixture_id or "",
            "machineId": row.machine_id or "",
            "toolNo": row.tool_no or "",
            "stockLength": float(row.stock_length) if row.stock_length is not None else None,
            "travelLimitCheck": row.travel_limit_check or "",
            "collisionCheck": row.collision_check or "",
            "overcutCheck": row.overcut_check or "",
            "simulationTime": float(row.simulation_time) if row.simulation_time is not None else None,
            "postVersion": row.post_version or "",
            "ncChecksum": row.nc_checksum or "",
            "remark": row.remark or "",
        },
    )


def scan_out(row: ScanCheck) -> dict:
    return out_base(
        row,
        SCAN_FLOW,
        {
            "scanNo": row.scan_no,
            "projectNo": row.project_no or "",
            "assetId": row.asset_id or "",
            "assetRevision": row.asset_revision or "",
            "scanDevice": row.scan_device or "",
            "deviationMax": float(row.deviation_max) if row.deviation_max is not None else None,
            "pointCount": row.point_count,
            "reportPath": row.report_path or "",
            "inspector": row.inspector or "",
            "result": row.result or "",
            "remark": row.remark or "",
        },
    )


# ---------------- 内部工具 ----------------


def _check_asset_revision(db: Session, asset_id: str, revision: str) -> None:
    """引用数模时「资产码 + 版本号」组合必须存在（资产码跨版本共用，光校验资产码不够）。"""
    if not revision:
        return
    if not refs.asset_revision_exists(db, asset_id, revision):
        raise BizException(R.DIGITAL_ASSET_REF_INVALID, f"数模 {asset_id} 的版本 {revision} 不存在")


#: 数模文件的落盘子目录（相对 `settings.upload_dir`）—— 下载端点据此做归属校验
ASSET_STORAGE_DIR = "digital_asset"


def _check_asset_path(path: str) -> None:
    """数模文件路径必须落在 `digital_asset/` 下（防「借数模下载端点读别的上传目录」）。"""
    if not path:
        return
    check_relative_path(path, code=R.DIGITAL_ASSET_FILE_INVALID, label="数模文件路径")
    if not path.replace("\\", "/").startswith(f"{ASSET_STORAGE_DIR}/"):
        raise BizException(R.DIGITAL_ASSET_FILE_INVALID, f"数模文件路径必须位于 {ASSET_STORAGE_DIR}/ 目录下")


# ---------------- 数模资产 ----------------


def create_asset_file(db: Session, data: dict, user: Any) -> AssetFile:
    values = validate_fields(
        db, ASSET_FILE_FIELDS, data, code=R.GENERIC_PARAM, ref_code=R.DIGITAL_ASSET_REF_INVALID
    )
    if values.get("parent_revision") and not str(values.get("change_reason") or "").strip():
        raise BizException(R.GENERIC_PARAM, "升级版本请填写变更原因")
    asset_id = (values.pop("asset_id", "") or "").strip() or next_unique_no(db, "asset_file", AssetFile, "asset_id")
    revision = (values.get("revision_no") or "").strip()
    dup = db.scalar(
        select(AssetFile.id).where(
            AssetFile.asset_id == asset_id, AssetFile.revision_no == revision, AssetFile.deleted == 0
        )
    )
    if dup:
        raise BizException(R.DIGITAL_ASSET_DUPLICATE, f"资产 {asset_id} 的版本 {revision} 已存在")
    _check_asset_path(values.get("file_path") or "")

    row = AssetFile(asset_id=asset_id, revision_no=revision, status="draft")
    apply_values(row, values, user, is_new=True)
    row.encrypted_flag = row.encrypted_flag or "no"
    db.add(row)
    db.flush()
    return row


def update_asset_file(db: Session, row: AssetFile, data: dict, user: Any) -> None:
    values = validate_fields(
        db, ASSET_FILE_FIELDS, data, code=R.GENERIC_PARAM, ref_code=R.DIGITAL_ASSET_REF_INVALID, partial=True
    )
    asset_id = (values.get("asset_id") or row.asset_id).strip()
    revision = (values.get("revision_no") or row.revision_no).strip()
    if (asset_id, revision) != (row.asset_id, row.revision_no):
        dup = db.scalar(
            select(AssetFile.id).where(
                AssetFile.asset_id == asset_id,
                AssetFile.revision_no == revision,
                AssetFile.deleted == 0,
                AssetFile.id != row.id,
            )
        )
        if dup:
            raise BizException(R.DIGITAL_ASSET_DUPLICATE, f"资产 {asset_id} 的版本 {revision} 已存在")
    _check_asset_path(values.get("file_path") or row.file_path or "")
    apply_values(row, values, user)
    row.asset_id = asset_id
    row.revision_no = revision
    bump(db, row)


def guard_asset_file_delete(db: Session, row: AssetFile) -> None:
    """被刀路 / 扫描比对 / 增材任务 / 销毁单引用的数模禁删。"""
    found: list[str] = []
    for table, label in (
        ("das_cam_toolpath", "刀路"),
        ("das_scan_check", "扫描比对"),
        ("mes_am_job", "增材任务"),
        ("ehs_destroy_record", "销毁单"),
    ):
        if not refs.table_exists(db, table):
            continue
        try:
            hit = db.execute(
                sa.text(f"SELECT 1 FROM {table} WHERE asset_id = :a AND deleted = 0 LIMIT 1"),
                {"a": row.asset_id},
            ).first()
        except Exception:  # noqa: BLE001 —— 列漂移时跳过该表的引用检查，不因别的批次没上线而 500
            continue
        if hit is not None:
            found.append(label)
    if found:
        raise BizException(
            R.DIGITAL_ASSET_INVALID_STATE,
            f"数模 {row.asset_id} 已被{'、'.join(found)}引用，不能删除",
        )


# ---------------- 刀路 ----------------


def create_toolpath(db: Session, data: dict, user: Any) -> CamToolpath:
    values = validate_fields(db, TOOLPATH_FIELDS, data, code=R.GENERIC_PARAM, ref_code=R.DIGITAL_ASSET_REF_INVALID)
    assert_unique(
        db, CamToolpath, "toolpath_no", values["toolpath_no"], code=R.DIGITAL_ASSET_DUPLICATE, label="刀路编号"
    )
    _check_asset_revision(db, values["asset_id"], values.get("asset_revision") or "")
    row = CamToolpath(status="draft")
    apply_values(row, values, user, is_new=True)
    for col in ("travel_limit_check", "collision_check", "overcut_check"):
        if not getattr(row, col):
            setattr(row, col, "unchecked")
    db.add(row)
    db.flush()
    return row


def update_toolpath(db: Session, row: CamToolpath, data: dict, user: Any) -> None:
    values = validate_fields(
        db, TOOLPATH_FIELDS, data, code=R.GENERIC_PARAM, ref_code=R.DIGITAL_ASSET_REF_INVALID, partial=True
    )
    if "toolpath_no" in values:
        assert_unique(
            db,
            CamToolpath,
            "toolpath_no",
            values["toolpath_no"],
            code=R.DIGITAL_ASSET_DUPLICATE,
            label="刀路编号",
            exclude_id=row.id,
        )
    _check_asset_revision(
        db, values.get("asset_id") or row.asset_id, values.get("asset_revision") or row.asset_revision or ""
    )
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 扫描比对 ----------------


def create_scan(db: Session, data: dict, user: Any) -> ScanCheck:
    values = validate_fields(db, SCAN_FIELDS, data, code=R.GENERIC_PARAM, ref_code=R.DIGITAL_ASSET_REF_INVALID)
    # 单号一律按编号规则自动发放（0.60.0：忽略客户端传来的编号；数模 asset_id 的
    # 「不传自动取 AF 号、编辑允许改」是 0.36.0 明示设计，不在此列）
    values.pop("scan_no", None)
    scan_no = next_unique_no(db, "scan_check", ScanCheck, "scan_no")
    assert_unique(db, ScanCheck, "scan_no", scan_no, code=R.DIGITAL_ASSET_DUPLICATE, label="扫描单号")
    _check_asset_revision(db, values["asset_id"], values.get("asset_revision") or "")
    check_relative_path(values.get("report_path") or "", code=R.DIGITAL_ASSET_FILE_INVALID, label="比对报告路径")
    row = ScanCheck(scan_no=scan_no, status="pending")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_scan(db: Session, row: ScanCheck, data: dict, user: Any) -> None:
    values = validate_fields(
        db, SCAN_FIELDS, data, code=R.GENERIC_PARAM, ref_code=R.DIGITAL_ASSET_REF_INVALID, partial=True
    )
    values.pop("scan_no", None)  # 单号不允许改
    _check_asset_revision(
        db, values.get("asset_id") or row.asset_id, values.get("asset_revision") or row.asset_revision or ""
    )
    check_relative_path(
        values.get("report_path") or row.report_path or "",
        code=R.DIGITAL_ASSET_FILE_INVALID,
        label="比对报告路径",
    )
    apply_values(row, values, user)
    bump(db, row)
