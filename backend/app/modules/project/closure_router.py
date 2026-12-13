"""项目结项路由（模型中心 0.35.0，prefix `/project`）。

与 `project/router.py`、`project/quote_router.py` **同前缀分文件**。

端点：

- `GET /project/closures` · `GET /project/closures/counts` · `GET /project/closures/gates?projectId=` ·
  `GET /project/closures/{cid}` · `POST /project/closures` · `PUT /project/closures/{cid}` ·
  `DELETE /project/closures/{cid}` · `POST /project/closures/{cid}/submit` ·
  `GET /project/closures/{cid}/transitions` · `POST /project/closures/{cid}/transition`

**`/closures/counts` 与 `/closures/gates` 必须声明在 `/closures/{cid}` 之前**（FastAPI 按声明顺序匹配）。

口径：

- 一个项目同一时刻**只有一张生效的结项单**（唯一键 `(project_id, deleted)`，软删后可重建）。
- 结项**不允许人工直通**：`POST …/submit` 先过门禁（`project/gates.py`，未通过报 99119），
  再走 `registry.submit_flow("mc_project_closure")`（未配置启用的流程定义直接报错）。
- 提交 / 批准 / 驳回三条边是 **engine-bound**，人工流转端点一律报 67007。
"""

from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.common.transitions import apply_transition, flow_states, transitions_out
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_any_perm, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.approval import registry
from app.modules.auth.models import User
from app.modules.modelcenter.schemas import TransitionIn
from app.modules.modelcenter.status_canon import label_of
from app.modules.project import gates as closure_gates
from app.modules.project import schemas as S
from app.modules.project import service as svc
from app.modules.project.flows import CLOSURE_FLOW
from app.modules.project.models import Project, ProjectClosure

router = APIRouter(prefix="/project", tags=["project"], route_class=EnvelopeRoute)

#: 流转端点的入口权限（结项的三条边都是 engine-bound，入口权限只为让 `GET …/transitions`
#: 能返回「当前无可走的边」而不是 403；真正的边权限仍由 `apply_transition` 校验）。
CLOSURE_TRANSITION_PERMS: tuple[str, ...] = tuple(
    sorted({e.perm for e in CLOSURE_FLOW.edges if e.perm} | {"project:closure:transition"})
)
require_closure_transition = require_any_perm(*CLOSURE_TRANSITION_PERMS)


def _d(v) -> str:
    return v.strftime("%Y-%m-%d") if isinstance(v, date) else (v or "")


def _t(v) -> str:
    return v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else (v or "")


def _load_closure(db: Session, cid: int) -> ProjectClosure:
    row = db.get(ProjectClosure, cid)
    if not row or row.deleted:
        raise BizException(R.PROJECT_CLOSURE_NOT_FOUND)
    return row


def _load_project(db: Session, pid: int) -> Project:
    project = db.get(Project, pid)
    if not project or project.deleted:
        raise BizException(R.PROJECT_NOT_FOUND)
    return project


def _closure_out(row: ProjectClosure) -> dict:
    return {
        "id": row.id,
        "projectId": row.project_id,
        "projectNo": row.project_no or "",
        "closeDate": _d(row.close_date),
        "archiveList": row.archive_list or "",
        "costSummary": row.cost_summary or "",
        "finalRevision": row.final_revision or "",
        "status": row.status,
        "statusText": label_of(CLOSURE_FLOW.code, row.status),
        "flowInstanceId": row.flow_instance_id,
        "rejectReason": row.reject_reason or "",
        "remark": row.remark or "",
        "archivedAt": _t(row.archived_at),
        "archivedBy": row.archived_by,
        "archivedByName": row.archived_by_name or "",
        "version": row.version,
        "createTime": _t(row.create_time),
        "updateTime": _t(row.update_time),
    }


@router.get("/closures")
def list_closures(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("project:closure:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(ProjectClosure),
        ProjectClosure,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["project_no", "final_revision", "remark"],
        filter_cols={"status", "project_id"},
        range_cols={"close_date", "create_time", "archived_at"},
        sort_cols={"id", "status", "close_date", "create_time", "update_time"},
    )
    rows = list(db.scalars(stmt).all())
    return {"items": [_closure_out(r) for r in rows], "total": total, "page": page, "size": size}


@router.get("/closures/counts")
def closure_counts(
    user: User = Depends(require_perm("project:closure:list")),
    db: Session = Depends(get_db),
):
    """状态页签计数（`all` 永远在最左，其余按状态机顺序）。"""
    rows = db.execute(
        select(ProjectClosure.status, func.count()).where(ProjectClosure.deleted == 0).group_by(ProjectClosure.status)
    ).all()
    counts = {status: cnt for status, cnt in rows}
    out = {"all": sum(counts.values())}
    for state in flow_states(CLOSURE_FLOW):
        out[state] = counts.get(state, 0)
    return out


@router.get("/closures/gates")
def closure_gate_status(
    projectId: int = Query(..., description="项目 id"),
    user: User = Depends(require_perm("project:closure:list")),
    db: Session = Depends(get_db),
):
    """结项门禁现状（**只读**；哪一道卡住、卡在哪）。

    门禁由数据所属批次注册（`project/gates.py`）：未注册的门禁不出现在出参里。
    """
    project = _load_project(db, projectId)
    items = closure_gates.evaluate_gates(db, project)
    return {
        "projectId": project.id,
        "projectNo": project.project_no or "",
        "items": items,
        "passed": all(g["passed"] for g in items),
        "blocked": [g["code"] for g in items if not g["passed"]],
    }


@router.get("/closures/{cid}")
def get_closure(
    cid: int,
    user: User = Depends(require_perm("project:closure:list")),
    db: Session = Depends(get_db),
):
    row = _load_closure(db, cid)
    data = _closure_out(row)
    project = _load_project(db, row.project_id)
    data["gates"] = closure_gates.evaluate_gates(db, project)
    return data


@router.post("/closures", status_code=201)
def create_closure(
    body: S.ClosureIn,
    request: Request,
    current: User = Depends(require_perm("project:closure:create")),
    db: Session = Depends(get_db),
):
    """新建结项单（`status` 固定 `docs_ready`；一个项目同时只有一张生效单）。"""
    project = _load_project(db, body.project_id)
    exists = db.scalar(
        select(ProjectClosure.id).where(ProjectClosure.project_id == project.id, ProjectClosure.deleted == 0)
    )
    if exists:
        raise BizException(R.PROJECT_CLOSURE_INVALID_STATE, "该项目已存在结项单")
    row = ProjectClosure(
        project_id=project.id,
        project_no=project.project_no or "",
        close_date=body.close_date,
        archive_list=body.archive_list,
        final_revision=body.final_revision,
        status="docs_ready",
        remark=body.remark,
        create_by=current.id,
    )
    db.add(row)
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_closure_create",
        biz_type="prj_closure", biz_id=row.id,
        detail={"projectNo": row.project_no, "finalRevision": row.final_revision},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _closure_out(row)


@router.put("/closures/{cid}")
def update_closure(
    cid: int,
    body: S.ClosureIn,
    request: Request,
    current: User = Depends(require_perm("project:closure:edit")),
    db: Session = Depends(get_db),
):
    """改结项单（**只有 `docs_ready` 可改**；审批中 / 已归档是证据）。"""
    row = _load_closure(db, cid)
    if row.status != "docs_ready":
        raise BizException(R.PROJECT_CLOSURE_INVALID_STATE, "只有资料齐套状态的结项单可以修改")
    if body.version is not None and body.version != row.version:
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK)
    if body.project_id != row.project_id:
        project = _load_project(db, body.project_id)
        dup = db.scalar(
            select(ProjectClosure.id).where(
                ProjectClosure.project_id == project.id,
                ProjectClosure.deleted == 0,
                ProjectClosure.id != row.id,
            )
        )
        if dup:
            raise BizException(R.PROJECT_CLOSURE_INVALID_STATE, "该项目已存在结项单")
        row.project_id = project.id
        row.project_no = project.project_no or ""
    row.close_date = body.close_date
    row.archive_list = body.archive_list
    row.final_revision = body.final_revision
    row.remark = body.remark
    row.update_by = current.id
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_closure_update",
        biz_type="prj_closure", biz_id=row.id, detail={"projectNo": row.project_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _closure_out(row)


@router.delete("/closures/{cid}")
def delete_closure(
    cid: int,
    request: Request,
    current: User = Depends(require_perm("project:closure:delete")),
    db: Session = Depends(get_db),
):
    """删结项单（**只有 `docs_ready` 可删**；进回收站，`deleted` 写自身 id 以让位唯一键）。"""
    row = _load_closure(db, cid)
    if row.status != "docs_ready":
        raise BizException(R.PROJECT_CLOSURE_INVALID_STATE, "只有资料齐套状态的结项单可以删除")
    recycle.soft_delete(db, ProjectClosure, row, user=current, module="project", resource="ProjectClosure")
    audit(
        db, user_id=current.id, module="project", action="project_closure_delete",
        biz_type="prj_closure", biz_id=row.id, detail={"projectNo": row.project_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": cid, "deleted": True}


@router.post("/closures/{cid}/submit")
def submit_closure(
    cid: int,
    request: Request,
    current: User = Depends(require_perm("project:closure:submit")),
    db: Session = Depends(get_db),
):
    """提交结项审批：**先过门禁，再发起流程**（不允许人工直通）。

    门禁未通过报 99119（消息里列出卡在哪一道）；未配置启用的流程定义直接报错（`pass_through=False`）。
    """
    row = _load_closure(db, cid)
    project = _load_project(db, row.project_id)
    gate_results = svc.assert_closure_gates(db, project)
    instance, _row = registry.submit_flow(
        db,
        "mc_project_closure",
        row.id,
        title=f"{row.project_no} 项目结项",
        initiator=current,
        variables={"project_no": row.project_no, "final_revision": row.final_revision},
        form_snapshot={
            "projectNo": row.project_no,
            "closeDate": _d(row.close_date),
            "finalRevision": row.final_revision,
            "archiveList": row.archive_list,
        },
    )
    audit(
        db, user_id=current.id, module="project", action="project_closure_submit",
        biz_type="prj_closure", biz_id=row.id,
        detail={
            "projectNo": row.project_no,
            "instanceId": instance.id if instance else 0,
            "gates": [g["code"] for g in gate_results],
        },
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    data = _closure_out(row)
    data["gates"] = gate_results
    return data


@router.get("/closures/{cid}/transitions")
def closure_transitions(
    cid: int,
    current: User = Depends(require_closure_transition),
    db: Session = Depends(get_db),
):
    """当前可走的边（结项三条边全部 engine-bound，这里恒为空列表 —— 保留端点只为口径一致）。"""
    row = _load_closure(db, cid)
    return {
        "id": row.id,
        "status": row.status,
        "statusText": label_of(CLOSURE_FLOW.code, row.status),
        "items": transitions_out(db, row, current, CLOSURE_FLOW),
    }


@router.post("/closures/{cid}/transition")
def closure_transition(
    cid: int,
    body: TransitionIn,
    request: Request,
    current: User = Depends(require_closure_transition),
    db: Session = Depends(get_db),
):
    """人工流转入口 —— 结项的三条边都由审批引擎驱动，调用必然报 67007。

    保留它是为了让「绕过审批」这件事**有明确的报错**，而不是找不到端点。
    """
    row = _load_closure(db, cid)
    edge = apply_transition(db, row, body.action, current, body.values, flow=CLOSURE_FLOW)
    audit(
        db, user_id=current.id, module="project", action=f"project_closure_{edge.action}",
        biz_type="prj_closure", biz_id=row.id,
        detail={"projectNo": row.project_no, "from": edge.src, "to": edge.dst},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _closure_out(row)
