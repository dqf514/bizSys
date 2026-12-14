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
