"""资产运维台账的业务规则（模型中心 0.37.0）。

**service 不 commit**（事务边界在 router）；首参是同步 `Session`。

六类台账的写入规则：

- **保养工单**：`MT` 自动取号；`end_date` / `delay_reason` 是可写字段（同时也是
  `complete` / `delay` 两条边的 `need`）。
- **计量校准 / 软件许可**：`calib_no` / `license_no` **手填、不发号**；`status` 是
  **台账生命周期**（`active` / `void`），**有效期一律读时算** —— 出参给 `statusHint`，
  **库里不落有效期状态**（`tests/test_status_hint.py` 守这条）。
- **工装夹具 / 铸铁平台**：编号手填；工装出参另给 `lifeRate` / `lifeHint`（读时算）。
- **转台作业**：`TT` 自动取号；`plate_no` 走硬引用（停用的平台不可引用）。

删除保护：被刀路引用的工装、被转台作业引用的平台禁删。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.asset.flows import (
    CALIBRATION_FLOW,
    FIXTURE_FLOW,
    MAINT_ORDER_FLOW,
    PLATE_LOG_FLOW,
    SOFTWARE_LICENSE_FLOW,
    TURNTABLE_JOB_FLOW,
)
from app.modules.asset.maint_models import Calibration, Fixture, MaintOrder, PlateLog, SoftwareLicense, TurntableJob
from app.modules.modelcenter import refs
from app.modules.modelcenter.crud import apply_values, assert_unique, bump, check_relative_path
from app.modules.modelcenter.fieldspec import Field, validate_fields
from app.modules.modelcenter.ledger import out_base
from app.modules.modelcenter.numbers import next_unique_no

# ---------------- 枚举（英文码 → 中文标签；界面文案走 i18n） ----------------

MAINT_ORDER_TYPES = {"maintain": "保养", "repair": "维修", "overhaul": "大修"}
CALIB_TYPES = {"internal": "内部校准", "external": "外部校准"}
CALIB_RESULTS = {"pass": "合格", "adjust": "调整后合格", "fail": "不合格"}
FIXTURE_TYPES = {"jig": "夹具", "fixture": "工装", "gauge": "检具", "template": "样板", "other": "其他"}
LICENSE_TYPES = {"perpetual": "永久", "subscription": "订阅", "trial": "试用"}

#: 到期前多少天算「即将到期」（`statusHint` 的 `due_soon` / `renew_due` 阈值）
DUE_SOON_DAYS = 30
#: 工装寿命用到多少比例算「接近额定」（`lifeHint` 的 `near_limit` 阈值）
LIFE_NEAR_RATIO = 0.9

_PATH_LEN = 500

# ---------------- 字段规格 ----------------

MAINT_ORDER_FIELDS = (
    Field("order_no", "保养单号", max_len=32),
    Field("equipment_no", "设备编号", ref="equipment", max_len=32),
    Field("order_type", "工单类型", kind="select", options=MAINT_ORDER_TYPES),
    Field("plan_date", "计划日期", kind="date"),
    Field("start_date", "开始日期", kind="date"),
    Field("end_date", "完成日期", kind="date"),
    Field("maintainer", "保养人", ref="person", max_len=64),
    Field("content", "保养/维修内容", kind="textarea"),
    Field("result", "完成情况", kind="textarea"),
    Field("cost", "费用", kind="number"),
    Field("delay_reason", "延迟原因", max_len=500),
    Field("remark", "备注", max_len=500),
)

CALIBRATION_FIELDS = (
    Field("calib_no", "校准证书号", required=True, max_len=64),
    Field("asset_no", "受校器具编号", max_len=64),
    Field("asset_name", "受校器具名称", max_len=128),
    Field("calib_type", "校准方式", kind="select", options=CALIB_TYPES),
    Field("agency", "校准机构", max_len=128),
    Field("calib_date", "校准日期", kind="date"),
    Field("valid_until", "有效期至", kind="date"),
    Field("cycle_days", "校准周期(天)", kind="int"),
    Field("result", "校准结论", kind="select", options=CALIB_RESULTS),
    Field("file_path", "证书文件", max_len=_PATH_LEN),
    Field("remark", "备注", max_len=500),
)

FIXTURE_FIELDS = (
    Field("fixture_no", "工装编号", required=True, max_len=64),
    Field("fixture_name", "工装名称", max_len=128),
    Field("fixture_type", "工装类型", kind="select", options=FIXTURE_TYPES),
    Field("part_no", "适用零件号", ref="part", max_len=64),
    Field("workshop", "所属车间", max_len=64),
    Field("location", "存放位置", max_len=128),
    Field("life_uses", "额定使用次数", kind="int"),
    Field("used_count", "已用次数", kind="int"),
    Field("last_verify_date", "上次验证日期", kind="date"),
    Field("next_verify_date", "下次验证日期", kind="date"),
    Field("remark", "备注", max_len=500),
)

SOFTWARE_LICENSE_FIELDS = (
    Field("license_no", "许可编号", required=True, max_len=64),
    Field("software_name", "软件名称", required=True, max_len=128),
    Field("sw_version", "软件版本号", max_len=64),
    Field("vendor", "供应商", max_len=128),
    Field("license_type", "许可类型", kind="select", options=LICENSE_TYPES),
    Field("seats", "授权席位数", kind="int"),
    Field("purchase_date", "采购日期", kind="date"),
    Field("expire_date", "到期日期", kind="date"),
    Field("cost", "费用", kind="number"),
    Field("owner", "责任人", ref="person", max_len=64),
    Field("equipment_no", "绑定设备", ref="equipment", max_len=32),
    Field("remark", "备注", max_len=500),
)

PLATE_LOG_FIELDS = (
    Field("plate_no", "平台编号", required=True, max_len=64),
    Field("plate_name", "平台名称", max_len=128),
    Field("spec", "规格尺寸", max_len=255),
    Field("workshop", "所属车间", max_len=64),
    Field("location", "安装位置", max_len=128),
    Field("precision_grade", "精度等级", max_len=16),
    Field("verify_date", "上次检定日期", kind="date"),
    Field("next_verify_date", "下次检定日期", kind="date"),
    Field("remark", "备注", max_len=500),
)

TURNTABLE_JOB_FIELDS = (
    Field("job_no", "作业单号", max_len=32),
    Field("project_no", "项目编号", ref="project", max_len=32),
    Field("part_no", "零件号", ref="part", max_len=64),
    Field("work_order_no", "关联工单号", ref="work_order", max_len=64),
    Field("plate_no", "所用平台", ref="plate", max_len=64),
    Field("job_date", "作业日期", kind="date"),
    Field("angle", "转角(度)", kind="number"),
    Field("operator", "操作人", ref="person", max_len=64),
    Field("duration_hours", "占用工时", kind="number"),
    Field("remark", "备注", max_len=500),
)


# ---------------- 内部工具 ----------------


def _f(value: Any) -> float | None:
    return float(value) if value is not None else None


def _d(value: Any) -> str:
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else (value or "")


def _validate(db: Session, fields: tuple[Field, ...], data: dict, *, partial: bool = False) -> dict:
    return validate_fields(
        db, fields, data, code=R.GENERIC_PARAM, ref_code=R.ASSET_MAINT_REF_INVALID, partial=partial
    )


def _doc_no(db: Session, values: dict, key: str, biz_type: str, model: Any, *, label: str) -> str:
    no = (values.pop(key, "") or "").strip() or next_unique_no(db, biz_type, model, key)
    assert_unique(db, model, key, no, code=R.ASSET_MAINT_DUPLICATE, label=label)
    return no


def _due_hint(until: Any, *, soon: str, overdue: str, ok: str) -> str:
    """有效期读时判定（**不落库**）：过期 → 即将到期 → 正常。"""
    if until is None:
        return ok
    today = date.today()
    if until < today:
        return overdue
    if until <= today + timedelta(days=DUE_SOON_DAYS):
        return soon
    return ok


def _referenced(db: Session, table: str, col: str, value: str, *, label: str, row_label: str) -> None:
    """被别的单据引用时禁删（表不存在 / 列漂移时跳过 —— 与产能看板的降级同口径）。"""
    if not value or not refs.table_exists(db, table):
        return
    try:
        hit = db.execute(
            sa.text(f"SELECT 1 FROM {table} WHERE {col} = :v AND deleted = 0 LIMIT 1"),
            {"v": value},
        ).first()
    except Exception:  # noqa: BLE001 —— 列漂移时跳过该表的引用检查
        return
    if hit is not None:
        raise BizException(R.ASSET_MAINT_INVALID_STATE, f"{row_label}「{value}」已被{label}引用，不能删除")


# ---------------- 出参 ----------------


def maint_order_out(row: MaintOrder) -> dict:
    return out_base(
        row,
        MAINT_ORDER_FLOW,
        {
            "orderNo": row.order_no,
            "equipmentNo": row.equipment_no or "",
            "orderType": row.order_type or "",
            "planDate": _d(row.plan_date),
            "startDate": _d(row.start_date),
            "endDate": _d(row.end_date),
            "maintainer": row.maintainer or "",
            "content": row.content or "",
            "result": row.result or "",
            "cost": _f(row.cost),
            "delayReason": row.delay_reason or "",
            "remark": row.remark or "",
        },
    )


def calibration_out(row: Calibration) -> dict:
    return out_base(
        row,
        CALIBRATION_FLOW,
        {
            "calibNo": row.calib_no,
            "assetNo": row.asset_no or "",
            "assetName": row.asset_name or "",
            "calibType": row.calib_type or "",
            "agency": row.agency or "",
            "calibDate": _d(row.calib_date),
            "validUntil": _d(row.valid_until),
            "cycleDays": row.cycle_days,
            "result": row.result or "",
            "filePath": row.file_path or "",
            # 有效期状态**读时算**，库里没有这一列
            "statusHint": _due_hint(row.valid_until, soon="due_soon", overdue="overdue", ok="valid"),
            "remark": row.remark or "",
        },
    )


def fixture_out(row: Fixture) -> dict:
    life = int(row.life_uses or 0)
    used = int(row.used_count or 0)
    if life <= 0:
        rate, hint = None, "ok"
    else:
        rate = round(used / life * 100, 1)
        if used > life:
            hint = "over_limit"
        elif used >= life * LIFE_NEAR_RATIO:
            hint = "near_limit"
        else:
            hint = "ok"
    return out_base(
        row,
        FIXTURE_FLOW,
        {
            "fixtureNo": row.fixture_no,
            "fixtureName": row.fixture_name or "",
            "fixtureType": row.fixture_type or "",
            "partNo": row.part_no or "",
            "workshop": row.workshop or "",
            "location": row.location or "",
            "lifeUses": life,
            "usedCount": used,
            "lastVerifyDate": _d(row.last_verify_date),
            "nextVerifyDate": _d(row.next_verify_date),
            # 寿命占用读时算（`lifeUses=0` = 不限次数，`lifeRate` 为 null）
            "lifeRate": rate,
            "lifeHint": hint,
            "remark": row.remark or "",
        },
    )


def software_license_out(row: SoftwareLicense) -> dict:
    return out_base(
        row,
        SOFTWARE_LICENSE_FLOW,
        {
            "licenseNo": row.license_no,
            "softwareName": row.software_name or "",
            "swVersion": row.sw_version or "",
            "vendor": row.vendor or "",
            "licenseType": row.license_type or "",
            "seats": row.seats,
            "purchaseDate": _d(row.purchase_date),
            "expireDate": _d(row.expire_date),
            "cost": _f(row.cost),
            "owner": row.owner or "",
            "equipmentNo": row.equipment_no or "",
            # 到期状态**读时算**，库里没有这一列（永久许可没有到期日 → 恒为 active）
            "statusHint": _due_hint(row.expire_date, soon="renew_due", overdue="expired", ok="active"),
            "remark": row.remark or "",
        },
    )


def plate_log_out(row: PlateLog) -> dict:
    return out_base(
        row,
        PLATE_LOG_FLOW,
        {
            "plateNo": row.plate_no,
            "plateName": row.plate_name or "",
            "spec": row.spec or "",
            "workshop": row.workshop or "",
            "location": row.location or "",
            "precisionGrade": row.precision_grade or "",
            "verifyDate": _d(row.verify_date),
            "nextVerifyDate": _d(row.next_verify_date),
            "remark": row.remark or "",
        },
    )


def turntable_job_out(row: TurntableJob) -> dict:
    return out_base(
        row,
        TURNTABLE_JOB_FLOW,
        {
            "jobNo": row.job_no,
            "projectNo": row.project_no or "",
            "partNo": row.part_no or "",
            "workOrderNo": row.work_order_no or "",
            "plateNo": row.plate_no or "",
            "jobDate": _d(row.job_date),
            "angle": _f(row.angle),
            "operator": row.operator or "",
            "durationHours": _f(row.duration_hours),
            "remark": row.remark or "",
        },
    )


# ---------------- 保养工单 ----------------


def create_maint_order(db: Session, data: dict, user: Any) -> MaintOrder:
    values = _validate(db, MAINT_ORDER_FIELDS, data)
    no = _doc_no(db, values, "order_no", "maint_order", MaintOrder, label="保养单号")

    row = MaintOrder(order_no=no, status="pending")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_maint_order(db: Session, row: MaintOrder, data: dict, user: Any) -> None:
    values = _validate(db, MAINT_ORDER_FIELDS, data, partial=True)
    values.pop("order_no", None)  # 单号不允许改
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 计量校准 ----------------


def create_calibration(db: Session, data: dict, user: Any) -> Calibration:
    values = _validate(db, CALIBRATION_FIELDS, data)
    assert_unique(db, Calibration, "calib_no", values["calib_no"], code=R.ASSET_MAINT_DUPLICATE, label="校准证书号")
    check_relative_path(values.get("file_path") or "", code=R.ASSET_MAINT_REF_INVALID, label="证书文件路径")

    row = Calibration(calib_no=values["calib_no"], status="active")
    apply_values(row, values, user, is_new=True)
    if row.cycle_days is None:
        row.cycle_days = 365
    db.add(row)
    db.flush()
    return row


def update_calibration(db: Session, row: Calibration, data: dict, user: Any) -> None:
    values = _validate(db, CALIBRATION_FIELDS, data, partial=True)
    if "calib_no" in values:
        assert_unique(
            db,
            Calibration,
            "calib_no",
            values["calib_no"],
            code=R.ASSET_MAINT_DUPLICATE,
            label="校准证书号",
            exclude_id=row.id,
        )
    check_relative_path(
        values.get("file_path") or row.file_path or "", code=R.ASSET_MAINT_REF_INVALID, label="证书文件路径"
    )
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 工装夹具 ----------------


def create_fixture(db: Session, data: dict, user: Any) -> Fixture:
    values = _validate(db, FIXTURE_FIELDS, data)
    assert_unique(db, Fixture, "fixture_no", values["fixture_no"], code=R.ASSET_MAINT_DUPLICATE, label="工装编号")

    row = Fixture(fixture_no=values["fixture_no"], status="in_use")
    apply_values(row, values, user, is_new=True)
    for col in ("life_uses", "used_count"):
        if getattr(row, col) is None:
            setattr(row, col, 0)
    db.add(row)
    db.flush()
    return row


def update_fixture(db: Session, row: Fixture, data: dict, user: Any) -> None:
    values = _validate(db, FIXTURE_FIELDS, data, partial=True)
    if "fixture_no" in values:
        assert_unique(
            db,
            Fixture,
            "fixture_no",
            values["fixture_no"],
            code=R.ASSET_MAINT_DUPLICATE,
            label="工装编号",
            exclude_id=row.id,
        )
    apply_values(row, values, user)
    bump(db, row)


def guard_fixture_delete(db: Session, row: Fixture) -> None:
    """被刀路引用的工装禁删（`das_cam_toolpath.fixture_id`）。"""
    _referenced(db, "das_cam_toolpath", "fixture_id", row.fixture_no, label="刀路", row_label="工装")


# ---------------- 软件许可 ----------------


def create_software_license(db: Session, data: dict, user: Any) -> SoftwareLicense:
    values = _validate(db, SOFTWARE_LICENSE_FIELDS, data)
    assert_unique(
        db, SoftwareLicense, "license_no", values["license_no"], code=R.ASSET_MAINT_DUPLICATE, label="许可编号"
    )

    row = SoftwareLicense(license_no=values["license_no"], status="active")
    apply_values(row, values, user, is_new=True)
    if row.seats is None:
        row.seats = 1
    db.add(row)
    db.flush()
    return row


def update_software_license(db: Session, row: SoftwareLicense, data: dict, user: Any) -> None:
    values = _validate(db, SOFTWARE_LICENSE_FIELDS, data, partial=True)
    if "license_no" in values:
        assert_unique(
            db,
            SoftwareLicense,
            "license_no",
            values["license_no"],
            code=R.ASSET_MAINT_DUPLICATE,
            label="许可编号",
            exclude_id=row.id,
        )
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 铸铁平台 ----------------


def create_plate_log(db: Session, data: dict, user: Any) -> PlateLog:
    values = _validate(db, PLATE_LOG_FIELDS, data)
    assert_unique(db, PlateLog, "plate_no", values["plate_no"], code=R.ASSET_MAINT_DUPLICATE, label="平台编号")

    row = PlateLog(plate_no=values["plate_no"], status="in_use")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_plate_log(db: Session, row: PlateLog, data: dict, user: Any) -> None:
    values = _validate(db, PLATE_LOG_FIELDS, data, partial=True)
    if "plate_no" in values:
        assert_unique(
            db,
            PlateLog,
            "plate_no",
            values["plate_no"],
            code=R.ASSET_MAINT_DUPLICATE,
            label="平台编号",
            exclude_id=row.id,
        )
    apply_values(row, values, user)
    bump(db, row)


def guard_plate_log_delete(db: Session, row: PlateLog) -> None:
    """被转台作业引用的平台禁删（`ast_turntable_job.plate_no`）。"""
    _referenced(db, "ast_turntable_job", "plate_no", row.plate_no, label="转台作业", row_label="平台")


# ---------------- 转台作业 ----------------


def create_turntable_job(db: Session, data: dict, user: Any) -> TurntableJob:
    values = _validate(db, TURNTABLE_JOB_FIELDS, data)
    no = _doc_no(db, values, "job_no", "turntable_job", TurntableJob, label="作业单号")

    row = TurntableJob(job_no=no, status="pending")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_turntable_job(db: Session, row: TurntableJob, data: dict, user: Any) -> None:
    values = _validate(db, TURNTABLE_JOB_FIELDS, data, partial=True)
    values.pop("job_no", None)  # 单号不允许改
    apply_values(row, values, user)
    bump(db, row)
