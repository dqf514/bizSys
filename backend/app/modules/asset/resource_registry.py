"""资源注册表同步（B1a，0.45.0）—— 只读/单向写入，**不 commit**。

为什么要有这一层
----------------
计量器具可能挂在设备（`ast_equipment`）、固定资产（`ast_asset`）或完全独立的标准器上。
器具台账需要一个稳定的 `resource_id` 锚点，但 bizSys 的专业属性仍以各域表为准 ——
所以 `ast_resource` 只承载**身份 / 分类 / 生命周期 / 财务 / 计量状态**，由本模块从域表
**单向同步**（域表是真相源，注册表是索引；**禁止反向写专业域表**）。

编码口径
--------
B1 阶段 `ast_resource.code` 为空（B2 才生成 17 位统一码），业务编码一律取
`code or legacy_code`；历史 `ast_calibration.asset_no` 匹配的就是 `legacy_code`。

删除口径
--------
设备 / 固定资产软删时，对应资源走 `recycle.soft_delete`（`deleted = 行 id`）：
保留 `legacy_code` 供历史器具引用，同时让「同编号重建」不撞唯一键。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.modules.asset.equipment_models import Equipment
from app.modules.asset.metrology_models import MetrologyInstrument, Resource, ResourceEvent
from app.modules.asset.models import FixedAsset

#: 设备状态 → 资源 12 态
EQUIPMENT_STATUS_MAP = {
    "idle": "idle",
    "running": "in_use",
    "maintenance": "repairing",
    "fault": "to_repair",
    "scrapped": "scrapped",
}

#: 固定资产状态 → 资源 12 态
FIXED_ASSET_STATUS_MAP = {
    "in_use": "in_use",
    "idle": "idle",
    "repaired": "repairing",
    "scrapped": "scrapped",
}

#: 自动停用的资源状态豁免集（与迁移映射保持一致）
STOP_EXEMPT_RESOURCE_STATUSES = frozenset(
    {
        "repairing",
        "to_repair",
        "sealed",
        "to_accept",
        "to_calibrate",
        "renovating",
        "to_scrap",
        "scrapped",
    }
)


def resource_code_of(res: Resource | None) -> str:
    """资源业务编码：统一码优先，B1 阶段回落到来源域编号。"""
    if res is None:
        return ""
    return (res.code or "").strip() or (res.legacy_code or "").strip()


def resolve_code(db: Session, code: str) -> Resource | None:
    """按业务编码取资源（同时匹配 `code` 与 `legacy_code`，为 B2 的 17 位码预留）。"""
    value = (code or "").strip()
    if not value:
        return None
    return db.scalar(
        select(Resource).where(
            Resource.deleted == 0,
            or_(Resource.code == value, Resource.legacy_code == value),
        )
    )


def get_by_legacy(
    db: Session, legacy_type: str, legacy_id: int | None = None, legacy_code: str = ""
) -> Resource | None:
    """按来源域定位资源（id 优先，其次编号）。"""
    if legacy_id:
        row = db.scalar(
            select(Resource).where(
                Resource.legacy_type == legacy_type,
                Resource.legacy_id == legacy_id,
                Resource.deleted == 0,
            )
        )
        if row is not None:
            return row
    code = (legacy_code or "").strip()
    if code:
        return db.scalar(
            select(Resource).where(
                Resource.legacy_type == legacy_type,
                Resource.legacy_code == code,
                Resource.deleted == 0,
            )
        )
    return None


def ensure_resource(
    db: Session,
    *,
    name: str,
    object_type: str,
    legacy_type: str,
    legacy_code: str,
    legacy_id: int | None = None,
    source: str = "manual",
    **fields: Any,
) -> Resource:
    """按来源域 upsert 资源（不存在则建，存在则只更新身份/定位字段）。

    刻意**不覆盖** `metrology_required / metrology_status / *_calibration_date` —— 计量字段
    由计量服务维护，域表同步不得把它们冲掉。
    """
    row = get_by_legacy(db, legacy_type, legacy_id, legacy_code)
    if row is None:
        row = Resource(
            name=name or "",
            object_type=object_type or "other",
            legacy_type=legacy_type,
            legacy_id=legacy_id,
            legacy_code=legacy_code or "",
            source=source,
        )
        db.add(row)
        db.flush()
    else:
        row.name = name or row.name
        row.object_type = object_type or row.object_type
        row.source = source or row.source
    for key, value in fields.items():
        if hasattr(row, key) and value is not None:
            setattr(row, key, value)
    return row


def sync_equipment(db: Session, eq: Equipment) -> Resource:
    """设备台账 → 资源注册表（单向）。返回资源行；调用方负责 commit。"""
    res = ensure_resource(
        db,
        name=eq.name,
        object_type="equipment",
        legacy_type="equipment",
        legacy_id=eq.id,
        legacy_code=eq.equipment_no,
        source="equipment",
        category_code=eq.category or "",
        category_name=eq.category or "",
        dept_id=eq.dept_id,
        dept_name=eq.dept_name or "",
        location=eq.location or "",
        custodian_id=eq.owner_id,
        custodian_name=eq.owner_name or "",
        status=EQUIPMENT_STATUS_MAP.get(eq.status, "idle"),
        original_value=eq.original_value,
        purchase_date=eq.purchase_date,
        enable_date=eq.commission_date,
    )
    eq.resource_id = res.id
    # 设备改编号时，历史器具的编码快照跟着走（器具仍以 resource_id 为准）
    if res.legacy_code and res.legacy_code != (eq.equipment_no or ""):
        res.legacy_code = eq.equipment_no or res.legacy_code
    for inst in db.scalars(
        select(MetrologyInstrument).where(
            MetrologyInstrument.resource_id == res.id,
            MetrologyInstrument.deleted == 0,
        )
    ).all():
        inst.resource_code = resource_code_of(res)
    db.flush()
    return res


def sync_fixed_asset(db: Session, fa: FixedAsset) -> Resource:
    """固定资产台账 → 资源注册表（单向）。"""
    res = ensure_resource(
        db,
        name=fa.name,
        object_type="fixed_asset",
        legacy_type="fixed_asset",
        legacy_id=fa.id,
        legacy_code=fa.asset_no,
        source="fixed_asset",
        category_code=fa.category or "",
        category_name=fa.category or "",
        dept_id=fa.dept_id,
        dept_name=fa.dept_name or "",
        location=fa.location or "",
        custodian_id=fa.custodian_id,
        custodian_name=fa.custodian_name or "",
        status=FIXED_ASSET_STATUS_MAP.get(fa.status, "idle"),
        original_value=fa.original_value,
        net_value=fa.net_value,
        purchase_date=fa.purchase_date,
    )
    fa.resource_id = res.id
    if res.legacy_code and res.legacy_code != (fa.asset_no or ""):
        res.legacy_code = fa.asset_no or res.legacy_code
    for inst in db.scalars(
        select(MetrologyInstrument).where(
            MetrologyInstrument.resource_id == res.id,
            MetrologyInstrument.deleted == 0,
        )
    ).all():
        inst.resource_code = resource_code_of(res)
    db.flush()
    return res


def on_equipment_deleted(db: Session, eq: Equipment, user: Any) -> None:
    """设备软删 → 资源软删（保留历史器具对 resource_id 的引用）。"""
    res = get_by_legacy(db, "equipment", eq.id)
    if res is None or res.deleted:
        return
    recycle.soft_delete(
        db,
        Resource,
        res,
        user=user,
        module="asset",
        resource="Resource",
        restore_fields={"legacy_code": res.legacy_code},
    )


def on_fixed_asset_deleted(db: Session, fa: FixedAsset, user: Any) -> None:
    """固定资产软删 → 资源软删。"""
    res = get_by_legacy(db, "fixed_asset", fa.id)
    if res is None or res.deleted:
        return
    recycle.soft_delete(
        db,
        Resource,
        res,
        user=user,
        module="asset",
        resource="Resource",
        restore_fields={"legacy_code": res.legacy_code},
    )


def create_manual_for_instrument(db: Session, instrument: MetrologyInstrument) -> Resource:
    """独立标准器 / 量具：用器具编号建 `object_type="instrument"` 的资源并回填。"""
    res = ensure_resource(
        db,
        name=instrument.instrument_name or instrument.instrument_no,
        object_type="instrument",
        legacy_type="instrument",
        legacy_id=instrument.id,
        legacy_code=instrument.instrument_no,
        source="instrument",
        dept_name=instrument.dept_name or "",
        custodian_id=instrument.custodian_id,
        custodian_name=instrument.custodian_name or "",
        status="in_use",
    )
    instrument.resource_id = res.id
    instrument.resource_code = resource_code_of(res)
    db.flush()
    return res


def bump_metrology(
    db: Session,
    resource_id: int | None,
    *,
    metrology_status: str = "",
    last_date: date | None = None,
    next_date: date | None = None,
) -> Resource | None:
    """回写资源的计量状态与日期（器具建账 / 证书归档 / 自动停用共用）。"""
    if not resource_id:
        return None
    res = db.get(Resource, resource_id)
    if res is None or res.deleted:
        return None
    res.metrology_required = True
    if metrology_status:
        res.metrology_status = metrology_status
    if last_date is not None:
        res.last_calibration_date = last_date
    res.next_calibration_date = next_date
    db.flush()
    return res


def add_event(
    db: Session,
    *,
    resource_id: int | None,
    event_type: str,
    ref_type: str = "",
    ref_id: int | None = None,
    ref_no: str = "",
    summary: str = "",
    detail: str = "",
    operator_id: int | None = None,
    operator_name: str = "",
) -> ResourceEvent | None:
    """写资源生命周期事件（只追加）。资源不存在时静默跳过。"""
    if not resource_id:
        return None
    row = ResourceEvent(
        resource_id=resource_id,
        event_type=event_type,
        ref_type=ref_type,
        ref_id=ref_id,
        ref_no=ref_no,
        summary=summary[:255],
        detail=detail,
        operator_id=operator_id,
        operator_name=operator_name,
    )
    db.add(row)
    return row
