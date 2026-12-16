"""WBS 工序流转（0.51.0）：接收 / 提交 / 回退。

**UI 与塑车云脑一致，底层仍是我们自己的统一底座**：

- 状态：`pending` 未开始 → `to_accept` 待接收 → `doing` 进行中 → `done` 完成；
- 进度与日志仍走 `project/service.py::record_progress`（**单一真相**，项目整体进度照旧加权回算），
  本模块只补「状态 + 工时 + 前置校验」；
- 通知走 `app/common/notify.py`（全站唯一写入口），**不另建待办表**；
- 「提交必须填报工时」先累加到行上的 `actual_man_hours` / `actual_cnc_hours`
  （工时日报明细表 `prj_worklog` 属后续批次，届时改为写明细）。

口径（与塑车云脑逐条对齐）：

| 动作 | 允许状态 | 校验 | 结果 |
| --- | --- | --- | --- |
| 接收 `accept` | 未开始 / 待接收 | 仅负责人 / 项目经理 / 超管 | 进行中 |
| 提交 `submit` | 进行中 | **前置工序必须全部完成** + **必须填报工时** | 完成 + 进度 100 |
| 回退 `rollback` | 非未开始 | 必须有上一道工序 + 必须填原因 | 本行回未开始、上一道回进行中（进度都归零） |
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.events import DocumentStatusChanged, publish
from app.common.notify import notify
from app.core import response as R
from app.core.deps import SUPER_ROLE, user_perms, user_roles
from app.core.exceptions import BizException
from app.modules.project import autodocs
from app.modules.project import change_log as task_change_log
from app.modules.project import service as svc
from app.modules.project.models import Project, ProjectTask

#: 可接收的状态
ACCEPTABLE = ("pending", "to_accept")
#: 前置关系后缀（FS / SS / FF / SF），解析时剥离
_DEP_SUFFIX = re.compile(r"(SS|FF|SF|FS)$", re.IGNORECASE)


def dep_codes(raw: str) -> list[str]:
    """解析前置串：支持逗号 / 中文逗号 / 顿号 / 分号 / 空格分隔，并剥离 FS/SS/FF/SF 后缀。"""
    out: list[str] = []
    for token in re.split(r"[,，、;；\s]+", raw or ""):
        code = _DEP_SUFFIX.sub("", (token or "").strip())
        if code:
            out.append(code)
    return out


def can_flow(db: Session, row: ProjectTask, user: Any) -> bool:
    """工序流转资格：本行负责人 / 有项目编辑权（项目经理、主任）/ 超管。"""
    if SUPER_ROLE in user_roles(user, db):
        return True
    if "project:edit" in user_perms(user, db):
        return True
    return bool(row.owner_id) and int(row.owner_id) == int(getattr(user, "id", 0) or 0)


def _require_flow(db: Session, row: ProjectTask, user: Any, action: str) -> None:
    if not can_flow(db, row, user):
        raise BizException(R.PROJECT_WBS_FLOW_INVALID, f"仅该工序负责人或项目经理可{action}")


def sync_project_status(db: Session, project: Project | None, user: Any) -> str | None:
    """WBS 进度 → 项目生命周期（**只前进、不后退**，P1-2）。

    - 有工序进入「进行中」：planning → executing；
    - 全部工序「完成」：planning / executing → accepting。

    旧实现里项目状态与 WBS 完全脱节：一路停在 planning，直到结项审批才直接跳 closed，
    `executing` / `accepting` 是永远到不了的死状态。
    """
    if project is None:
        return None
    rows = list(
        db.scalars(
            select(ProjectTask).where(ProjectTask.project_id == project.id, ProjectTask.deleted == 0)
        ).all()
    )
    if not rows:
        return None
    current = project.status or ""
    target = current
    if current == "planning" and any((r.status or "") == "doing" for r in rows):
        target = "executing"
    if current in ("planning", "executing") and all((r.status or "") == "done" for r in rows):
        target = "accepting"
    if target == current:
        return None
    project.status = target
    project.version = int(project.version or 0) + 1
    project.update_by = getattr(user, "id", None)
    db.flush()
    publish(
        DocumentStatusChanged(
            biz_type="project",
            biz_id=int(project.id),
            doc_label=project.name or project.project_no,
            from_status=current,
            to_status=target,
            operator_id=int(getattr(user, "id", 0) or 0),
            db=db,
        )
    )
    return target


def _link(project: Project) -> str:
    return f"/modelcenter/projects/{project.id}"


def _notify(
    db: Session,
    targets: list[int],
    title: str,
    content: str,
    project: Project,
    row: ProjectTask,
    user: Any,
) -> None:
    notify(
        db,
        [t for t in targets if t],
        title,
        content,
        biz_type="prj_project_task",
        biz_id=row.id,
        link=_link(project),
        exclude_user_id=getattr(user, "id", None),
        create_by=getattr(user, "id", None),
    )


def accept(db: Session, row: ProjectTask, user: Any) -> dict:
    """接收 / 开工：未开始或待接收 → 进行中。"""
    project = db.get(Project, row.project_id)
    svc.assert_project_writable(project, "接收 WBS 工序")
    _require_flow(db, row, user, "接收")
    if (row.status or "") not in ACCEPTABLE:
        raise BizException(R.PROJECT_WBS_FLOW_INVALID, f"当前状态「{row.status}」不能接收（仅未开始 / 待接收可接收）")
    row.status = "doing"
    row.update_by = getattr(user, "id", None)
    db.flush()
    task_change_log.write_change(
        db,
        row,
        "accept",
        user,
        summary="接收工序，进入进行中",
        field_name="status",
        old_value="pending",
        new_value="doing",
    )
    if project is not None:
        _notify(
            db,
            [project.manager_id or 0],
            f"工序已接收：{row.wbs_code or ''} {row.task_name}",
            f"项目 {project.project_no} 的工序已被接收并进入「进行中」。",
            project,
            row,
            user,
        )
    sync_project_status(db, project, user)
    return {"id": row.id, "status": row.status}


def submit(
    db: Session,
    row: ProjectTask,
    user: Any,
    *,
    man_hours: float = 0,
    cnc_hours: float = 0,
    note: str = "",
    work_date: date | None = None,
) -> dict:
    """提交完工：进行中 → 完成（前置必须全部完成，且必须填报工时）。"""
    project = db.get(Project, row.project_id)
    svc.assert_project_writable(project, "提交 WBS 工序")
    _require_flow(db, row, user, "提交")
    if (row.status or "") != "doing":
        raise BizException(R.PROJECT_WBS_FLOW_INVALID, f"仅「进行中」的工序可提交，当前：{row.status or '未开始'}")
    if man_hours < 0 or cnc_hours < 0:
        raise BizException(R.PROJECT_WBS_FLOW_INVALID, "工时不能为负数")
    if man_hours <= 0 and cnc_hours <= 0:
        raise BizException(R.PROJECT_WBS_FLOW_INVALID, "提交前必须填报本工序的人员或设备工时")

    # 前置工序必须全部完成（禁止越序提交）
    codes = dep_codes(row.depends_on or "")
    if codes:
        rows = list(
            db.scalars(
                select(ProjectTask).where(
                    ProjectTask.project_id == row.project_id,
                    ProjectTask.deleted == 0,
                    ProjectTask.wbs_code.in_(codes),
                )
            ).all()
        )
        blocking = [r for r in rows if (r.status or "") != "done"]
        if blocking:
            detail = "、".join(f"{r.wbs_code} {r.task_name}（{r.status or '未开始'}）" for r in blocking)
            raise BizException(R.PROJECT_WBS_FLOW_INVALID, f"前置工序未完成，不能提交：{detail}")

    row.actual_man_hours = float(row.actual_man_hours or 0) + float(man_hours)
    row.actual_cnc_hours = float(row.actual_cnc_hours or 0) + float(cnc_hours)
    svc.record_progress(
        db,
        row,
        progress=100,
        note=note or "工序提交完工",
        actual_date=work_date or date.today(),
        user=user,
    )
    row.status = "done"
    db.flush()
    task_change_log.write_change(
        db,
        row,
        "submit",
        user,
        summary=f"提交完工：人员 {float(man_hours or 0):g}h / 设备 {float(cnc_hours or 0):g}h"
        + (f"：{note.strip()}" if note and note.strip() else ""),
        field_name="status",
        old_value="doing",
        new_value="done",
    )
    # 全流程自动触发：工序完工 → 按该行声明自动建下游单据（工单 / 检验 / 发运，幂等）
    auto_docs: list[dict] = []
    if project is not None:
        for res in autodocs.build_for(db, project, row, user, None):
            auto_docs.append(
                {"docType": res.doc_type, "wbsCode": res.wbs_code, "status": res.status, "docNo": res.doc_no}
            )
    if project is not None:
        _notify(
            db,
            [project.manager_id or 0],
            f"工序已完工：{row.wbs_code or ''} {row.task_name}",
            f"项目 {project.project_no} 的工序已提交完工（人员 {man_hours}h / 设备 {cnc_hours}h）。",
            project,
            row,
            user,
        )
    sync_project_status(db, project, user)
    return {
        "id": row.id,
        "status": row.status,
        "progress": row.progress,
        "actualManHours": float(row.actual_man_hours or 0),
        "actualCncHours": float(row.actual_cnc_hours or 0),
        "autoDocs": auto_docs,
    }


def rollback(db: Session, row: ProjectTask, user: Any, *, reason: str) -> dict:
    """回退：本行回「未开始」，上一道工序回「进行中」，两边进度都归零。"""
    project = db.get(Project, row.project_id)
    svc.assert_project_writable(project, "回退 WBS 工序")
    _require_flow(db, row, user, "回退")
    text = (reason or "").strip()
    if not text:
        raise BizException(R.PROJECT_WBS_FLOW_INVALID, "回退必须填写原因")
    if (row.status or "pending") == "pending":
        raise BizException(R.PROJECT_WBS_FLOW_INVALID, "该工序尚未开始，无需回退")

    prev = db.scalar(
        select(ProjectTask)
        .where(
            ProjectTask.project_id == row.project_id,
            ProjectTask.deleted == 0,
            ProjectTask.wbs_code != "",
            ProjectTask.wbs_code < (row.wbs_code or ""),
        )
        .order_by(ProjectTask.wbs_code.desc())
        .limit(1)
    )
    if prev is None:
        raise BizException(R.PROJECT_WBS_FLOW_INVALID, "已是首道工序，无法回退")

    svc.record_progress(db, row, progress=0, note=f"回退：{text}", user=user)
    svc.record_progress(db, prev, progress=0, note=f"下游 {row.wbs_code} 回退，前置需重新确认：{text}", user=user)
    # `record_progress` 按进度推状态（0 → pending），这里按回退口径覆盖
    row.status = "pending"
    prev.status = "doing"
    db.flush()
    task_change_log.write_change(
        db,
        row,
        "rollback",
        user,
        summary=f"回退工序：{text}",
        field_name="status",
        old_value="done",
        new_value="pending",
    )
    task_change_log.write_change(
        db,
        prev,
        "rollback_prev",
        user,
        summary=f"下游 {row.wbs_code or ''} 回退，前置恢复进行中",
        field_name="status",
        old_value=prev.status or "",
        new_value="doing",
    )
    if project is not None:
        _notify(
            db,
            [row.owner_id or 0, prev.owner_id or 0],
            f"工序回退：{row.wbs_code or ''} {row.task_name}",
            f"项目 {project.project_no}：{text}",
            project,
            row,
            user,
        )
    return {
        "id": row.id,
        "status": row.status,
        "prev": {"id": prev.id, "wbsCode": prev.wbs_code, "name": prev.task_name, "status": prev.status},
    }
