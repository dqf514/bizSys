"""WBS 套用模板 / 进度日志 / 自动单据路由（模型中心 0.35.0，prefix `/project`）。

与 `project/router.py`、`project/quote_router.py` **同前缀分文件**（沿用 asset 域三 router 的
既有惯例）：本文件只放模型中心新增的 WBS 动作端点。

端点：

- `POST /project/projects/{pid}/apply-template` —— 把工艺模板排进项目窗口，生成 / 重排 WBS 行；
- `POST /project/projects/{pid}/autodocs` —— 触发 WBS 行声明的自动单据（幂等）；
- `POST /project/project-tasks/{tid}/progress` —— 录一次 WBS 进度（写日志 + 回算项目进度）；
- `GET  /project/project-tasks/{tid}/progress-logs` —— 该行的进度轨迹。

进度口径：甘特行的 `progress` 是唯一真相，本文件的日志表只是轨迹；项目整体进度仍走
`project/service.py::recompute_progress`（加权），**不在这里另算一套**。
"""

from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.project import autodocs, wbs_flow
from app.modules.project import change_log as task_change_log
from app.modules.project import schemas as S
from app.modules.project import service as svc
from app.modules.project.models import (
    ProcessTemplate,
    Project,
    ProjectTask,
    ProjectTaskChangeLog,
    ProjectTaskProgressLog,
)

router = APIRouter(prefix="/project", tags=["project"], route_class=EnvelopeRoute)


def _d(v) -> str:
    return v.strftime("%Y-%m-%d") if isinstance(v, date) else (v or "")


def _t(v) -> str:
    return v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else (v or "")


def _load_project(db: Session, pid: int) -> Project:
    project = db.get(Project, pid)
    if not project or project.deleted:
        raise BizException(R.PROJECT_NOT_FOUND)
    return project


def _load_project_task(db: Session, tid: int) -> ProjectTask:
    row = db.get(ProjectTask, tid)
    if not row or row.deleted:
        raise BizException(R.PROJECT_TASK_NOT_FOUND)
    return row


def _log_out(row: ProjectTaskProgressLog) -> dict:
    return {
        "id": row.id,
        "projectTaskId": row.project_task_id,
        "projectId": row.project_id,
        "wbsCode": row.wbs_code or "",
        "progressBefore": row.progress_before,
        "progressAfter": row.progress_after,
        "actualDate": _d(row.actual_date),
        "note": row.note or "",
        "operatorId": row.operator_id,
        "operatorName": row.operator_name or "",
        "createTime": _t(row.create_time),
    }


@router.post("/projects/{pid}/apply-template")
def apply_template(
    pid: int,
    body: S.ApplyTemplateIn,
    request: Request,
    current: User = Depends(require_perm("project:template:apply")),
    db: Session = Depends(get_db),
):
    """套用工艺模板：按 `project/gantt.py` 排期 → 生成 / 重排 WBS 行（甘特行）。

    排期窗口取项目的计划开始 / 计划完成日期；窗口不合法或已套用过且未传 `replace` 时报 99121。
    """
    project = _load_project(db, pid)
    svc.assert_project_writable(project, "套用工艺模板修改 WBS")
    template = db.scalar(
        select(ProcessTemplate).where(ProcessTemplate.code == body.template_code, ProcessTemplate.deleted == 0)
    )
    if not template:
        raise BizException(R.PROJECT_TEMPLATE_NOT_FOUND, f"工艺模板 {body.template_code} 不存在")
    owner_id, owner_name = svc.resolve_task_owner(db, body.owner_id, body.owner_name)
    stats = svc.apply_template(
        db,
        project,
        template,
        current,
        replace=body.replace,
        create_tasks=body.create_tasks,
        owner_id=owner_id,
        owner_name=owner_name,
    )
    audit(
        db, user_id=current.id, module="project", action="project_apply_template",
        biz_type="prj_project", biz_id=project.id,
        detail={"projectNo": project.project_no, "templateCode": template.code, **stats},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    data = svc.gantt_data(db, project)
    data["applied"] = stats
    return data


@router.post("/projects/{pid}/autodocs")
def build_autodocs(
    pid: int,
    body: S.AutoDocsIn,
    request: Request,
    current: User = Depends(require_perm("project:template:autodoc")),
    db: Session = Depends(get_db),
):
    """触发 WBS 行声明的自动单据（工单 / 检验 / 发运）。

    **幂等**：构造器自带 `exists(db, project, task)` 判定，重复触发不会重复建单；
    构造器由单据所属域登记（工单在 MES、检验在质量、发运在项目），未登记的类型返回 `pending`
    而**不报错** —— 批次落地顺序不该让本端点 500。
    """
    project = _load_project(db, pid)
    svc.assert_project_writable(project, "生成自动单据")
    stmt = select(ProjectTask).where(ProjectTask.project_id == project.id, ProjectTask.deleted == 0)
    if body.wbs_codes:
        stmt = stmt.where(ProjectTask.wbs_code.in_(body.wbs_codes))
    rows = list(db.scalars(stmt.order_by(ProjectTask.seq, ProjectTask.id)).all())
    doc_types = tuple(body.doc_types) if body.doc_types else None
    results = []
    for row in rows:
        for res in autodocs.build_for(db, project, row, current, doc_types):
            results.append(
                {
                    "docType": res.doc_type,
                    "wbsCode": res.wbs_code,
                    "status": res.status,
                    "docNo": res.doc_no,
                }
            )
    audit(
        db, user_id=current.id, module="project", action="project_autodocs",
        biz_type="prj_project", biz_id=project.id,
        detail={
            "projectNo": project.project_no,
            "rows": len(rows),
            "created": sum(1 for r in results if r["status"] == autodocs.STATUS_CREATED),
            "pending": sum(1 for r in results if r["status"] == autodocs.STATUS_PENDING),
        },
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"items": results, "total": len(results)}


@router.post("/project-tasks/{tid}/progress")
def record_progress(
    tid: int,
    body: S.ProgressIn,
    request: Request,
    current: User = Depends(require_perm("project:progress:edit")),
    db: Session = Depends(get_db),
):
    """录一次 WBS 进度：写进度日志 + 更新甘特行 + 回算项目整体进度。"""
    row = _load_project_task(db, tid)
    project = _load_project(db, row.project_id)
    svc.assert_project_writable(project, "录入 WBS 进度")
    log = svc.record_progress(
        db,
        row,
        progress=body.progress,
        note=body.note,
        actual_date=body.actual_date,
        user=current,
    )
    # WBS 进度同样驱动项目生命周期（planning → executing → accepting）
    wbs_flow.sync_project_status(db, project, current)
    audit(
        db, user_id=current.id, module="project", action="project_task_progress",
        biz_type="prj_project_task", biz_id=row.id,
        detail={
            "projectNo": project.project_no,
            "wbsCode": row.wbs_code,
            "before": log.progress_before,
            "after": log.progress_after,
        },
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {
        "log": _log_out(log),
        "task": {
            "id": row.id,
            "progress": row.progress,
            "status": row.status,
            "actualDate": _d(row.actual_date),
        },
        "projectProgress": project.progress,
    }


@router.post("/project-tasks/{tid}/accept")
def accept_task(
    tid: int,
    request: Request,
    current: User = Depends(require_perm("project:progress:edit")),
    db: Session = Depends(get_db),
):
    """接收 / 开工：未开始或待接收 → 进行中（仅负责人 / 项目经理 / 超管）。"""
    row = _load_project_task(db, tid)
    result = wbs_flow.accept(db, row, current)
    audit(
        db, user_id=current.id, module="project", action="project_task_accept",
        biz_type="prj_project_task", biz_id=row.id, detail={"wbsCode": row.wbs_code},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return result


@router.post("/project-tasks/{tid}/submit")
def submit_task(
    tid: int,
    body: S.WbsSubmitIn,
    request: Request,
    current: User = Depends(require_perm("project:progress:edit")),
    db: Session = Depends(get_db),
):
    """提交完工：进行中 → 完成（前置工序必须全部完成，且必须填报工时）。"""
    row = _load_project_task(db, tid)
    project = _load_project(db, row.project_id)
    result = wbs_flow.submit(
        db,
        row,
        current,
        man_hours=body.man_hours,
        cnc_hours=body.cnc_hours,
        note=body.note,
        work_date=body.work_date,
    )
    svc.recompute_progress(db, project)
    audit(
        db, user_id=current.id, module="project", action="project_task_submit",
        biz_type="prj_project_task", biz_id=row.id,
        detail={"wbsCode": row.wbs_code, "manHours": body.man_hours, "cncHours": body.cnc_hours},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return result


@router.post("/project-tasks/{tid}/rollback")
def rollback_task(
    tid: int,
    body: S.WbsRollbackIn,
    request: Request,
    current: User = Depends(require_perm("project:progress:edit")),
    db: Session = Depends(get_db),
):
    """回退：本行回未开始、上一道工序回进行中（两边进度归零，必须填原因）。"""
    row = _load_project_task(db, tid)
    project = _load_project(db, row.project_id)
    result = wbs_flow.rollback(db, row, current, reason=body.reason)
    svc.recompute_progress(db, project)
    audit(
        db, user_id=current.id, module="project", action="project_task_rollback",
        biz_type="prj_project_task", biz_id=row.id,
        detail={"wbsCode": row.wbs_code, "reason": body.reason},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return result


@router.get("/project-tasks/{tid}/progress-logs")
def list_progress_logs(
    tid: int,
    current: User = Depends(require_perm("project:list")),
    db: Session = Depends(get_db),
):
    """该甘特行的进度轨迹（倒序）。"""
    row = _load_project_task(db, tid)
    rows = list(
        db.scalars(
            select(ProjectTaskProgressLog)
            .where(ProjectTaskProgressLog.project_task_id == row.id, ProjectTaskProgressLog.deleted == 0)
            .order_by(ProjectTaskProgressLog.id.desc())
        ).all()
    )
    return {"items": [_log_out(x) for x in rows], "total": len(rows)}


@router.put("/project-tasks/{tid}/suggested-hours")
def set_suggested_hours(
    tid: int,
    body: S.SuggestedHoursIn,
    request: Request,
    current: User = Depends(require_perm("project:edit")),
    db: Session = Depends(get_db),
):
    """更新工序建议工时（工时日报展示用；管理员 / 模型中心主任 / 项目经理可改）。"""
    row = _load_project_task(db, tid)
    project = _load_project(db, row.project_id)
    svc.assert_project_writable(project, "修改建议工时")
    old_man = float(row.suggested_man_hours or 0)
    old_cnc = float(row.suggested_cnc_hours or 0)
    row.suggested_man_hours = round(float(body.suggested_man_hours or 0), 2)
    row.suggested_cnc_hours = round(float(body.suggested_cnc_hours or 0), 2)
    row.update_by = current.id
    db.flush()
    old_text = f"{old_man:g}/{old_cnc:g}"
    new_text = f"{float(row.suggested_man_hours or 0):g}/{float(row.suggested_cnc_hours or 0):g}"
    if old_text != new_text:
        task_change_log.write_change(
            db,
            row,
            "suggested_hours",
            current,
            summary=f"建议工时：{old_text} → {new_text}",
            field_name="suggested_hours",
            old_value=old_text,
            new_value=new_text,
        )
    audit(
        db,
        user_id=current.id,
        module="project",
        action="project_task_suggested_hours",
        biz_type="prj_project_task",
        biz_id=row.id,
        detail={
            "projectNo": project.project_no,
            "wbsCode": row.wbs_code,
            "manHours": row.suggested_man_hours,
            "cncHours": row.suggested_cnc_hours,
        },
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {
        "id": row.id,
        "suggestedManHours": float(row.suggested_man_hours or 0),
        "suggestedCncHours": float(row.suggested_cnc_hours or 0),
    }


@router.get("/project-tasks/{tid}/change-logs")
def list_change_logs(
    tid: int,
    current: User = Depends(require_perm("project:list")),
    db: Session = Depends(get_db),
):
    """工序更新履历（倒序）：新增 / 字段变更 / 接收 / 进度 / 提交 / 回退 / 建议工时修改。"""
    row = _load_project_task(db, tid)
    rows = list(
        db.scalars(
            select(ProjectTaskChangeLog)
            .where(ProjectTaskChangeLog.project_task_id == row.id, ProjectTaskChangeLog.deleted == 0)
            .order_by(ProjectTaskChangeLog.id.desc())
            .limit(200)
        ).all()
    )
    return {"items": [task_change_log.change_out(x) for x in rows], "total": len(rows)}
