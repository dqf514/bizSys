"""资源统一码 / 别名 / 跨域同步（B2，0.47.0）—— 只读写资源域，不 commit。

17 位 7 段码：`属性1-大类2-小类2-公司2-部门2-年份4-序号4`，如 `G-JS-02-FD-01-2026-0001`。
取号走 `ast_resource_code_seq` 的 `(segment_key, year)` 行锁，**不依赖 sys_number_seq**。
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.admin.models import Dept
from app.modules.asset import resource_registry as registry
from app.modules.asset.maint_models import Fixture, SoftwareLicense
from app.modules.asset.metrology_models import CalibrationCert, MetrologyInstrument, Resource, ResourceEvent
from app.modules.asset.models import Item, Prototype, Tool
from app.modules.asset.resource_models import AssetCategory, ResourceAlias, ResourceCodeSeq
from app.modules.ehs.models import Chemical

_CODE_RE = re.compile(r"^[A-Z0-9]-[A-Z0-9]{2}-[A-Z0-9]{2}-[A-Z0-9]{2}-[A-Z0-9]{2}-\d{4}-\d{4}$")
_OBJ_CAT = {
    "equipment": "SC",
    "fixed_asset": "QT",
    "instrument": "JC",
    "tool": "GZ",
    "fixture": "GZ",
    "software": "JS",
    "chemical": "QT",
    "sample": "SY",
    "material": "LJ",
    "other": "QT",
}
_STATUS_MAP = {
    "enabled": "in_use",
    "disabled": "sealed",
    "active": "in_use",
    "void": "scrapped",
    "scrapped": "scrapped",
    "in_use": "in_use",
    "idle": "idle",
    "maintenance": "repairing",
    "fault": "to_repair",
}


def is_standard_code(code: str) -> bool:
    return bool(code and _CODE_RE.match(code.strip().upper()))


def _seg(value: str | None, default: str) -> str:
    raw = re.sub(r"[^A-Za-z0-9]", "", (value or "").upper())
    return raw[:2].ljust(2, "0") if raw else default


def _dept_code(db: Session, dept_id: int | None) -> str:
    if not dept_id:
        return "01"
    dept = db.get(Dept, dept_id)
    return _seg(dept.code if dept else "", "01")


def _segments(db: Session, res: Resource) -> tuple[str, str, str, str, str, int]:
    attr = _seg(res.category_code if res.object_type == "fixed_asset" else "", "G")
    cat = _seg(res.category_code, _OBJ_CAT.get(res.object_type, "QT"))
    sub = _seg(res.sub_category_code, "01")
    company = _seg(res.company_code, "FD")
    dept = _dept_code(db, res.dept_id)
    year = (res.purchase_date.year if res.purchase_date else date.today().year)
    return attr, cat, sub, company, dept, year


def _next_seq(db: Session, segment_key: str, year: int) -> int:
    row = db.scalar(
        select(ResourceCodeSeq)
        .where(
            ResourceCodeSeq.segment_key == segment_key,
            ResourceCodeSeq.year == year,
            ResourceCodeSeq.deleted == 0,
        )
        .with_for_update()
    )
    if row is None:
        row = ResourceCodeSeq(segment_key=segment_key, year=year, seq=1)
        db.add(row)
        db.flush()
        return 1
    row.seq = int(row.seq or 0) + 1
    db.flush()
    return row.seq


def build_code(attr: str, cat: str, sub: str, company: str, dept: str, year: int, seq: int) -> str:
    return f"{attr}-{cat}-{sub}-{company}-{dept}-{year}-{int(seq):04d}"


def register_alias(
    db: Session, *, alias_code: str, resource: Resource, source: str = "", remark: str = ""
) -> bool:
    alias = (alias_code or "").strip()
    if not alias or alias == (resource.code or ""):
        return False
    exists = db.scalar(
        select(ResourceAlias.id).where(ResourceAlias.alias_code == alias, ResourceAlias.deleted == 0)
    )
    if exists:
        return False
    db.add(
        ResourceAlias(
            alias_code=alias,
            resource_id=resource.id,
            resource_code=resource.code or "",
            object_type=resource.object_type or "",
            source=source or resource.legacy_type or "",
            remark=remark,
        )
    )
    return True


def ensure_code(db: Session, res: Resource) -> str:
    """无统一码则生成；同时把旧业务码登记为别名。"""
    if is_standard_code(res.code or ""):
        return res.code or ""
    attr, cat, sub, company, dept, year = _segments(db, res)
    key = f"{attr}-{cat}-{sub}-{company}-{dept}"
    seq = _next_seq(db, key, year)
    old = (res.code or "").strip()
    res.code = build_code(attr, cat, sub, company, dept, year, seq)
    if res.legacy_code:
        register_alias(db, alias_code=res.legacy_code, resource=res, source=res.legacy_type or "")
    if old and old != res.legacy_code:
        register_alias(db, alias_code=old, resource=res, source="old_code")
    db.flush()
    return res.code


def rebuild_code(db: Session, res: Resource) -> str:
    """强制重建（改分类 / 部门后）。旧码登记别名。"""
    old = (res.code or "").strip()
    attr, cat, sub, company, dept, year = _segments(db, res)
    key = f"{attr}-{cat}-{sub}-{company}-{dept}"
    seq = _next_seq(db, key, year)
    res.code = build_code(attr, cat, sub, company, dept, year, seq)
    if old:
        register_alias(db, alias_code=old, resource=res, source="old_code")
    db.flush()
    return res.code


def resolve_alias(db: Session, any_code: str) -> dict | None:
    row = db.scalar(
        select(ResourceAlias).where(
            ResourceAlias.alias_code == (any_code or "").strip(), ResourceAlias.deleted == 0
        )
    )
    if row is None:
        return None
    return {
        "aliasCode": row.alias_code,
        "resourceId": row.resource_id,
        "resourceCode": row.resource_code,
        "objectType": row.object_type,
        "source": row.source,
    }


def backfill_codes(db: Session) -> dict:
    rows = db.scalars(select(Resource).where(Resource.deleted == 0)).all()
    created = 0
    for res in rows:
        if not is_standard_code(res.code or ""):
            ensure_code(db, res)
            created += 1
    return {"scanned": len(rows), "created": created}


def _sync_one(
    db: Session,
    *,
    legacy_type: str,
    legacy_id: int,
    legacy_code: str,
    name: str,
    object_type: str,
    status: str = "",
    **fields: Any,
) -> None:
    registry.ensure_resource(
        db,
        name=name,
        object_type=object_type,
        legacy_type=legacy_type,
        legacy_id=legacy_id,
        legacy_code=legacy_code,
        source=legacy_type,
        status=_STATUS_MAP.get(status or "", "in_use"),
        **fields,
    )


def sync_all_resources(db: Session) -> dict:
    """把物料 / 工具 / 工装 / 软件 / 危化品 / 样件同步进资源注册表（幂等）。"""
    counts = {"item": 0, "tool": 0, "fixture": 0, "software": 0, "chemical": 0, "prototype": 0}
    for row in db.scalars(select(Item).where(Item.deleted == 0)).all():
        _sync_one(
            db,
            legacy_type="item",
            legacy_id=row.id,
            legacy_code=row.code,
            name=row.name,
            object_type="material",
            status=row.status,
            category_code=row.category or "",
            dept_id=row.dept_id,
            dept_name=row.dept_name or "",
            original_value=row.unit_price,
        )
        counts["item"] += 1
    for row in db.scalars(select(Tool).where(Tool.deleted == 0)).all():
        _sync_one(
            db,
            legacy_type="tool",
            legacy_id=row.id,
            legacy_code=row.tool_no,
            name=row.name,
            object_type="tool",
            status=row.status,
            category_code=row.tool_type or row.category or "",
            dept_id=row.dept_id,
            dept_name=row.dept_name or "",
            original_value=row.value,
        )
        counts["tool"] += 1
    for row in db.scalars(select(Fixture).where(Fixture.deleted == 0)).all():
        _sync_one(
            db,
            legacy_type="fixture",
            legacy_id=row.id,
            legacy_code=row.fixture_no,
            name=row.fixture_name,
            object_type="fixture",
            status=row.status,
            category_code=row.fixture_type or "",
        )
        counts["fixture"] += 1
    for row in db.scalars(select(SoftwareLicense).where(SoftwareLicense.deleted == 0)).all():
        _sync_one(
            db,
            legacy_type="software",
            legacy_id=row.id,
            legacy_code=row.license_no,
            name=row.software_name,
            object_type="software",
            status=row.status,
            category_code="software",
        )
        counts["software"] += 1
    for row in db.scalars(select(Chemical).where(Chemical.deleted == 0)).all():
        _sync_one(
            db,
            legacy_type="chemical",
            legacy_id=row.id,
            legacy_code=row.chemical_code,
            name=row.name,
            object_type="chemical",
            status=row.status,
            category_code=row.category or "",
        )
        counts["chemical"] += 1
    for row in db.scalars(select(Prototype).where(Prototype.deleted == 0)).all():
        _sync_one(
            db,
            legacy_type="prototype",
            legacy_id=row.id,
            legacy_code=row.code,
            name=row.name,
            object_type="sample",
            status=row.status,
            category_code=row.kind or "",
            dept_id=row.dept_id,
            dept_name=row.dept_name or "",
            location=row.location_name or "",
            original_value=row.value,
        )
        counts["prototype"] += 1
    db.flush()
    return counts


def resource_out(res: Resource, *, instruments: int = 0, events: int = 0) -> dict:
    return {
        "id": res.id,
        "code": res.code or "",
        "legacyCode": res.legacy_code or "",
        "name": res.name or "",
        "objectType": res.object_type or "",
        "legacyType": res.legacy_type or "",
        "source": res.source or "",
        "categoryCode": res.category_code or "",
        "categoryName": res.category_name or "",
        "subCategoryCode": res.sub_category_code or "",
        "subCategoryName": res.sub_category_name or "",
        "gateCode": res.gate_code or "",
        "gateName": res.gate_name or "",
        "companyCode": res.company_code or "",
        "deptId": res.dept_id,
        "deptName": res.dept_name or "",
        "siteCode": res.site_code or "",
        "location": res.location or "",
        "custodianId": res.custodian_id,
        "custodianName": res.custodian_name or "",
        "status": res.status or "",
        "metrologyRequired": bool(res.metrology_required),
        "metrologyStatus": res.metrology_status or "",
        "lastCalibrationDate": res.last_calibration_date.isoformat() if res.last_calibration_date else "",
        "nextCalibrationDate": res.next_calibration_date.isoformat() if res.next_calibration_date else "",
        "originalValue": float(res.original_value) if res.original_value is not None else None,
        "netValue": float(res.net_value) if res.net_value is not None else None,
        "purchaseDate": res.purchase_date.isoformat() if res.purchase_date else "",
        "enableDate": res.enable_date.isoformat() if res.enable_date else "",
        "instruments": instruments,
        "events": events,
        "remark": res.remark or "",
        "version": res.version,
        "createTime": res.create_time.strftime("%Y-%m-%d %H:%M:%S") if res.create_time else "",
        "updateTime": res.update_time.strftime("%Y-%m-%d %H:%M:%S") if res.update_time else "",
    }


def resource_events(db: Session, resource_id: int, limit: int = 100) -> list[dict]:
    rows = db.scalars(
        select(ResourceEvent)
        .where(ResourceEvent.resource_id == resource_id)
        .order_by(ResourceEvent.id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": r.id,
            "eventType": r.event_type,
            "refType": r.ref_type or "",
            "refNo": r.ref_no or "",
            "summary": r.summary or "",
            "detail": r.detail or "",
            "operatorName": r.operator_name or "",
            "createTime": r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
        }
        for r in rows
    ]


def resource_instruments(db: Session, resource_id: int) -> list[dict]:
    rows = db.scalars(
        select(MetrologyInstrument).where(
            MetrologyInstrument.resource_id == resource_id, MetrologyInstrument.deleted == 0
        )
    ).all()
    return [
        {
            "id": r.id,
            "instrumentNo": r.instrument_no,
            "instrumentName": r.instrument_name,
            "status": r.status,
            "nextDate": r.next_date.isoformat() if r.next_date else "",
        }
        for r in rows
    ]


def categories(db: Session, q: str = "", limit: int = 100) -> list[dict]:
    stmt = select(AssetCategory).where(AssetCategory.deleted == 0)
    kw = (q or "").strip()
    if kw:
        stmt = stmt.where(
            AssetCategory.full_code.like(f"%{kw}%")
            | AssetCategory.gate_name.like(f"%{kw}%")
            | AssetCategory.mid_name.like(f"%{kw}%")
            | AssetCategory.sub_name.like(f"%{kw}%")
        )
    rows = db.scalars(stmt.order_by(AssetCategory.full_code.asc()).limit(limit)).all()
    return [
        {
            "id": r.id,
            "fullCode": r.full_code,
            "gateCode": r.gate_code,
            "gateName": r.gate_name,
            "midCode": r.mid_code,
            "midName": r.mid_name,
            "subCode": r.sub_code,
            "subName": r.sub_name,
            "deptName": r.dept_name,
            "meter": r.meter,
            "status": r.status,
        }
        for r in rows
    ]


def update_resource(db: Session, res: Resource, data: dict, user: Any) -> Resource:
    """只允许改分类 / 归属 / 位置 / 状态 / 备注；专业属性仍由各域表维护。"""
    allowed = (
        "name",
        "object_type",
        "category_code",
        "category_name",
        "sub_category_code",
        "sub_category_name",
        "gate_code",
        "gate_name",
        "company_code",
        "dept_id",
        "dept_name",
        "site_code",
        "location",
        "custodian_id",
        "custodian_name",
        "status",
        "remark",
    )
    for key in allowed:
        if key in data:
            setattr(res, key, data[key])
    res.version = int(res.version or 0) + 1
    res.update_by = getattr(user, "id", None)
    db.flush()
    return res


def get_resource(db: Session, rid: int) -> Resource:
    res = db.get(Resource, rid)
    if res is None or res.deleted:
        raise BizException(97020, "资源不存在")
    return res


# ---------------- 扫码直达（B5，0.48.0） ----------------


def latest_cert(db: Session, resource_id: int) -> dict | None:
    """资源下**最新版本**的校准证书摘要（没有则 None）。"""
    row = db.scalar(
        select(CalibrationCert)
        .where(
            CalibrationCert.resource_id == resource_id,
            CalibrationCert.deleted == 0,
            CalibrationCert.is_latest.is_(True),
        )
        .order_by(CalibrationCert.id.desc())
    )
    if row is None:
        return None
    return {
        "id": row.id,
        "certNo": row.cert_no,
        "version": int(row.cert_version or 1),
        "conclusion": row.conclusion or "",
        "agencyName": row.agency_name or "",
        "issueDate": row.issue_date.isoformat() if row.issue_date else "",
        "validTo": row.valid_to.isoformat() if row.valid_to else "",
        "uncertainty": row.uncertainty or "",
    }


def scan_summary(db: Session, code: str) -> dict:
    """扫码摘要（一物一档）：资源 + 关联器具 + 最新证书。

    编码解析口径与盘点扫码**同一份**（`resource_registry.resolve_code` → `ast_resource_alias`），
    解析不到一律 `97026` —— **不猜、不新建资源**。
    """
    value = (code or "").strip()
    if not value:
        raise BizException(R.RESOURCE_SCAN_INVALID, "请输入或扫描资源编码")
    res = registry.resolve_code(db, value)
    alias_of = ""
    if res is None:
        alias = resolve_alias(db, value)
        if alias and alias.get("resourceId"):
            row = db.get(Resource, int(alias["resourceId"]))
            if row is not None and row.deleted == 0:
                res = row
                alias_of = alias.get("resourceCode") or ""
    if res is None:
        raise BizException(R.RESOURCE_SCAN_INVALID, f"编码「{value}」解析不到资源")
    instruments = resource_instruments(db, res.id)
    events = int(
        db.scalar(select(func.count()).select_from(ResourceEvent).where(ResourceEvent.resource_id == res.id)) or 0
    )
    return {
        "scannedCode": value,
        "aliasOf": alias_of,
        "resource": resource_out(res, instruments=len(instruments), events=events),
        "instruments": instruments,
        "latestCert": latest_cert(db, res.id),
    }
