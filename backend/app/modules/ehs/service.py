"""EHS 域的业务规则（模型中心 0.38.0）。

**service 不 commit**（事务边界在 router）；首参是同步 `Session`。

六类单据的写入规则：

- **环境监测记录**：**不发号** —— 监测点位（`point_code`）是物理标识，由人编；唯一键是
  `(point_code, record_date, shift)`，同一监测点位同一班次一天只记一条。
- **烘箱 / 废弃物 / 能耗 / 销毁**：分别取 `OV` / `WR` / `ER` / `DS` 号。
- **危化品**：`chemical_code` **手填、不发号**；状态只有 `normal` / `disabled`，
  低库存是**读时**算出来的 `statusHint='low'`（改了库存不必再改状态，也不会与数量漂移）。
- **销毁单**：`status` / `flow_instance_id` / `reject_reason` **不在字段规格里**
  （由审批引擎写，堵住 PUT 伪造审批状态）；销毁对象按 `object_type` 做**多态存在性校验**。

删除保护：已处置的废弃物、已确认的记录、审批中 / 已销毁的销毁单由 `locked_states` 冻结。
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.ehs.flows import (
    CHEMICAL_FLOW,
    DESTROY_RECORD_FLOW,
    ENERGY_RECORD_FLOW,
    ENV_RECORD_FLOW,
    OVEN_RECORD_FLOW,
    WASTE_RECORD_FLOW,
)
from app.modules.ehs.models import Chemical, DestroyRecord, EnergyRecord, EnvRecord, OvenRecord, WasteRecord
from app.modules.modelcenter import refs
from app.modules.modelcenter.crud import apply_values, assert_unique, bump, check_relative_path
from app.modules.modelcenter.fieldspec import Field, validate_fields
from app.modules.modelcenter.ledger import out_base
from app.modules.modelcenter.numbers import next_unique_no

# ---------------- 枚举（英文码 → 中文标签；界面文案走 i18n） ----------------

#: 区域等级（字典 `mc_zone_level`）
ZONE_LEVELS = {"green": "绿区", "yellow": "黄区", "red": "红区", "white": "白区"}
SHIFTS = {"day": "白班", "night": "夜班"}
ENV_RESULTS = {"normal": "正常", "abnormal": "异常"}
OVEN_RESULTS = {"pass": "合格", "fail": "不合格"}
CHEMICAL_CATEGORIES = {
    "flammable": "易燃",
    "corrosive": "腐蚀性",
    "toxic": "有毒",
    "oxidizer": "助燃",
    "explosive": "易爆",
}
#: 废弃物类别（字典 `mc_waste_type`）
WASTE_TYPES = {"clay": "废油泥", "paint": "废漆渣", "solvent": "废溶剂", "dust": "除尘粉料"}
WASTE_DISPOSE_METHODS = {
    "outsourced": "委外处置",
    "incineration": "焚烧",
    "recycle": "回收利用",
    "neutralize": "中和处理",
}
#: 能耗口径（字典 `mc_energy_scope`）
ENERGY_SCOPES = {"electricity": "电", "water": "水", "gas": "气", "compressed_air": "压缩空气"}
#: 销毁对象类型 → (物理表, 业务键列, 中文名)
DESTROY_OBJECT_TABLES = {
    "data_asset": ("das_asset_file", "asset_id", "数模资产"),
    "prototype": ("ast_prototype", "code", "样件"),
    "part": ("ast_item", "code", "零件"),
    "document": ("qms_controlled_doc", "doc_no", "受控文件"),
}
DESTROY_OBJECT_TYPES = {k: v[2] for k, v in DESTROY_OBJECT_TABLES.items()}
DESTROY_METHODS = {
    "shred": "粉碎",
    "demagnetize": "消磁",
    "incinerate": "焚毁",
    "crush": "碾压",
    "other": "其他",
}

_PATH_LEN = 500

# ---------------- 字段规格 ----------------

# 数值边界（FB202612160008）：湿度 150%、粉尘 -5、噪声 -10、电量 -500 曾全部合法入库。
# 只加**物理不变量**边界（非负 / 百分比上限）；温度上限取决于设备额定值，由业务在
# 台账登记时自定，不在规格层拍脑袋。压差（Pa）可为负（负压），刻意不设下限。
ENV_RECORD_FIELDS = (
    Field("point_code", "监测点位", required=True, max_len=64),
    Field("zone", "所在区域", max_len=64),
    Field("zone_level", "区域等级", kind="select", options=ZONE_LEVELS),
    Field("record_date", "记录日期", kind="date", required=True),
    Field("shift", "班次", kind="select", options=SHIFTS),
    Field("temperature", "温度(℃)", kind="number"),
    Field("humidity", "相对湿度(%)", kind="number", min=0, max=100),
    Field("pressure", "压差(Pa)", kind="number"),
    Field("dust", "粉尘(mg/m³)", kind="number", min=0),
    Field("noise", "噪声(dB)", kind="number", min=0),
    Field("illuminance", "照度(lx)", kind="number", min=0),
    Field("result", "监测结果", kind="select", options=ENV_RESULTS),
    Field("recorder", "记录人", ref="person", max_len=64),
    Field("remark", "备注", max_len=500),
)

OVEN_RECORD_FIELDS = (
    Field("oven_record_no", "烘箱记录单号", max_len=32),
    # 设备类别校验（CFD 集群被选作烘箱）需要 `ast_equipment.category` 有 oven 取值 +
    # 台账先登记烘箱设备——属数据治理项，不在规格层拍脑袋造 ref kind（见修复答复）。
    Field("oven_no", "烘箱设备", ref="equipment", max_len=64),
    Field("project_no", "项目编号", ref="project", max_len=32),
    Field("part_no", "零件号", ref="part", max_len=64),
    Field("bake_date", "烘烤日期", kind="date", required=True),
    Field("temperature", "设定温度(℃)", kind="number", required=True, min=0),
    Field("duration_hours", "保温时长(小时)", kind="number", required=True, min=0.01),
    Field("curve", "温度曲线", kind="textarea"),
    Field("operator", "操作人", ref="person", max_len=64),
    Field("result", "烘烤结果", kind="select", options=OVEN_RESULTS),
    Field("remark", "备注", max_len=500),
)

CHEMICAL_FIELDS = (
    Field("chemical_code", "危化品编码", required=True, max_len=64),
    Field("name", "名称", required=True, max_len=128),
    Field("cas_no", "CAS 号", max_len=32),
    Field("category", "危险类别", kind="select", options=CHEMICAL_CATEGORIES),
    Field("spec", "规格", max_len=64),
    Field("unit", "单位", max_len=16),
    Field("storage_location", "存放位置", max_len=128),
    Field("stock_qty", "当前库存", kind="number", min=0),
    Field("safety_stock", "安全库存", kind="number", min=0),
    Field("msds_path", "MSDS 文件", max_len=_PATH_LEN),
    Field("expire_date", "有效期至", kind="date"),
    Field("owner", "责任人", ref="person", max_len=64),
    Field("remark", "备注", max_len=500),
)

WASTE_RECORD_FIELDS = (
    Field("waste_no", "废弃物单号", max_len=32),
    Field("waste_type", "废弃物类别", kind="select", options=WASTE_TYPES),
    Field("source", "产生来源", max_len=128),
    Field("project_no", "项目编号", ref="project", max_len=32),
    Field("qty", "数量", kind="number", min=0),
    Field("unit", "单位", max_len=16),
    Field("storage_location", "暂存位置", max_len=128),
    Field("dispose_method", "处置方式", kind="select", options=WASTE_DISPOSE_METHODS),
    Field("dispose_date", "处置日期", kind="date"),
    Field("disposer", "处置人", ref="person", max_len=64),
    Field("remark", "备注", max_len=500),
)

ENERGY_RECORD_FIELDS = (
    Field("energy_no", "能耗单号", max_len=32),
    Field("energy_scope", "能耗口径", kind="select", options=ENERGY_SCOPES),
    Field("project_no", "项目编号", ref="project", max_len=32),
    Field("equipment_no", "设备编号", ref="equipment", max_len=64),
    Field("period", "归期(YYYY-MM)", max_len=7),
    Field("record_date", "记录日期", kind="date", required=True),
    Field("amount", "用量", kind="number", required=True, min=0),
    Field("unit", "单位", max_len=16),
    Field("meter_no", "表计编号", max_len=64),
    Field("recorder", "记录人", ref="person", max_len=64),
    Field("remark", "备注", max_len=500),
)

DESTROY_RECORD_FIELDS = (
    Field("destroy_no", "销毁单号", max_len=32),
    Field("object_type", "销毁对象类型", kind="select", required=True, options=DESTROY_OBJECT_TYPES),
    Field("object_ref", "销毁对象标识", kind="soft_ref", required=True),
    Field("project_no", "项目编号", ref="project", max_len=32),
    Field("reason", "销毁原因", kind="textarea", required=True),
    Field("method", "销毁方式", kind="select", options=DESTROY_METHODS),
    Field("qty", "数量", kind="number"),
    Field("witness", "见证人", ref="person", max_len=64),
    Field("executor", "执行人", ref="person", max_len=64),
    Field("destroy_date", "销毁日期", kind="date"),
    Field("remark", "备注", max_len=500),
)


# ---------------- 内部工具 ----------------


def _f(value: Any) -> float | None:
    return float(value) if value is not None else None


def _d(value: Any) -> str:
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else (value or "")


def _validate(db: Session, fields: tuple[Field, ...], data: dict, *, partial: bool = False) -> dict:
    return validate_fields(db, fields, data, code=R.GENERIC_PARAM, ref_code=R.EHS_REF_INVALID, partial=partial)


def _doc_no(db: Session, values: dict, key: str, biz_type: str, model: Any, *, label: str) -> str:
    """取号：**一律按编号规则自动发放**（0.60.0 起忽略客户端传来的编号 —— 封死人工通道）。"""
    values.pop(key, None)
    no = next_unique_no(db, biz_type, model, key)
    assert_unique(db, model, key, no, code=R.EHS_DUPLICATE, label=label)
    return no


def _check_destroy_object(db: Session, object_type: str, object_ref: str) -> None:
    """销毁对象必须真实存在（按 `object_type` 多态查表）。

    **不走 `refs.check_ref`**：销毁恰恰要针对「已作废 / 已停用」的对象 —— 那是它最常见的
    来源，用阻断状态拦掉等于让该销毁的销毁不掉。这里只校验**存在性**（未软删）。
    目标表未落地时降级放行（与 `refs` 的 probe 降级同口径，不因别的批次没上线而 500）。
    """
    ref = (object_ref or "").strip()
    if not ref:
        return
    spec = DESTROY_OBJECT_TABLES.get(object_type)
    if spec is None:
        raise BizException(R.EHS_REF_INVALID, f"销毁对象类型「{object_type}」未登记")
    table, key_col, label = spec
    if not refs.table_exists(db, table):
        return
    try:
        hit = db.execute(
            sa.text(f"SELECT 1 FROM {table} WHERE {key_col} = :v AND deleted = 0 LIMIT 1"),
            {"v": ref},
        ).first()
    except Exception:  # noqa: BLE001 —— 列漂移时降级放行，写入不因探针失败而 500
        return
    if hit is None:
        raise BizException(R.EHS_REF_INVALID, f"销毁对象「{ref}」在{label}里不存在")


def _chemical_hint(row: Chemical) -> str:
    """读时低库存提示（**不落库** —— 状态列只管台账生命周期）。"""
    if row.stock_qty is None or row.safety_stock is None:
        return ""
    return "low" if float(row.stock_qty) <= float(row.safety_stock) else ""


# ---------------- 出参 ----------------


def env_record_out(row: EnvRecord) -> dict:
    return out_base(
        row,
        ENV_RECORD_FLOW,
        {
            "pointCode": row.point_code,
            "zone": row.zone or "",
            "zoneLevel": row.zone_level or "",
            "recordDate": _d(row.record_date),
            "shift": row.shift or "",
            "temperature": _f(row.temperature),
            "humidity": _f(row.humidity),
            "pressure": _f(row.pressure),
            "dust": _f(row.dust),
            "noise": _f(row.noise),
            "illuminance": _f(row.illuminance),
            "result": row.result or "",
            "recorder": row.recorder or "",
            "remark": row.remark or "",
        },
    )


def oven_record_out(row: OvenRecord) -> dict:
    return out_base(
        row,
        OVEN_RECORD_FLOW,
        {
            "ovenRecordNo": row.oven_record_no,
            "ovenNo": row.oven_no or "",
            "projectNo": row.project_no or "",
            "partNo": row.part_no or "",
            "bakeDate": _d(row.bake_date),
            "temperature": _f(row.temperature),
            "durationHours": _f(row.duration_hours),
            "curve": row.curve or "",
            "operator": row.operator or "",
            "result": row.result or "",
            "remark": row.remark or "",
        },
    )


def chemical_out(row: Chemical) -> dict:
    return out_base(
        row,
        CHEMICAL_FLOW,
        {
            "chemicalCode": row.chemical_code,
            "name": row.name or "",
            "casNo": row.cas_no or "",
            "category": row.category or "",
            "spec": row.spec or "",
            "unit": row.unit or "",
            "storageLocation": row.storage_location or "",
            "stockQty": _f(row.stock_qty),
            "safetyStock": _f(row.safety_stock),
            "msdsPath": row.msds_path or "",
            "expireDate": _d(row.expire_date),
            "owner": row.owner or "",
            "statusHint": _chemical_hint(row),
            "remark": row.remark or "",
        },
    )


def waste_record_out(row: WasteRecord) -> dict:
    return out_base(
        row,
        WASTE_RECORD_FLOW,
        {
            "wasteNo": row.waste_no,
            "wasteType": row.waste_type or "",
            "source": row.source or "",
            "projectNo": row.project_no or "",
            "qty": _f(row.qty),
            "unit": row.unit or "",
            "storageLocation": row.storage_location or "",
            "disposeMethod": row.dispose_method or "",
            "disposeDate": _d(row.dispose_date),
            "disposer": row.disposer or "",
            "remark": row.remark or "",
        },
    )


def energy_record_out(row: EnergyRecord) -> dict:
    return out_base(
        row,
        ENERGY_RECORD_FLOW,
        {
            "energyNo": row.energy_no,
            "energyScope": row.energy_scope or "",
            "projectNo": row.project_no or "",
            "equipmentNo": row.equipment_no or "",
            "period": row.period or "",
            "recordDate": _d(row.record_date),
            "amount": _f(row.amount),
            "unit": row.unit or "",
            "meterNo": row.meter_no or "",
            "recorder": row.recorder or "",
            "remark": row.remark or "",
        },
    )


def destroy_record_out(row: DestroyRecord) -> dict:
    return out_base(
        row,
        DESTROY_RECORD_FLOW,
        {
            "destroyNo": row.destroy_no,
            "objectType": row.object_type or "",
            "objectRef": row.object_ref or "",
            "projectNo": row.project_no or "",
            "reason": row.reason or "",
            "method": row.method or "",
            "qty": _f(row.qty),
            "witness": row.witness or "",
            "executor": row.executor or "",
            "destroyDate": _d(row.destroy_date),
            "flowInstanceId": row.flow_instance_id,
            "rejectReason": row.reject_reason or "",
            "remark": row.remark or "",
        },
    )


# ---------------- 环境监测记录 ----------------


def _assert_env_unique(db: Session, point_code: str, record_date: Any, shift: str, *, exclude_id: int = 0) -> None:
    """`(监测点位, 记录日期, 班次)` 复合唯一 —— 同一监测点位同一班次一天只记一条。"""
    stmt = select(EnvRecord.id).where(
        EnvRecord.point_code == point_code,
        EnvRecord.record_date == record_date,
        EnvRecord.shift == shift,
        EnvRecord.deleted == 0,
    )
    if exclude_id:
        stmt = stmt.where(EnvRecord.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise BizException(R.EHS_DUPLICATE, f"监测点位「{point_code}」在该日期该班次已有记录")


def create_env_record(db: Session, data: dict, user: Any) -> EnvRecord:
    values = _validate(db, ENV_RECORD_FIELDS, data)
    _assert_env_unique(db, values["point_code"], values.get("record_date"), values.get("shift") or "day")

    row = EnvRecord(point_code=values["point_code"], status="pending")
    apply_values(row, values, user, is_new=True)
    if not row.shift:
        row.shift = "day"
    db.add(row)
    db.flush()
    return row


def update_env_record(db: Session, row: EnvRecord, data: dict, user: Any) -> None:
    values = _validate(db, ENV_RECORD_FIELDS, data, partial=True)
    _assert_env_unique(
        db,
        values.get("point_code", row.point_code),
        values.get("record_date", row.record_date),
        values.get("shift", row.shift) or "day",
        exclude_id=row.id,
    )
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 烘箱记录 ----------------


def create_oven_record(db: Session, data: dict, user: Any) -> OvenRecord:
    values = _validate(db, OVEN_RECORD_FIELDS, data)
    no = _doc_no(db, values, "oven_record_no", "oven_record", OvenRecord, label="烘箱记录单号")

    row = OvenRecord(oven_record_no=no, status="pending")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_oven_record(db: Session, row: OvenRecord, data: dict, user: Any) -> None:
    values = _validate(db, OVEN_RECORD_FIELDS, data, partial=True)
    values.pop("oven_record_no", None)  # 单号不允许改
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 危化品台账 ----------------


def create_chemical(db: Session, data: dict, user: Any) -> Chemical:
    values = _validate(db, CHEMICAL_FIELDS, data)
    assert_unique(db, Chemical, "chemical_code", values["chemical_code"], code=R.EHS_DUPLICATE, label="危化品编码")
    check_relative_path(values.get("msds_path") or "", code=R.EHS_REF_INVALID, label="MSDS 文件")

    row = Chemical(chemical_code=values["chemical_code"], status="normal")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_chemical(db: Session, row: Chemical, data: dict, user: Any) -> None:
    values = _validate(db, CHEMICAL_FIELDS, data, partial=True)
    if "chemical_code" in values:
        assert_unique(
            db,
            Chemical,
            "chemical_code",
            values["chemical_code"],
            code=R.EHS_DUPLICATE,
            label="危化品编码",
            exclude_id=row.id,
        )
    check_relative_path(values.get("msds_path") or row.msds_path or "", code=R.EHS_REF_INVALID, label="MSDS 文件")
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 废弃物记录 ----------------


def create_waste_record(db: Session, data: dict, user: Any) -> WasteRecord:
    values = _validate(db, WASTE_RECORD_FIELDS, data)
    no = _doc_no(db, values, "waste_no", "waste_record", WasteRecord, label="废弃物单号")

    row = WasteRecord(waste_no=no, status="recorded")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_waste_record(db: Session, row: WasteRecord, data: dict, user: Any) -> None:
    values = _validate(db, WASTE_RECORD_FIELDS, data, partial=True)
    values.pop("waste_no", None)  # 单号不允许改
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 能耗记录 ----------------


def create_energy_record(db: Session, data: dict, user: Any) -> EnergyRecord:
    values = _validate(db, ENERGY_RECORD_FIELDS, data)
    no = _doc_no(db, values, "energy_no", "energy_record", EnergyRecord, label="能耗单号")

    row = EnergyRecord(energy_no=no, status="pending")
    apply_values(row, values, user, is_new=True)
    if not row.period and row.record_date:  # 归期缺省由记录日期派生（`YYYY-MM`）
        row.period = row.record_date.strftime("%Y-%m")
    db.add(row)
    db.flush()
    return row


def update_energy_record(db: Session, row: EnergyRecord, data: dict, user: Any) -> None:
    values = _validate(db, ENERGY_RECORD_FIELDS, data, partial=True)
    values.pop("energy_no", None)  # 单号不允许改
    apply_values(row, values, user)
    if not row.period and row.record_date:
        row.period = row.record_date.strftime("%Y-%m")
    bump(db, row)


# ---------------- 销毁单 ----------------


def create_destroy_record(db: Session, data: dict, user: Any) -> DestroyRecord:
    values = _validate(db, DESTROY_RECORD_FIELDS, data)
    no = _doc_no(db, values, "destroy_no", "destroy_record", DestroyRecord, label="销毁单号")
    _check_destroy_object(db, values["object_type"], values["object_ref"])

    row = DestroyRecord(destroy_no=no, status="draft")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_destroy_record(db: Session, row: DestroyRecord, data: dict, user: Any) -> None:
    values = _validate(db, DESTROY_RECORD_FIELDS, data, partial=True)
    values.pop("destroy_no", None)  # 单号不允许改
    _check_destroy_object(
        db,
        values.get("object_type", row.object_type) or "",
        values.get("object_ref", row.object_ref) or "",
    )
    apply_values(row, values, user)
    bump(db, row)
