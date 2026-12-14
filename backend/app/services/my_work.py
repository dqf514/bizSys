"""员工侧「我今天要做的」口径（单一来源，N4 / 0.43.0）。

背景
----
一线员工登录后看到的是「全量菜单减去没授权的」，而不是「我该处理的那几件事」。
0.43.0 起工作台第一屏给出四段聚合 —— **审批待办 / 我负责的任务 / 指派给我的工单 /
待我处理的检验**，每行带 `link` 直跳具体单据。

口径放在 `app/services/`（跨域只读服务，不属于任何模块，与 `task_groups.py` /
`resource_refs.py` / `sample_movements.py` 同规格）：**只读、不 commit、不写库**；
模型一律**函数内导入**，避免跨域模块级依赖。

**为什么不让 AI 每日摘要继续自己查**：`aicenter/digest.py::collect_todos` 原本就地写了
「审批待办 + 逾期/临期任务」两条查询，与本模块的待办口径是两份真相。这里把查询收成
`approval_todos()` / `in_progress_tasks()`，`digest.py` 改为调用本模块（`running_only=True` /
`due_within_days=3` 保持它原有的收窄口径），**两处共用一份谓词**。

每段的口径：

| 段 | 谓词 | 权限点（无权限则该段不返回） |
| --- | --- | --- |
| 审批待办 | `approval_task.assignee_id = 我` 且 `status='pending'` | `approval:view` |
| 我负责的任务 | `task_task.owner_id = 我` 且 `status='in_progress'` | `task:list` |
| 指派给我的工单 | `mes_work_order.operator_id = 我的 username` 且状态在办 | `mes:workOrder:list` |
| 待我处理的检验 | `qms_inspection.inspector = 我的 username` 且状态在办 | `quality:inspection:list` |

检验单这里**比计划多收了 `pending`**：计划口径是「待我判定」（`inspecting`），但
`inspector` 已经是我的 `pending` 单同样在等我开工 —— 只收 `inspecting` 会让「刚派给我、
还没开始」的检验从工作台上消失。`judged` 一律不收（已判定 = 不再是我的活）。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

#: 各段默认返回行数（`count` 始终是**全量**计数，不受 limit 影响）
DEFAULT_LIMIT = 8

#: 工单 / 检验的「在办」状态白名单（与各自 `flows.py` 的状态机一致）
WORK_ORDER_OPEN_STATES = ("pending", "in_progress")
INSPECTION_OPEN_STATES = ("pending", "inspecting")


def _fmt_dt(value: Any) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


def _fmt_date(value: Any) -> str:
    return value.strftime("%Y-%m-%d") if value else ""


def approval_todos(db: Session, user: Any, *, limit: int = DEFAULT_LIMIT, running_only: bool = False) -> dict:
    """我的审批待办。

    `running_only=True` 额外要求实例仍是 `running` —— AI 每日摘要用它排除
    「实例已结束但待办行没清」的陈旧行；工作台默认**不收窄**，与审批中心「我的待办」
    页签看到的集合保持一致（那里也不按实例状态过滤）。
    """
    from app.modules.approval.models import ApprovalInstance, ApprovalTask

    conds = [
        ApprovalTask.deleted == 0,
        ApprovalTask.assignee_id == user.id,
        ApprovalTask.status == "pending",
    ]
    if running_only:
        conds.append(ApprovalInstance.status == "running")

    count_stmt = select(func.count(ApprovalTask.id)).join(
        ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id
    )
    count = db.scalar(count_stmt.where(*conds)) or 0

    rows = db.execute(
        select(ApprovalTask, ApprovalInstance)
        .join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
        .where(*conds)
        .order_by(ApprovalTask.id.desc())
        .limit(limit)
    ).all()
    items = [
        {
            "taskId": task.id,
            "instanceId": inst.id,
            "bizType": inst.biz_type,
            "bizId": inst.biz_id,
            "title": inst.title,
            "nodeName": task.node_name,
            "initiatorName": inst.initiator_name,
            "createTime": _fmt_dt(inst.create_time),
        }
        for task, inst in rows
    ]
    return {"count": int(count), "items": items}


def in_progress_tasks(
    db: Session, user: Any, *, limit: int = DEFAULT_LIMIT, due_within_days: int | None = None
) -> dict:
    """我负责的进行中任务。

    `due_within_days` 给出时只收「计划完成日 ≤ 今天 + N 天」的任务（AI 每日摘要的
    逾期 / 临期口径）；为 None 时返回全部进行中任务（工作台口径）。
    `overdue` 按「计划完成日 < 今天」现算，**不落库**。
    """
    from app.modules.task.models import Task

    today = date.today()
    conds = [
        Task.deleted == 0,
        Task.owner_id == user.id,
        Task.status == "in_progress",
    ]
    if due_within_days is not None:
        conds.append(Task.plan_finish_date.is_not(None))
        conds.append(Task.plan_finish_date <= today + timedelta(days=due_within_days))

    count = db.scalar(select(func.count(Task.id)).where(*conds)) or 0
    rows = db.scalars(
        select(Task)
        .where(*conds)
        # 「没填计划完成日」的排最后 —— MySQL 不认 `NULLS LAST`，用 case 表达式保持可移植
        .order_by(
            case((Task.plan_finish_date.is_(None), 1), else_=0),
            Task.plan_finish_date,
            Task.id.desc(),
        )
        .limit(limit)
    ).all()
    items = [
        {
            "id": t.id,
            "taskNo": t.task_no or "",
            "taskName": t.task_name,
            "planFinishDate": _fmt_date(t.plan_finish_date),
            "overdue": bool(t.plan_finish_date and t.plan_finish_date < today),
        }
        for t in rows
    ]
    return {"count": int(count), "items": items}


def my_work_orders(db: Session, username: str, *, limit: int = DEFAULT_LIMIT) -> dict:
    """指派给我的工单（`operator_id` 存的是 `sys_user.username`，不是 id）。"""
    from app.modules.mes.models import WorkOrder
    from app.modules.modelcenter.status_canon import label_of

    username = (username or "").strip()
    if not username:
        return {"count": 0, "items": []}

    conds = [
        WorkOrder.deleted == 0,
        WorkOrder.operator_id == username,
        WorkOrder.status.in_(WORK_ORDER_OPEN_STATES),
    ]
    count = db.scalar(select(func.count(WorkOrder.id)).where(*conds)) or 0
    rows = db.scalars(
        select(WorkOrder).where(*conds).order_by(WorkOrder.id.desc()).limit(limit)
    ).all()
    items = [
        {
            "id": w.id,
            "workOrderNo": w.work_order_no,
            "projectNo": w.project_no,
            "partNo": w.part_no,
            "processStepNo": w.process_step_no,
            "status": w.status,
            "statusText": label_of("mes_work_order", w.status),
        }
        for w in rows
    ]
    return {"count": int(count), "items": items}


def pending_inspections(db: Session, username: str, *, limit: int = DEFAULT_LIMIT) -> dict:
    """待我处理的检验（`inspector` 存的是 `sys_user.username`）。"""
    from app.modules.modelcenter.status_canon import label_of
    from app.modules.quality.models import Inspection

    username = (username or "").strip()
    if not username:
        return {"count": 0, "items": []}

    conds = [
        Inspection.deleted == 0,
        Inspection.inspector == username,
        Inspection.status.in_(INSPECTION_OPEN_STATES),
    ]
    count = db.scalar(select(func.count(Inspection.id)).where(*conds)) or 0
    rows = db.scalars(
        select(Inspection).where(*conds).order_by(Inspection.id.desc()).limit(limit)
    ).all()
    items = [
        {
            "id": i.id,
            "inspectionNo": i.inspection_no,
            "inspectionType": i.inspection_type,
            "projectNo": i.project_no,
            "partNo": i.part_no,
            "sourceNo": i.source_no,
            "status": i.status,
            "statusText": label_of("qms_inspection", i.status),
            "inspectDate": _fmt_date(i.inspect_date),
        }
        for i in rows
    ]
    return {"count": int(count), "items": items}
