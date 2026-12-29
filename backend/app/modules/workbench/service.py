"""工作台聚合服务（N4 / 0.43.0）。

四段：**审批待办 / 我负责的任务 / 指派给我的工单 / 待我处理的检验**。

口径：

- **每段按对应 list 权限判断，无权限则该段不返回**（不是返回空数组）——
  员工不该在工作台上看到自己根本进不去的模块；前端也不用再判一次权限。
- 查询谓词全部来自 `app/services/my_work.py`（跨域只读服务），本模块**不另写一套**，
  也不 commit、不写库。
- `link` 由服务端下发：前端不做「哪个模块的详情页怎么跳」的二次判断。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.deps import SUPER_ROLE, user_perms, user_roles
from app.services import my_work

#: 段 key → 该段需要的 list 权限点（段顺序即工作台展示顺序）
SECTION_PERMS: dict[str, str] = {
    "approval": "approval:view",
    "task": "task:list",
    "workOrder": "mes:workOrder:list",
    "inspection": "quality:inspection:list",
}

#: 台账详情深链（`LedgerPage.vue` 认 `?id=`）
WORK_ORDER_PATH = "/modelcenter/work-orders"
INSPECTION_PATH = "/modelcenter/inspections"


def _with_link(items: list[dict], build) -> list[dict]:
    return [{**item, "link": build(item)} for item in items]


def my_work_sections(db: Session, user: Any) -> dict:
    """当前用户的「我今天要做的」。**仅登录即可** —— 段内自己按权限裁剪。"""
    perms = user_perms(user, db)
    is_super = SUPER_ROLE in user_roles(user, db)

    def allowed(code: str) -> bool:
        return is_super or code in perms

    sections: list[dict] = []

    if allowed(SECTION_PERMS["approval"]):
        data = my_work.approval_todos(db, user)
        sections.append(
            {
                "key": "approval",
                "count": data["count"],
                "items": _with_link(data["items"], lambda i: f"/approval?instanceId={i['instanceId']}"),
            }
        )

    if allowed(SECTION_PERMS["task"]):
        data = my_work.in_progress_tasks(db, user)
        sections.append(
            {
                "key": "task",
                "count": data["count"],
                "items": _with_link(data["items"], lambda i: f"/task/tasks/{i['id']}"),
            }
        )

    if allowed(SECTION_PERMS["workOrder"]):
        data = my_work.my_work_orders(db, user.username)
        sections.append(
            {
                "key": "workOrder",
                "count": data["count"],
                "items": _with_link(data["items"], lambda i: f"{WORK_ORDER_PATH}?id={i['id']}"),
            }
        )

    if allowed(SECTION_PERMS["inspection"]):
        data = my_work.pending_inspections(db, user.username)
        sections.append(
            {
                "key": "inspection",
                "count": data["count"],
                "items": _with_link(data["items"], lambda i: f"{INSPECTION_PATH}?id={i['id']}"),
            }
        )

    return {"sections": sections, "total": sum(s["count"] for s in sections)}


def ops_metrics(db: Session, center: str = "") -> dict:
    """运营概览指标聚合：center 传 biz_center 中心码（wt/mc/cfd）时按对应 biz_block 过滤。"""
    from datetime import date

    from sqlalchemy import func, select

    from app.modules.asset.models import ToolLoan
    from app.modules.contract.models import Contract
    from app.modules.mes.models import Kitting
    from app.modules.opsitem.models import OpsActionItem
    from app.modules.settings import service as settings_svc
    from app.modules.task.models import Task
    from app.services.biz_routing import center_map

    bb = ""
    center_label = ""
    if center:
        info = center_map(db).get(center) or {}
        bb = info.get("bizBlock") or ""
        center_label = info.get("label") or center

    t_base = select(func.count()).select_from(Task).where(Task.deleted == 0)
    if bb:
        t_base = t_base.where(Task.biz_block == bb)
    task_in_progress = db.scalar(t_base.where(Task.status == "in_progress")) or 0
    task_draft = db.scalar(t_base.where(Task.status == "draft")) or 0
    task_overdue = (
        db.scalar(
            t_base.where(
                Task.status == "in_progress", Task.plan_finish_date.is_not(None), Task.plan_finish_date < date.today()
            )
        )
        or 0
    )

    c_stmt = select(func.count()).select_from(Contract).where(Contract.deleted == 0)
    if center:
        c_stmt = c_stmt.where((Contract.lead_center == center) | (Contract.biz_block == bb))
    contract_approving = db.scalar(c_stmt.where(Contract.status == "approving")) or 0

    item_stmt = (
        select(func.count())
        .select_from(OpsActionItem)
        .where(OpsActionItem.deleted == 0, OpsActionItem.status.in_(("open", "processing")))
    )
    if center:
        item_stmt = item_stmt.where(OpsActionItem.center == center)
    open_items = db.scalar(item_stmt) or 0
    shortage_items = db.scalar(item_stmt.where(OpsActionItem.item_type == "material_shortage")) or 0

    kit_q = select(func.count()).select_from(Kitting).where(Kitting.deleted == 0, Kitting.status == "shortage")
    tool_overdue = (
        db.scalar(
            select(func.count())
            .select_from(ToolLoan)
            .where(
                ToolLoan.deleted == 0,
                ToolLoan.status == "borrowed",
                ToolLoan.due_date.is_not(None),
                ToolLoan.due_date < date.today(),
            )
        )
        or 0
    )

    # 审批中实例（按中心 biz_block 过滤；全局含 NULL 通用审批）
    from app.modules.approval.models import ApprovalInstance

    ap_stmt = (
        select(func.count())
        .select_from(ApprovalInstance)
        .where(ApprovalInstance.deleted == 0, ApprovalInstance.status == "running")
    )
    if bb:
        ap_stmt = ap_stmt.where(ApprovalInstance.biz_block == bb)

    return {
        "center": center,
        "centerLabel": center_label or settings_svc.get_value(db, "site.name") or "",
        "bizBlock": bb,
        "taskInProgress": int(task_in_progress),
        "taskDraft": int(task_draft),
        "taskOverdue": int(task_overdue),
        "contractApproving": int(contract_approving),
        "openOpsItems": int(open_items),
        "materialShortageItems": int(shortage_items),
        "kittingShortage": int(db.scalar(kit_q) or 0) if not bb else 0,
        "toolLoanOverdue": int(tool_overdue) if not center else int(tool_overdue),
        "runningApprovals": int(db.scalar(ap_stmt) or 0),
    }
