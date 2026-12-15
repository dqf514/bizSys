"""MES 域的 WBS 自动单据构造器（0.53.0，线上全流程测试 P1-1）。

`project/autodocs.py` 只持有注册表与幂等口径，**构造器由单据所属域自己提供** ——
本模块提供「WBS 工序完工 → 自动建工单」这一类。

幂等键：`(project_no, process_step_no)` —— 工单没有 `wbs_code` 列，工序号就是 WBS 编码；
同一工序回退后重新提交不会重复建单。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.mes.models import WorkOrder
from app.modules.mes.service import create_work_order


def _username_of(db: Session, user_id: Any) -> str:
    """WBS 行负责人 id → 账号（工单的 `operator_id` 存账号，不是 id）。"""
    if not user_id:
        return ""
    from app.modules.auth.models import User

    row = db.get(User, int(user_id))
    return (row.username or "") if row else ""


def work_order_exists(db: Session, project: Any, task: Any) -> bool:
    """该 WBS 行是否已经建过工单（幂等判重）。"""
    return (
        db.scalar(
            select(WorkOrder.id).where(
                WorkOrder.project_no == str(getattr(project, "project_no", "") or ""),
                WorkOrder.process_step_no == str(getattr(task, "wbs_code", "") or ""),
                WorkOrder.deleted == 0,
            )
        )
        is not None
    )


def build_work_order(db: Session, project: Any, task: Any, user: Any) -> str:
    """按 WBS 行建工单草稿（`pending`），返回工单号。**不 commit**。"""
    wbs_code = str(getattr(task, "wbs_code", "") or "")
    name = str(getattr(task, "task_name", "") or "")
    data: dict[str, Any] = {
        "project_no": str(getattr(project, "project_no", "") or ""),
        "process_step_no": wbs_code,
        "remark": f"由 WBS 工序 {wbs_code} {name} 自动生成",
    }
    operator = _username_of(db, getattr(task, "owner_id", None))
    if operator:
        data["operator_id"] = operator
    row = create_work_order(db, data, user)
    return row.work_order_no
