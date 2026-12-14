"""资源扫码盘点（B5，0.48.0）—— 业务规则。

**与既有仓库盘点的分工**（别合并）：

| | `ast_count`（仓库物料盘点） | `ast_resource_check`（本模块） |
| --- | --- | --- |
| 盘什么 | 仓库 × 物料 × 库位 的**数量** | 资源标签**在不在位** |
| 怎么盘 | 手工逐条填实盘数 | 扫标签二维码 / 扫枪输入编码 |
| 结盘副作用 | 写库存流水 `ast_ledger`（盘盈盘亏） | 只写资源生命周期事件，**不改库存、不改资源状态** |

核心口径：

1. **建单即快照**：明细行在 `draft` 就按范围落库，之后范围不可改 —— 历史盘点结果必须可复核。
2. **扫码只认资源**：编码解析走 `resource_registry.resolve_code`（同时匹配统一码与旧码），
   再回落 `ast_resource_alias`；解析不到 / 已删 / 已报废一律 `97026`（不猜、不新建资源）。
3. **范围外扫到的资源记 `extra` 行**（不报错、不丢弃）—— 现场「多出来的资产」本身就是要留痕的。
4. **重复扫同一码幂等**：返回 `duplicate=true`，不改 `scanned_at`（第一次扫到的时间才是证据）。
5. **只有 `counting` 状态能扫码**；`done` 的副作用（写事件 + 通知）由 `modelcenter/wiring.py`
   的订阅完成，流转端点不重复实现。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.asset import resource_code as rc
from app.modules.asset import resource_registry as registry
from app.modules.asset.metrology_models import Resource
from app.modules.asset.resource_check_flows import RESOURCE_CHECK_FLOW
from app.modules.asset.resource_models import ResourceCheck, ResourceCheckItem
from app.modules.modelcenter.crud import apply_values, bump
from app.modules.modelcenter.fieldspec import Field, validate_fields
from app.modules.modelcenter.ledger import out_base
from app.modules.modelcenter.numbers import next_unique_no

#: 盘点范围类型 → 说明
SCOPE_TYPES = {
    "all": "全盘",
    "dept": "按部门",
    "object_type": "按对象类型",
    "status": "按生命周期状态",
    "category": "按资产大类",
}

#: 明细结果
CHECK_RESULTS = {
    "pending": "未盘",
    "found": "已盘到",
    "missing": "未盘到",
    "extra": "范围外",
}

#: 快照时排除的生命周期状态（已报废的资产不参与「在不在位」盘点）
EXCLUDED_STATUSES = ("scrapped",)

RESOURCE_CHECK_FIELDS = (
    Field("name", "盘点名称", required=True, max_len=128),
    Field("scope_type", "盘点范围", kind="select", options=SCOPE_TYPES, required=True),
    Field("scope_value", "范围取值", max_len=128),
    Field("plan_date", "计划盘点日", kind="date"),
    Field("owner_name", "负责人", ref="person", max_len=64),
    Field("remark", "备注", kind="textarea", max_len=500),
)


def _operator_name(user: Any) -> str:
    return getattr(user, "name", "") or getattr(user, "username", "") or ""


def _validate(db: Session, data: dict, *, partial: bool = False) -> dict:
    return validate_fields(
        db,
        RESOURCE_CHECK_FIELDS,
        data,
        code=R.GENERIC_PARAM,
        ref_code=R.ASSET_MAINT_REF_INVALID,
        partial=partial,
    )


# ---------------- 出参 ----------------


def resource_check_out(row: ResourceCheck) -> dict:
    return out_base(
        row,
        RESOURCE_CHECK_FLOW,
        {
            "checkNo": row.check_no,
            "name": row.name or "",
            "scopeType": row.scope_type or "all",
            "scopeValue": row.scope_value or "",
            "planDate": row.plan_date.isoformat() if row.plan_date else "",
            "totalLines": int(row.total_lines or 0),
            "foundLines": int(row.found_lines or 0),
            "missingLines": int(row.missing_lines or 0),
            "extraLines": int(row.extra_lines or 0),
            "ownerId": row.owner_id,
            "ownerName": row.owner_name or "",
            "doneDate": row.done_date.isoformat() if row.done_date else "",
            "remark": row.remark or "",
        },
    )


def check_item_out(row: ResourceCheckItem) -> dict:
    return {
        "id": row.id,
        "checkId": row.check_id,
        "lineNo": int(row.line_no or 0),
        "resourceId": row.resource_id,
        "resourceCode": row.resource_code or "",
        "resourceName": row.resource_name or "",
        "objectType": row.object_type or "",
        "deptName": row.dept_name or "",
        "location": row.location or "",
        "expectedStatus": row.expected_status or "",
        "result": row.result or "pending",
        "resultText": CHECK_RESULTS.get(row.result or "pending", row.result or ""),
        "scannedAt": row.scanned_at.strftime("%Y-%m-%d %H:%M:%S") if row.scanned_at else "",
        "scannedBy": row.scanned_by or "",
        "scannedCode": row.scanned_code or "",
        "remark": row.remark or "",
    }


# ---------------- 快照 ----------------


def _scope_stmt(scope_type: str, scope_value: str) -> Any:
    stmt = select(Resource).where(Resource.deleted == 0, Resource.status.notin_(EXCLUDED_STATUSES))
    value = (scope_value or "").strip()
    if scope_type == "all":
        return stmt
    if not value:
        raise BizException(R.RESOURCE_CHECK_INVALID, f"盘点范围「{SCOPE_TYPES.get(scope_type, scope_type)}」必须填取值")
    if scope_type == "dept":
        if value.isdigit():
            return stmt.where(or_(Resource.dept_id == int(value), Resource.dept_name == value))
        return stmt.where(Resource.dept_name == value)
    if scope_type == "object_type":
        return stmt.where(Resource.object_type == value)
    if scope_type == "status":
        return stmt.where(Resource.status == value)
    if scope_type == "category":
        return stmt.where(or_(Resource.category_code == value, Resource.category_name == value))
    raise BizException(R.RESOURCE_CHECK_INVALID, f"未知的盘点范围：{scope_type}")


def snapshot_items(db: Session, row: ResourceCheck) -> int:
    """按范围生成明细行（幂等：已有明细则不重复生成）。返回新增行数。"""
    exists = db.scalar(
        select(func.count())
        .select_from(ResourceCheckItem)
        .where(ResourceCheckItem.check_id == row.id, ResourceCheckItem.deleted == 0)
    )
    if exists:
        return 0
    resources = db.scalars(_scope_stmt(row.scope_type or "all", row.scope_value or "")).all()
    if not resources:
        raise BizException(R.RESOURCE_CHECK_INVALID, "盘点范围内没有可盘点的资源")
    for index, res in enumerate(resources, start=1):
        db.add(
            ResourceCheckItem(
                check_id=row.id,
                line_no=index,
                resource_id=res.id,
                resource_code=registry.resource_code_of(res),
                resource_name=res.name or "",
                object_type=res.object_type or "",
                dept_name=res.dept_name or "",
                location=res.location or "",
                expected_status=res.status or "",
                result="pending",
            )
        )
    row.total_lines = len(resources)
    db.flush()
    return len(resources)


def summary(db: Session, row: ResourceCheck) -> dict:
    """按明细**现算**统计（只读，不写库 —— GET 端点用它）。"""
    rows = db.execute(
        select(ResourceCheckItem.result, func.count())
        .where(ResourceCheckItem.check_id == row.id, ResourceCheckItem.deleted == 0)
        .group_by(ResourceCheckItem.result)
    ).all()
    counts = {result: int(cnt or 0) for result, cnt in rows}
    return {
        "total": sum(counts.values()),
        "found": counts.get("found", 0),
        "missing": counts.get("missing", 0),
        "extra": counts.get("extra", 0),
        "pending": counts.get("pending", 0),
    }


def recount(db: Session, row: ResourceCheck) -> dict:
    """按明细重算并**回写**单据上的四个计数（结盘后要留痕，不能只靠现算）。"""
    data = summary(db, row)
    row.total_lines = data["total"]
    row.found_lines = data["found"]
    row.missing_lines = data["missing"]
    row.extra_lines = data["extra"]
    db.flush()
    return data


# ---------------- CRUD ----------------


def create_resource_check(db: Session, data: dict, user: Any) -> ResourceCheck:
    values = _validate(db, data)
    row = ResourceCheck(
        check_no=next_unique_no(db, "resource_check", ResourceCheck, "check_no"),
        status="draft",
        owner_id=getattr(user, "id", None),
    )
    apply_values(row, values, user, is_new=True)
    if not row.owner_name:
        row.owner_name = _operator_name(user)
    db.add(row)
    db.flush()
    snapshot_items(db, row)
    recount(db, row)
    return row


def update_resource_check(db: Session, row: ResourceCheck, data: dict, user: Any) -> None:
    """编辑：**范围不可改**（改了等于换一张盘点单），只允许名称 / 计划日 / 负责人 / 备注。"""
    values = _validate(db, data, partial=True)
    for key in ("scope_type", "scope_value"):
        values.pop(key, None)
    apply_values(row, values, user)
    bump(db, row)


def check_items(db: Session, check_id: int, *, result: str = "", q: str = "", limit: int = 500) -> list[dict]:
    stmt = select(ResourceCheckItem).where(
        ResourceCheckItem.check_id == check_id, ResourceCheckItem.deleted == 0
    )
    if result:
        stmt = stmt.where(ResourceCheckItem.result == result)
    kw = (q or "").strip()
    if kw:
        like = f"%{kw}%"
        stmt = stmt.where(
            or_(
                ResourceCheckItem.resource_code.like(like),
                ResourceCheckItem.resource_name.like(like),
                ResourceCheckItem.dept_name.like(like),
                ResourceCheckItem.location.like(like),
            )
        )
    rows = db.scalars(stmt.order_by(ResourceCheckItem.line_no, ResourceCheckItem.id).limit(limit)).all()
    return [check_item_out(r) for r in rows]


# ---------------- 扫码 ----------------


def _resolve_resource(db: Session, code: str) -> Resource | None:
    res = registry.resolve_code(db, code)
    if res is not None:
        return res
    alias = rc.resolve_alias(db, code)
    if alias and alias.get("resourceId"):
        row = db.get(Resource, int(alias["resourceId"]))
        if row is not None and row.deleted == 0:
            return row
    return None


def scan_resource(db: Session, row: ResourceCheck, code: str, user: Any) -> dict:
    """扫码登记一条明细。

    Returns:
        `{"item": {...}, "duplicate": bool, "summary": {...}}`

    Raises:
        BizException: 97013 单据不在盘点中；97026 编码解析不到资源。
    """
    if row.status != "counting":
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "只有「盘点中」的单据可以扫码")
    value = (code or "").strip()
    if not value:
        raise BizException(R.RESOURCE_SCAN_INVALID, "请输入或扫描资源编码")
    res = _resolve_resource(db, value)
    if res is None or res.deleted != 0 or (res.status or "") in EXCLUDED_STATUSES:
        raise BizException(R.RESOURCE_SCAN_INVALID, f"编码「{value}」解析不到可用资源")

    item = db.scalar(
        select(ResourceCheckItem).where(
            ResourceCheckItem.check_id == row.id,
            ResourceCheckItem.resource_id == res.id,
            ResourceCheckItem.deleted == 0,
        )
    )
    duplicate = False
    if item is None:
        # 范围外盘到：建 extra 行（现场多出来的资产本身要留痕）
        max_line = db.scalar(
            select(func.max(ResourceCheckItem.line_no)).where(
                ResourceCheckItem.check_id == row.id, ResourceCheckItem.deleted == 0
            )
        )
        item = ResourceCheckItem(
            check_id=row.id,
            line_no=int(max_line or 0) + 1,
            resource_id=res.id,
            resource_code=registry.resource_code_of(res),
            resource_name=res.name or "",
            object_type=res.object_type or "",
            dept_name=res.dept_name or "",
            location=res.location or "",
            expected_status=res.status or "",
            result="extra",
        )
        db.add(item)
        db.flush()
    elif item.result in ("found", "extra"):
        # 已经扫过（`extra` 行第一次扫码时就已登记），重复扫幂等、不改 `scanned_at`
        duplicate = True

    if not duplicate:
        if item.result in ("pending", "missing"):
            item.result = "found"
        item.scanned_at = datetime.now()
        item.scanned_by = _operator_name(user)
        item.scanned_code = value[:64]
        db.flush()
    summary = recount(db, row)
    return {"item": check_item_out(item), "duplicate": duplicate, "summary": summary}


# ---------------- 结盘副作用（由 wiring 订阅调用） ----------------


def write_check_events(
    db: Session,
    row: ResourceCheck,
    *,
    operator_id: int | None = None,
    operator_name: str = "",
) -> int:
    """结盘：未盘到的置 `missing`，并给每条差异行写一条资源生命周期事件。

    **只写事件，不改资源状态** —— 「盘不到」怎么处置（报废 / 调拨 / 继续找）由人另行发起。
    """
    items = db.scalars(
        select(ResourceCheckItem).where(
            ResourceCheckItem.check_id == row.id,
            ResourceCheckItem.deleted == 0,
            ResourceCheckItem.result.in_(("pending", "missing")),
        )
    ).all()
    written = 0
    for item in items:
        if item.result == "pending":
            item.result = "missing"
        registry.add_event(
            db,
            resource_id=item.resource_id,
            event_type="check",
            ref_type="resource_check",
            ref_id=row.id,
            ref_no=row.check_no,
            summary=f"盘点 {row.check_no}：{'未盘到' if item.result == 'missing' else '范围外盘到'}",
            detail=f"盘点单 {row.check_no}（{row.name or '未命名'}）结盘",
            operator_id=operator_id,
            operator_name=operator_name,
        )
        written += 1
    extras = db.scalars(
        select(ResourceCheckItem).where(
            ResourceCheckItem.check_id == row.id,
            ResourceCheckItem.deleted == 0,
            ResourceCheckItem.result == "extra",
        )
    ).all()
    for item in extras:
        registry.add_event(
            db,
            resource_id=item.resource_id,
            event_type="check",
            ref_type="resource_check",
            ref_id=row.id,
            ref_no=row.check_no,
            summary=f"盘点 {row.check_no}：范围外盘到",
            detail=f"盘点单 {row.check_no}（{row.name or '未命名'}）结盘",
            operator_id=operator_id,
            operator_name=operator_name,
        )
        written += 1
    row.done_date = datetime.now().date()
    # `SessionLocal(autoflush=False)`：明细的 result 改动必须先 flush，聚合查询才看得到
    db.flush()
    recount(db, row)
    db.flush()
    return written
