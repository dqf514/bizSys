"""项目管理路由 /api/v1/project（B5 CSV 31）。

项目全生命周期 + 项目任务（甘特行）+ 从任务/排期自动生成甘特。
"""

from datetime import date, datetime
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.data_scope import scope_extra_where
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.admin.models import Dept
from app.modules.approval import registry
from app.modules.auth.models import User
from app.modules.contract.models import Contract
from app.modules.crm.models import Customer
from app.modules.project import change_log as task_change_log
from app.modules.project import schemas as S
from app.modules.project import service as svc
from app.modules.project.flows import PROJECT_STATUS_LABELS, TASK_STATUS_LABELS
from app.modules.project.models import Project, ProjectCostLedger, ProjectTask
from app.modules.task.models import Task
from app.services.excel import export_xlsx_styled, now_filename
from app.services.numbering import next_no

router = APIRouter(prefix="/project", tags=["project"], route_class=EnvelopeRoute)

STATUS_CN = PROJECT_STATUS_LABELS

# 立项阶段（由审批流程驱动，不允许手工改状态）
FLOW_STATUSES = {"draft", "approving", "rejected"}
# 策划之后的项目生命周期状态（可手工推进）
LIFECYCLE_STATUSES = {"planning", "executing", "accepting", "closed", "cancelled"}

TASK_STATUS_CN = TASK_STATUS_LABELS

EXPORT_COLS = [
    {"key": "projectNo", "label": "项目编号", "width": 18},
    {"key": "name", "label": "项目名称", "width": 32},
    {"key": "customerName", "label": "客户名称", "width": 22},
    {"key": "contractNo", "label": "关联合同", "width": 18},
    {"key": "managerName", "label": "项目经理", "width": 12},
    {"key": "startDate", "label": "计划开始", "width": 12},
    {"key": "endDate", "label": "计划完成", "width": 12},
    {"key": "progress", "label": "进度", "width": 8},
    {"key": "taskCount", "label": "任务数", "width": 8},
    {"key": "statusText", "label": "状态", "width": 10},
    {"key": "createTime", "label": "创建时间", "width": 19},
]


def _t(v) -> str:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return v or ""


def _d(v) -> str:
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    return v or ""


def _text(mapping: dict[str, str], value: str | None) -> str:
    key = value or ""
    return mapping.get(key, key)


def _derive_project_refs(
    db: Session,
    *,
    customer_id: int | None,
    customer_name: str,
    contract_id: int | None,
    contract_no: str,
    manager_id: int | None,
    manager_name: str,
    dept_id: int | None,
    dept_name: str,
) -> dict:
    """项目派生列一致性（H3）：ID 存在时名称一律由主数据派生，不接受客户端伪造名称。"""
    out = {
        "customer_id": customer_id,
        "customer_name": (customer_name or "").strip()[:128],
        "contract_id": contract_id,
        "contract_no": (contract_no or "").strip()[:32],
        "manager_id": manager_id,
        "manager_name": (manager_name or "").strip()[:64],
        "dept_id": dept_id,
        "dept_name": (dept_name or "").strip()[:64],
    }
    if contract_id is not None:
        contract = db.get(Contract, int(contract_id))
        if not contract or contract.deleted:
            raise BizException(R.CONTRACT_INVALID_STATE, "合同不存在")
        out["contract_no"] = contract.contract_no or ""
        if customer_id is None and contract.customer_id:
            customer_id = int(contract.customer_id)
            out["customer_id"] = customer_id
    if customer_id is not None:
        customer = db.get(Customer, int(customer_id))
        if not customer or customer.deleted:
            raise BizException(R.GENERIC_NOT_FOUND, "客户不存在")
        out["customer_id"] = int(customer.id)
        out["customer_name"] = (customer.name or "")[:128]
    if manager_id is not None:
        manager = db.get(User, int(manager_id))
        if not manager or manager.deleted:
            raise BizException(R.GENERIC_NOT_FOUND, "项目经理不存在")
        out["manager_id"] = int(manager.id)
        out["manager_name"] = (manager.name or manager.username or "")[:64]
    if dept_id is not None:
        dept = db.get(Dept, int(dept_id))
        if not dept or dept.deleted:
            raise BizException(R.GENERIC_NOT_FOUND, "部门不存在")
        out["dept_id"] = int(dept.id)
        out["dept_name"] = (dept.name or "")[:64]
    return out


def _assert_project_refs_selected(
    body: S.ProjectIn,
    *,
    existing_manager_id: int | None = None,
    existing_dept_id: int | None = None,
) -> None:
    """项目**经理 / 部门必须从主数据选择**（0.61.0 第 3 组）：只传名称文本（无 ID）拒绝。

    同 WBS 负责人（99126）原则：名称由 ID 派生，杜绝手打随意名。
    - 更新时项目已有 ID（body 未传）→ 派生优先，不拒；
    - 从合同立项时 `contract.handler_id` 兜底经理，视为「已有 ID」；
    - 客户 / 合同号不在本组范围（合同号可能引用历史外部合同）。
    """
    if body.manager_id is None and existing_manager_id is None and (body.manager_name or "").strip():
        raise BizException(R.GENERIC_PARAM, "项目经理必须从系统账号选择，不接受手填姓名")
    if body.dept_id is None and existing_dept_id is None and (body.dept_name or "").strip():
        raise BizException(R.GENERIC_PARAM, "项目所属部门必须从部门主数据选择，不接受手填名称")


def _task_field_text(value) -> str:
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d") if isinstance(value, date) else value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, bool):
        return "是" if value else "否"
    if value is None:
        return ""
    return str(value)


def _load(db: Session, pid: int) -> Project:
    p = db.get(Project, pid)
    if not p or p.deleted:
        raise BizException(R.PROJECT_NOT_FOUND)
    return p


def _load_task(db: Session, tid: int) -> ProjectTask:
    row = db.get(ProjectTask, tid)
    if not row or row.deleted:
        raise BizException(R.PROJECT_TASK_NOT_FOUND)
    return row


def _actual_amounts(db: Session, project_ids: list[int]) -> dict[int, float]:
    """各项目**实际发生成本**（`source_type != 'quote'` 的合计）。

    与 `project/service.py::cost_summary` 同一口径 —— 项目表上的 `actual_amount` 列不维护，
    出参一律现算（P1-5：旧实现恒为 0，与成本报表对不上）。
    """
    if not project_ids:
        return {}
    rows = db.execute(
        select(ProjectCostLedger.project_id, func.coalesce(func.sum(ProjectCostLedger.amount), 0))
        .where(
            ProjectCostLedger.project_id.in_(project_ids),
            ProjectCostLedger.deleted == 0,
            ProjectCostLedger.source_type != "quote",
        )
        .group_by(ProjectCostLedger.project_id)
    ).all()
    return {int(pid): float(value or 0) for pid, value in rows}


def _out(p: Project, task_count: int = 0, actual: float | None = None) -> dict:
    return {
        "id": p.id,
        "projectNo": p.project_no,
        "name": p.name,
        "customerId": p.customer_id,
        "customerName": p.customer_name,
        "contractId": p.contract_id,
        "contractNo": p.contract_no,
        "managerId": p.manager_id,
        "managerName": p.manager_name,
        "deptId": p.dept_id,
        "deptName": p.dept_name,
        "startDate": _d(p.start_date),
        "endDate": _d(p.end_date),
        "status": p.status,
        "statusText": _text(STATUS_CN, p.status),
        "flowInstanceId": p.flow_instance_id,
        "progress": p.progress,
        "budgetAmount": float(p.budget_amount or 0),
        "actualAmount": float(p.actual_amount or 0) if actual is None else round(float(actual), 2),
        "description": p.description or "",
        "remark": p.remark or "",
        "taskCount": task_count,
        # —— 模型中心扩列（0.34.0 建表，0.51.0 起在出参里下发）：项目台账 / 工作台要用
        # 类型 / 密级 / 当前版本 / 人工与 CNC 工时预算。合同金额与日期**刻意不在这里**
        # （由 ctr_contract 派生，见 project/center_service.py::_contract）。
        "secrecyLevel": p.secrecy_level or "",
        "projectType": p.project_type or "",
        "budgetManHour": float(p.budget_man_hour or 0),
        "budgetCncHour": float(p.budget_cnc_hour or 0),
        "currentRevision": p.current_revision or "",
        "version": p.version,
        "createTime": _t(p.create_time),
        "updateTime": _t(p.update_time),
    }


# ---------------- 项目 ----------------


@router.get("/projects")
def list_projects(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("project:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(Project),
        Project,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["project_no", "name", "customer_name", "contract_no", "manager_name"],
        filter_cols={"status", "customer_id", "contract_id", "manager_id", "dept_id"},
        range_cols={"start_date", "end_date", "create_time"},
        sort_cols={"id", "project_no", "name", "start_date", "end_date", "progress", "status", "create_time"},
    )
    rows = list(db.scalars(stmt).all())
    counts = _task_counts(db, [p.id for p in rows])
    actuals = _actual_amounts(db, [p.id for p in rows])
    return {
        "items": [_out(p, counts.get(p.id, 0), actuals.get(p.id, 0.0)) for p in rows],
        "total": total,
        "page": page,
        "size": size,
    }


def _task_counts(db: Session, project_ids: list[int]) -> dict[int, int]:
    if not project_ids:
        return {}
    rows = db.execute(
        select(ProjectTask.project_id, func.count())
        .where(ProjectTask.project_id.in_(project_ids), ProjectTask.deleted == 0)
        .group_by(ProjectTask.project_id)
    ).all()
    return dict(rows)


@router.get("/projects/counts")
def project_counts(
    user: User = Depends(require_perm("project:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(Project.status, func.count())
        .where(Project.deleted == 0, *scope_extra_where(Project, db))
        .group_by(Project.status)
    ).all()
    counts = {status: cnt for status, cnt in rows}
    return {
        "all": sum(counts.values()),
        "draft": counts.get("draft", 0),
        "approving": counts.get("approving", 0),
        "planning": counts.get("planning", 0),
        "executing": counts.get("executing", 0),
        "accepting": counts.get("accepting", 0),
        "closed": counts.get("closed", 0),
        "cancelled": counts.get("cancelled", 0),
        "rejected": counts.get("rejected", 0),
    }


@router.get("/projects/{pid}")
def get_project(
    pid: int,
    user: User = Depends(require_perm("project:list")),
    db: Session = Depends(get_db),
):
    p = _load(db, pid)
    data = _out(p, _task_counts(db, [pid]).get(pid, 0), _actual_amounts(db, [pid]).get(pid, 0.0))
    data["gantt"] = svc.gantt_data(db, p)
    return data


@router.post("/projects", status_code=201)
def create_project(
    body: S.ProjectIn,
    request: Request,
    current: User = Depends(require_perm("project:create")),
    db: Session = Depends(get_db),
):
    _assert_project_refs_selected(body)
    refs = _derive_project_refs(
        db,
        customer_id=body.customer_id,
        customer_name=body.customer_name,
        contract_id=body.contract_id,
        contract_no=body.contract_no,
        manager_id=body.manager_id,
        manager_name=body.manager_name,
        dept_id=body.dept_id,
        dept_name=body.dept_name,
    )
    project = Project(
        project_no=next_no(db, "project"),
        name=body.name,
        customer_id=refs["customer_id"],
        customer_name=refs["customer_name"],
        contract_id=refs["contract_id"],
        contract_no=refs["contract_no"],
        manager_id=refs["manager_id"],
        manager_name=refs["manager_name"],
        dept_id=refs["dept_id"],
        dept_name=refs["dept_name"],
        start_date=body.start_date,
        end_date=body.end_date,
        status=body.status or "draft",
        budget_amount=body.budget_amount,
        description=body.description,
        remark=body.remark,
    )
    db.add(project)
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_create",
        biz_type="prj_project", biz_id=project.id, detail={"projectNo": project.project_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _out(project)


@router.post("/projects/from-contract", status_code=201)
def create_from_contract(
    body: S.ProjectIn,
    request: Request,
    current: User = Depends(require_perm("project:create")),
    db: Session = Depends(get_db),
):
    """基于合同立项（CSV 18：基于合同拆分任务）。合同信息覆盖入参。"""
    if not body.contract_id:
        raise BizException(R.GENERIC_PARAM, "必须指定合同")
    contract = db.get(Contract, body.contract_id)
    if not contract or contract.deleted:
        raise BizException(R.CONTRACT_INVALID_STATE, "合同不存在")
    if contract.status != "approved":
        raise BizException(R.CONTRACT_INVALID_STATE, "合同未审批通过，不能立项")
    mgr_id = body.manager_id or contract.handler_id
    # 合同经办人兜底经理 —— 视为「已有 ID」，经理名称文本不拒；部门仍须选择
    _assert_project_refs_selected(body, existing_manager_id=contract.handler_id)
    refs = _derive_project_refs(
        db,
        customer_id=contract.customer_id,
        customer_name=contract.customer_name,
        contract_id=contract.id,
        contract_no=contract.contract_no or "",
        manager_id=mgr_id,
        manager_name="" if mgr_id else (body.manager_name or contract.handler_name),
        dept_id=body.dept_id,
        dept_name=body.dept_name,
    )
    project = Project(
        project_no=next_no(db, "project"),
        name=body.name or contract.name,
        customer_id=refs["customer_id"],
        customer_name=refs["customer_name"],
        contract_id=refs["contract_id"],
        contract_no=refs["contract_no"],
        manager_id=refs["manager_id"],
        manager_name=refs["manager_name"],
        dept_id=refs["dept_id"],
        dept_name=refs["dept_name"],
        start_date=body.start_date,
        end_date=body.end_date,
        status="draft",
        budget_amount=body.budget_amount or contract.amount,
        description=body.description,
        remark=body.remark,
    )
    db.add(project)
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_from_contract",
        biz_type="prj_project", biz_id=project.id,
        detail={"projectNo": project.project_no, "contractNo": contract.contract_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _out(project)


@router.post("/projects/{pid}/submit")
def submit_project(
    pid: int,
    request: Request,
    current: User = Depends(require_perm("project:submit")),
    db: Session = Depends(get_db),
):
    """提交立项审批（F5：流程驱动）。

    立项不再是"录完就生效"：必须经审批通过才进入策划阶段，才可参与智能排程。
    未配置立项流程定义时直通进入策划（与任务/结算单同口径）。
    """
    p = _load(db, pid)
    instance, _row = registry.submit_flow(
        db,
        "project",
        pid,
        title=f"{p.project_no} {p.name}",
        initiator=current,
        variables={
            "customer_name": p.customer_name,
            "budget_amount": float(p.budget_amount or 0),
            "manager_name": p.manager_name,
        },
        form_snapshot={
            "projectNo": p.project_no,
            "name": p.name,
            "customerName": p.customer_name,
            "contractNo": p.contract_no,
            "managerName": p.manager_name,
            "budgetAmount": float(p.budget_amount or 0),
            "startDate": _d(p.start_date),
            "endDate": _d(p.end_date),
        },
    )
    audit(
        db, user_id=current.id, module="project", action="project_submit",
        biz_type="prj_project", biz_id=pid,
        detail={"projectNo": p.project_no, "instanceId": instance.id if instance else 0},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    out = _out(p, _task_counts(db, [pid]).get(pid, 0))
    out["flowInstanceId"] = p.flow_instance_id
    return out


@router.put("/projects/{pid}")
def update_project(
    pid: int,
    body: S.ProjectIn,
    request: Request,
    current: User = Depends(require_perm("project:edit")),
    db: Session = Depends(get_db),
):
    p = _load(db, pid)
    if body.version is not None and body.version != p.version:
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK)
    # 已结项项目只读（P1-3）：结项门禁（WBS 完成 / 评审闭环 / 发运签收）过了才到 closed，
    # 结项后再改基本信息等于让门禁形同虚设。
    if (p.status or "") == "closed":
        raise BizException(R.PROJECT_INVALID_STATE, "项目已结项，只读；如需变更请先撤销结项")
    # 状态**一律不能通过编辑接口改**（P1-3）：立项状态由审批驱动、生命周期由 WBS 联动与结项驱动。
    # 旧实现允许在 LIFECYCLE_STATUSES 之间任意互转（实测 closed → executing 成功）。
    if body.status and body.status != p.status:
        raise BizException(
            R.PROJECT_INVALID_STATE,
            "项目状态不能手工修改：由立项审批、WBS 工序流转与结项审批驱动",
        )
    p.name = body.name or p.name
    new_customer_id = body.customer_id if body.customer_id is not None else p.customer_id
    new_contract_id = body.contract_id if body.contract_id is not None else p.contract_id
    new_manager_id = body.manager_id if body.manager_id is not None else p.manager_id
    new_dept_id = body.dept_id if body.dept_id is not None else p.dept_id
    # 0.61.0：经理/部门须选主数据（项目已有 ID 时派生优先，不拒 —— 存量文本照常保留）
    _assert_project_refs_selected(body, existing_manager_id=p.manager_id, existing_dept_id=p.dept_id)
    refs = _derive_project_refs(
        db,
        customer_id=new_customer_id,
        customer_name=(body.customer_name or p.customer_name) if new_customer_id is None else "",
        contract_id=new_contract_id,
        contract_no=(body.contract_no or p.contract_no) if new_contract_id is None else "",
        manager_id=new_manager_id,
        manager_name=(body.manager_name or p.manager_name) if new_manager_id is None else "",
        dept_id=new_dept_id,
        dept_name=(body.dept_name or p.dept_name) if new_dept_id is None else "",
    )
    p.customer_id = refs["customer_id"]
    p.customer_name = refs["customer_name"]
    p.contract_id = refs["contract_id"]
    p.contract_no = refs["contract_no"]
    p.manager_id = refs["manager_id"]
    p.manager_name = refs["manager_name"]
    p.dept_id = refs["dept_id"]
    p.dept_name = refs["dept_name"]
    p.start_date = body.start_date if body.start_date is not None else p.start_date
    p.end_date = body.end_date if body.end_date is not None else p.end_date
    if body.budget_amount is not None:
        p.budget_amount = body.budget_amount
    p.description = body.description or p.description
    p.remark = body.remark or p.remark
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_update",
        biz_type="prj_project", biz_id=p.id, detail={"projectNo": p.project_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _out(p, _task_counts(db, [pid]).get(pid, 0), _actual_amounts(db, [pid]).get(pid, 0.0))


@router.delete("/projects/{pid}")
def delete_project(
    pid: int,
    request: Request,
    current: User = Depends(require_perm("project:delete")),
    db: Session = Depends(get_db),
):
    p = _load(db, pid)
    if p.status not in ("draft", "cancelled"):
        raise BizException(R.PROJECT_INVALID_STATE, "只有立项中的项目可以删除")
    rows = db.scalars(select(ProjectTask).where(ProjectTask.project_id == pid, ProjectTask.deleted == 0)).all()
    for row in rows:
        row.deleted = 1
    p.deleted = 1
    recycle.track(
        db, Project, p, user=current, module="project", resource="Project",
        cascade=[(ProjectTask, [r.id for r in rows])],
    )
    audit(
        db, user_id=current.id, module="project", action="project_delete",
        biz_type="prj_project", biz_id=p.id, detail={"projectNo": p.project_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": pid, "deleted": True}


# ---------------- 项目任务（甘特行）----------------


@router.get("/projects/{pid}/tasks")
def list_project_tasks(
    pid: int,
    user: User = Depends(require_perm("project:list")),
    db: Session = Depends(get_db),
):
    p = _load(db, pid)
    rows = list(
        db.scalars(
            select(ProjectTask)
            .where(ProjectTask.project_id == pid, ProjectTask.deleted == 0)
            .order_by(ProjectTask.seq, ProjectTask.id)
        ).all()
    )
    return {"items": svc.gantt_data(db, p)["items"], "total": len(rows)}


@router.post("/projects/{pid}/tasks", status_code=201)
def create_project_task(
    pid: int,
    body: S.ProjectTaskIn,
    request: Request,
    current: User = Depends(require_perm("project:edit")),
    db: Session = Depends(get_db),
):
    p = _load(db, pid)
    svc.assert_project_writable(p, "新增 WBS 工序")
    if body.task_id:
        task = db.get(Task, body.task_id)
        if not task or task.deleted:
            raise BizException(R.TASK_INVALID_STATE, "关联任务不存在")
    owner_id, owner_name = svc.resolve_task_owner(db, body.owner_id, body.owner_name)
    row = ProjectTask(
        project_id=pid,
        task_id=body.task_id,
        task_no=body.task_no,
        task_name=body.task_name,
        seq=body.seq,
        group_code=body.group_code,
        owner_id=owner_id,
        owner_name=owner_name,
        start_date=body.start_date,
        end_date=body.end_date,
        progress=body.progress,
        milestone=body.milestone,
        weight=body.weight,
        status=body.status,
        depends_on=body.depends_on,
        source="manual",
        remark=body.remark,
        wbs_code=body.wbs_code,
        phase=body.phase,
        is_critical=int(bool(body.is_critical)),
    )
    db.add(row)
    db.flush()
    task_change_log.write_change(
        db,
        row,
        "create",
        current,
        summary=f"新增工序 {body.wbs_code or ''} {body.task_name or ''}".strip(),
    )
    svc.recompute_progress(db, p)
    audit(
        db, user_id=current.id, module="project", action="project_task_create",
        biz_type="prj_project_task", biz_id=row.id, detail={"projectNo": p.project_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return svc.gantt_data(db, p)


@router.put("/project-tasks/{tid}")
def update_project_task(
    tid: int,
    body: S.ProjectTaskIn,
    request: Request,
    current: User = Depends(require_perm("project:edit")),
    db: Session = Depends(get_db),
):
    row = _load_task(db, tid)
    p = _load(db, row.project_id)
    svc.assert_project_writable(p, "修改 WBS 工序")
    before = {
        "task_name": row.task_name,
        "owner_id": row.owner_id,
        "owner_name": row.owner_name,
        "start_date": row.start_date,
        "end_date": row.end_date,
        "progress": row.progress,
        "milestone": row.milestone,
        "weight": row.weight,
        "status": row.status,
        "depends_on": row.depends_on,
        "remark": row.remark,
        "wbs_code": row.wbs_code,
        "phase": row.phase,
        "is_critical": row.is_critical,
    }
    row.task_no = body.task_no or row.task_no
    row.task_name = body.task_name or row.task_name
    row.seq = body.seq or row.seq
    row.group_code = body.group_code or row.group_code
    requested_name = (body.owner_name or "").strip()
    if body.owner_id is not None:
        oid, oname = svc.resolve_task_owner(db, body.owner_id, "")
        row.owner_id, row.owner_name = oid, oname
    elif requested_name and requested_name != (row.owner_name or ""):
        oid, oname = svc.resolve_task_owner(db, None, requested_name)
        row.owner_id, row.owner_name = oid, oname
    row.start_date = body.start_date if body.start_date is not None else row.start_date
    row.end_date = body.end_date if body.end_date is not None else row.end_date
    row.progress = body.progress
    row.milestone = body.milestone
    row.weight = body.weight if body.weight else row.weight
    row.status = body.status or row.status
    row.depends_on = body.depends_on or row.depends_on
    row.remark = body.remark or row.remark
    row.wbs_code = body.wbs_code or row.wbs_code
    row.phase = body.phase or row.phase
    if body.is_critical is not None:
        row.is_critical = int(bool(body.is_critical))
    db.flush()
    if (before["owner_id"], before["owner_name"]) != (row.owner_id, row.owner_name):
        old_owner = before["owner_name"] or (f"#{before['owner_id']}" if before["owner_id"] else "")
        task_change_log.write_change(
            db,
            row,
            "update",
            current,
            summary=f"负责人：{old_owner or '-'} → {row.owner_name or '-'}",
            field_name="owner_name",
            old_value=old_owner,
            new_value=row.owner_name or "",
        )
    field_labels = [
        ("task_name", "工序名称"),
        ("start_date", "计划开始"),
        ("end_date", "计划完成"),
        ("progress", "进度"),
        ("status", "状态"),
        ("depends_on", "前置工序"),
        ("wbs_code", "WBS 编码"),
        ("phase", "阶段"),
        ("milestone", "里程碑"),
        ("is_critical", "关键路径"),
        ("weight", "权重"),
        ("remark", "备注"),
    ]
    for field, label in field_labels:
        old_v = _task_field_text(before.get(field))
        new_v = _task_field_text(getattr(row, field))
        if old_v != new_v:
            task_change_log.write_change(
                db,
                row,
                "update",
                current,
                summary=f"{label}：{old_v or '-'} → {new_v or '-'}",
                field_name=field,
                old_value=old_v,
                new_value=new_v,
            )
    svc.recompute_progress(db, p)
    audit(
        db, user_id=current.id, module="project", action="project_task_update",
        biz_type="prj_project_task", biz_id=row.id, detail={"projectNo": p.project_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return svc.gantt_data(db, p)


@router.delete("/project-tasks/{tid}")
def delete_project_task(
    tid: int,
    request: Request,
    current: User = Depends(require_perm("project:edit")),
    db: Session = Depends(get_db),
):
    row = _load_task(db, tid)
    p = _load(db, row.project_id)
    svc.assert_project_writable(p, "删除 WBS 工序")
    task_change_log.write_change(
        db, row, "delete", current, summary=f"删除工序 {row.wbs_code or ''} {row.task_name or ''}".strip()
    )
    recycle.soft_delete(db, ProjectTask, row, user=current, module="project", resource="ProjectTask")
    db.flush()
    svc.recompute_progress(db, p)
    audit(
        db, user_id=current.id, module="project", action="project_task_delete",
        biz_type="prj_project_task", biz_id=row.id, detail={"projectNo": p.project_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": tid, "deleted": True}


@router.post("/projects/{pid}/generate-tasks")
def generate_project_tasks(
    pid: int,
    body: S.GenerateTasksIn,
    request: Request,
    current: User = Depends(require_perm("project:edit")),
    db: Session = Depends(get_db),
):
    """从任务输入与排期自动生成项目甘特（CSV 31）。"""
    p = _load(db, pid)
    svc.assert_project_writable(p, "重新生成 WBS")
    stmt = select(Task).where(Task.deleted == 0)
    if body.task_ids:
        stmt = stmt.where(Task.id.in_(body.task_ids))
    elif body.project_id:
        stmt = stmt.where(Task.contract_id == p.contract_id) if p.contract_id else stmt.where(Task.id == -1)
    else:
        stmt = stmt.where(Task.contract_id == p.contract_id) if p.contract_id else stmt.where(Task.id == -1)
    tasks = list(db.scalars(stmt).all())
    created = svc.generate_tasks(db, p, tasks, body.group_code, bool(body.overwrite))
    audit(
        db, user_id=current.id, module="project", action="project_generate_gantt",
        biz_type="prj_project", biz_id=p.id,
        detail={"projectNo": p.project_no, "tasks": len(tasks), "created": len(created)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    data = svc.gantt_data(db, p)
    data["created"] = len(created)
    return data


@router.get("/projects/{pid}/gantt")
def project_gantt(
    pid: int,
    user: User = Depends(require_perm("project:list")),
    db: Session = Depends(get_db),
):
    p = _load(db, pid)
    return svc.gantt_data(db, p)


@router.post("/projects/export")
def export_projects(
    request: Request,
    current: User = Depends(require_perm("project:list:export")),
    db: Session = Depends(get_db),
):
    stmt, _ = apply_list_filters(
        select(Project),
        Project,
        request.query_params,
        db,
        SimpleNamespace(page=1, size=100_000),
        search_cols=["project_no", "name", "customer_name", "contract_no", "manager_name"],
        filter_cols={"status", "customer_id", "contract_id", "manager_id", "dept_id"},
        sort_cols={"id", "project_no", "name", "start_date", "end_date", "progress", "status", "create_time"},
    )
    rows = list(db.scalars(stmt).all())
    counts = _task_counts(db, [p.id for p in rows])
    actuals = _actual_amounts(db, [p.id for p in rows])
    items = [_out(p, counts.get(p.id, 0), actuals.get(p.id, 0.0)) for p in rows]
    payload = export_xlsx_styled(items, EXPORT_COLS, "projects")
    audit(
        db, user_id=current.id, module="project", action="project_export",
        detail={"count": len(rows)}, trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{now_filename("projects", "xlsx")}"'},
    )
