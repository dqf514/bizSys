"""WBS 工序更新履历（0.55.0，统一写入口）。

所有对 `prj_project_task` 的可见变更（新增 / 编辑差异 / 接收 / 进度 / 提交 / 回退 / 删除 /
建议工时修改）都通过 `write_change()` 追加一行 `prj_task_change_log`；不 commit，随业务事务提交。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.modules.project.models import ProjectTask, ProjectTaskChangeLog


def _operator(user: Any) -> tuple[int | None, str]:
    if user is None:
        return None, ""
    uid = getattr(user, "id", None)
    name = getattr(user, "name", "") or getattr(user, "username", "") or ""
    return (int(uid) if uid is not None else None), str(name)[:64]


def write_change(
    db: Session,
    row: ProjectTask,
    action: str,
    user: Any = None,
    *,
    summary: str = "",
    field_name: str = "",
    old_value: Any = "",
    new_value: Any = "",
) -> ProjectTaskChangeLog:
    """追加一条工序更新履历（**不 commit**）。"""
    uid, uname = _operator(user)
    log = ProjectTaskChangeLog(
        project_task_id=int(row.id),
        project_id=int(row.project_id),
        wbs_code=(row.wbs_code or "")[:32],
        action=(action or "")[:24],
        field_name=(field_name or "")[:32],
        old_value=str("" if old_value is None else old_value)[:255],
        new_value=str("" if new_value is None else new_value)[:255],
        summary=(summary or "")[:500],
        operator_id=uid,
        operator_name=uname,
        create_by=uid,
        update_by=uid,
    )
    db.add(log)
    db.flush()
    return log


def change_out(log: ProjectTaskChangeLog) -> dict:
    return {
        "id": log.id,
        "projectTaskId": log.project_task_id,
        "projectId": log.project_id,
        "wbsCode": log.wbs_code or "",
        "action": log.action or "",
        "fieldName": log.field_name or "",
        "oldValue": log.old_value or "",
        "newValue": log.new_value or "",
        "summary": log.summary or "",
        "operatorId": log.operator_id,
        "operatorName": log.operator_name or "",
        "createTime": log.create_time.strftime("%Y-%m-%d %H:%M:%S") if log.create_time else "",
    }


__all__ = ["change_out", "write_change"]
