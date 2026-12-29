"""统一运营事项服务：ensure_item 幂等生成/更新、close_items 自动闭环、action 人工流转。

本模块不自己 commit（事务边界归调用方 router / 业务主事务）。
"""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common import notify as notify_svc
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.opsitem.models import ACTIVE_STATUSES, OpsActionItem
from app.services.numbering import next_no

PRIORITY_RANK = {"low": 1, "normal": 2, "high": 3, "urgent": 4}

# 事项类型中文标签（服务端口径，供列表/导出直接展示）
ITEM_TYPE_LABELS = {
    "contract_to_dispatch": "合同待办委托/立项",
    "material_shortage": "物料缺料处理",
    "material_apply": "物料待申领",
    "tool_borrow": "工具仪器待借用",
    "tool_overdue": "工具仪器逾期未还",
    "metrology_invalid": "计量有效性风险",
    "schedule_conflict": "排程资源冲突",
    "plan_changed": "计划变更待确认",
    "kitting_fail": "齐套核验异常",
    "delivery_handover": "跨中心交付移交",
    "permit_missing": "作业许可待落实",
    "intg_failed": "外部集成失败补偿",
    "task_pending_assign": "任务待指派负责人",
}

STATUS_LABELS = {
    "open": "待处理",
    "processing": "处理中",
    "resolved": "已处理待确认",
    "closed": "已关闭",
    "cancelled": "已取消",
}


def _t(v: datetime | None) -> str:
    return v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else ""


def item_out(row: OpsActionItem) -> dict[str, Any]:
    return {
        "id": row.id,
        "itemNo": row.item_no or "",
        "itemType": row.item_type,
        "itemTypeLabel": ITEM_TYPE_LABELS.get(row.item_type, row.item_type),
        "bizType": row.biz_type or "",
        "bizId": row.biz_id,
        "bizNo": row.biz_no or "",
        "title": row.title or "",
        "content": row.content or "",
        "priority": row.priority or "normal",
        "status": row.status,
        "statusLabel": STATUS_LABELS.get(row.status, row.status or ""),
        "assigneeId": row.assignee_id,
        "assigneeName": row.assignee_name or "",
        "deptId": row.dept_id,
        "center": row.center or "",
        "dueAt": _t(row.due_at),
        "resolvedAt": _t(row.resolved_at),
        "closedAt": _t(row.closed_at),
        "resolution": row.resolution or "",
        "link": row.link or "",
        "version": row.version or 1,
        "quantity": float(row.quantity) if row.quantity is not None else None,
        "createTime": _t(row.create_time),
    }


def ensure_item(
    db: Session,
    *,
    item_type: str,
    dedupe_key: str,
    title: str,
    content: str = "",
    biz_type: str = "",
    biz_id: int | None = None,
    biz_no: str = "",
    priority: str = "normal",
    assignee_id: int | None = None,
    assignee_name: str = "",
    center: str = "",
    dept_id: int | None = None,
    link: str = "",
    due_at: datetime | None = None,
    quantity: float | None = None,
    notify: bool = True,
    exclude_user_id: int | None = None,
) -> tuple[OpsActionItem, bool]:
    """按 (item_type, dedupe_key) 幂等创建或更新活跃事项。

    返回 (item, created)。已存在活跃事项时只刷新上下文与优先级，不重复发相同通知；
    只有「新升级为高优先级」或「新指定了责任人」才补发通知。
    """
    active_key = f"{item_type}:{dedupe_key}"[:180]
    existing = db.scalar(
        select(OpsActionItem).where(
            OpsActionItem.active_key == active_key,
            OpsActionItem.deleted == 0,
        )
    )
    priority = priority if priority in PRIORITY_RANK else "normal"
    if existing:
        upgraded = PRIORITY_RANK.get(priority, 2) > PRIORITY_RANK.get(existing.priority or "normal", 2)
        new_assignee = bool(assignee_id) and assignee_id != existing.assignee_id
        existing.title = title[:255]
        existing.content = content
        existing.priority = priority
        if assignee_id:
            existing.assignee_id = assignee_id
            if assignee_name:
                existing.assignee_name = assignee_name
        if link:
            existing.link = link
        if due_at:
            existing.due_at = due_at
        if quantity is not None:
            existing.quantity = quantity
        if center:
            existing.center = center
        if existing.status == "resolved" and upgraded:
            existing.status = "open"
            existing.resolved_at = None
        existing.update_time = datetime.now()
        db.flush()
        if notify and (upgraded or new_assignee) and existing.assignee_id:
            notify_svc.notify(
                db,
                [existing.assignee_id],
                f"[事项提醒] {existing.title}",
                (existing.content or "")[:500],
                biz_type="ops_item",
                biz_id=existing.id,
                link=existing.link or "/workbench",
                exclude_user_id=exclude_user_id,
            )
        return existing, False

    row = OpsActionItem(
        item_no="",
        item_type=item_type,
        biz_type=biz_type,
        biz_id=biz_id,
        biz_no=biz_no or "",
        dedupe_key=dedupe_key[:128],
        active_key=active_key,
        title=title[:255],
        content=content,
        priority=priority,
        status="open",
        assignee_id=assignee_id,
        assignee_name=assignee_name or "",
        dept_id=dept_id,
        center=center or "",
        due_at=due_at,
        link=link or "",
        quantity=quantity,
    )
    try:
        row.item_no = next_no(db, "ops_item")
    except BizException:
        # 未配置编号规则时降级用安全唯一串（不阻塞业务主事务），管理员配置规则后新单自动恢复正式编号
        import uuid

        row.item_no = f"SX{uuid.uuid4().hex[:14]}"
    db.add(row)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        # 并发下另一个事务已建同 active_key：返回已存在行
        dup = db.scalar(select(OpsActionItem).where(OpsActionItem.active_key == active_key))
        if dup is not None:
            return dup, False
        raise
    if notify and assignee_id:
        notify_svc.notify(
            db,
            [assignee_id],
            f"[待办事项] {title}",
            (content or "")[:500],
            biz_type="ops_item",
            biz_id=row.id,
            link=link or "/workbench",
            exclude_user_id=exclude_user_id,
        )
    return row, True


def close_items(
    db: Session,
    item_type: str,
    dedupe_key: str,
    *,
    resolution: str = "业务条件已满足自动闭环",
    to_status: str = "closed",
) -> int:
    rows = list(
        db.scalars(
            select(OpsActionItem).where(
                OpsActionItem.item_type == item_type,
                OpsActionItem.dedupe_key == dedupe_key,
                OpsActionItem.status.in_(ACTIVE_STATUSES),
                OpsActionItem.deleted == 0,
            )
        ).all()
    )
    now = datetime.now()
    for r in rows:
        r.status = to_status
        r.resolution = (resolution or "")[:1000]
        r.closed_at = now if to_status in ("closed", "cancelled") else None
        r.resolved_at = r.resolved_at or now
        r.active_key = None if to_status not in ACTIVE_STATUSES else r.active_key
        r.update_time = now
    db.flush()
    return len(rows)


ACTIONS: dict[str, tuple[set[str], str]] = {
    "claim": ({"open"}, "processing"),
    "resolve": ({"open", "processing"}, "resolved"),
    "close": ({"open", "processing", "resolved"}, "closed"),
    "reopen": ({"resolved", "closed"}, "open"),
    "cancel": ({"open", "processing", "resolved"}, "cancelled"),
}


def apply_action(
    db: Session,
    row: OpsActionItem,
    action: str,
    *,
    operator_id: int,
    resolution: str = "",
    assignee_id: int | None = None,
    assignee_name: str = "",
) -> OpsActionItem:
    if action == "assign":
        if not assignee_id:
            raise BizException(R.GENERIC_PARAM, "指派必须指定处理人")
        row.assignee_id = assignee_id
        row.assignee_name = assignee_name
        row.update_by = operator_id
        row.update_time = datetime.now()
        db.flush()
        notify_svc.notify(
            db,
            [assignee_id],
            f"[事项指派] {row.title}",
            (row.content or "")[:500],
            biz_type="ops_item",
            biz_id=row.id,
            link=row.link or "/workbench",
            exclude_user_id=operator_id,
        )
        return row

    spec = ACTIONS.get(action)
    if not spec:
        raise BizException(R.GENERIC_PARAM, f"不支持的事项操作：{action}")
    allowed, target = spec
    if row.status not in allowed:
        raise BizException(R.GENERIC_PARAM, f"当前状态「{row.status}」不允许执行该操作")
    if action in ("resolve", "close") and not (resolution or "").strip():
        raise BizException(R.GENERIC_PARAM, "办结/关闭事项必须填写处理说明")
    now = datetime.now()
    row.status = target
    if resolution:
        row.resolution = resolution[:1000]
    if target == "resolved":
        row.resolved_at = now
    if target in ("closed", "cancelled"):
        row.closed_at = now
    if target == "open":
        row.resolved_at = None
        row.closed_at = None
    row.active_key = f"{row.item_type}:{row.dedupe_key}"[:180] if target in ACTIVE_STATUSES else None
    row.update_by = operator_id
    row.update_time = now
    db.flush()
    return row
