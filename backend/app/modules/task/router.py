"""任务路由 /api/v1/task。"""

from datetime import datetime
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Request, Response, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.data_scope import scope_extra_where
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import get_current_user, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.core.upload import max_upload_bytes, read_upload_limited
from app.modules.auth.models import User
from app.modules.contract.models import Contract, ContractDeliverable
from app.modules.hr import authorization as hr_auth
from app.modules.task import extension as ext
from app.modules.task import schemas as S
from app.modules.task import service as svc
from app.modules.task.models import (
    Task,
    TaskAssignment,
    TaskItem,
    TaskProcess,
    TaskSample,
    TaskSampleFlow,
    TaskTrace,
)
from app.services.biz_routing import final_task_map, routing_options
from app.services.excel import export_xlsx_styled, now_filename
from app.services.numbering import next_no

router = APIRouter(prefix="/task", tags=["task"], route_class=EnvelopeRoute)

STATUS_CN = {
    "draft": "创建待提交",
    "approving": "立项审批中",
    "rejected": "已驳回",
    "in_progress": "分配执行中",
    "finished": "已完成",
    "settled": "已结算",
    "stopped": "已停止",
}
STATUSES = list(STATUS_CN)

EXPORT_COLS = [
    {"key": "taskNo", "label": "任务编号", "width": 20},
    {"key": "taskName", "label": "任务名称", "width": 36},
    {"key": "taskTypeLabel", "label": "任务类型", "width": 14},
    {"key": "contractNo", "label": "关联合同", "width": 20},
    {"key": "customerName", "label": "客户名称", "width": 26},
    {"key": "bizBlockLabel", "label": "业务板块", "width": 14},
    {"key": "deptName", "label": "实施部门", "width": 14},
    {"key": "ownerName", "label": "负责人", "width": 10},
    {"key": "receiverUnit", "label": "受检单位", "width": 24},
    {"key": "planFinishDate", "label": "计划完成", "width": 12},
    {"key": "status", "label": "状态", "width": 10},
    {"key": "reportCount", "label": "报告数", "width": 8},
    {"key": "sampleCount", "label": "样品数", "width": 8},
    {"key": "createTime", "label": "创建时间", "width": 19},
]


def _t(v) -> str:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return v or ""


def _d(v) -> str:
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    return v or ""


def _labels(db: Session) -> tuple[dict, dict]:
    return svc.dict_labels(db, "task_type"), svc.dict_labels(db, "biz_block")


def _counts_for(db: Session, ids: list[int]) -> dict[int, tuple[int, int]]:
    """task_id -> (report_count, sample_count)。"""
    if not ids:
        return {}
    item_rows = db.execute(
        select(TaskItem.task_id, func.count())
        .where(TaskItem.task_id.in_(ids), TaskItem.deleted == 0, TaskItem.need_report == 1)
        .group_by(TaskItem.task_id)
    ).all()
    sample_rows = db.execute(
        select(TaskSample.task_id, func.count())
        .where(TaskSample.task_id.in_(ids), TaskSample.deleted == 0)
        .group_by(TaskSample.task_id)
    ).all()
    items = dict(item_rows)
    samples = dict(sample_rows)
    return {i: (items.get(i, 0), samples.get(i, 0)) for i in ids}


def _settle_map(db: Session, ids: list[int]) -> dict[int, str]:
    """task_id -> 结算单状态（财务进度徽标：invoiced=已开票 paid=已到账）。"""
    if not ids:
        return {}
    from app.modules.finance.models import Settlement

    rows = db.scalars(select(Settlement).where(Settlement.task_id.in_(ids), Settlement.deleted == 0)).all()
    return {s.task_id: s.status for s in rows}


def _out(c: Task, labels: tuple[dict, dict], counts: tuple[int, int] = (0, 0), settle_status: str = "") -> dict:
    type_labels, block_labels = labels
    return {
        "id": c.id,
        "taskNo": c.task_no or "",
        "taskName": c.task_name,
        "taskType": c.task_type,
        "taskTypeLabel": type_labels.get(c.task_type, c.task_type),
        "contractId": c.contract_id,
        "entrustId": getattr(c, "entrust_id", None),
        "parentTaskId": getattr(c, "parent_task_id", None),
        "projectId": getattr(c, "project_id", None),
        "deliverableId": getattr(c, "deliverable_id", None),
        "executorId": getattr(c, "executor_id", None),
        "executorName": getattr(c, "executor_name", "") or "",
        "routeSource": getattr(c, "route_source", "") or "",
        "contractNo": c.contract_no,
        "customerId": c.customer_id,
        "customerName": c.customer_name,
        "bizBlock": c.biz_block,
        "bizBlockLabel": block_labels.get(c.biz_block, c.biz_block),
        "deptId": c.dept_id,
        "deptName": c.dept_name,
        "ownerId": c.owner_id,
        "ownerName": c.owner_name,
        "content": c.content or "",
        "partySystem": c.party_system,
        "receiver": c.receiver,
        "receiverUnit": c.receiver_unit,
        "planFinishDate": _d(c.plan_finish_date),
        "planStartDate": _d(c.plan_start_date),
        "durationHours": float(c.duration_hours or 0),
        "priority": c.priority or 5,
        "roleGroup": c.role_group or "",
        "roleGroupText": ext.GROUP_CN.get(c.role_group or "", c.role_group or ""),
        "progress": c.progress or 0,
        "processStage": c.process_stage or "",
        "meshCount": c.mesh_count,
        "solver": c.solver or "",
        "computeResource": c.compute_resource or "",
        "computeCores": c.compute_cores or 0,
        "computeNodes": c.compute_nodes or 0,
        "status": c.status,
        "statusText": STATUS_CN.get(c.status, c.status),
        "settleStatus": settle_status,
        "reportCount": counts[0],
        "sampleCount": counts[1],
        "version": c.version,
        "createTime": _t(c.create_time),
        "updateTime": _t(c.update_time),
    }


def _item_out(i: TaskItem) -> dict:
    return {
        "id": i.id,
        "itemCode": i.item_code,
        "name": i.name,
        "std": i.std,
        "dept": i.dept,
        "inspector": i.inspector,
        "qty": i.qty,
        "settleType": i.settle_type,
        "needReport": bool(i.need_report),
        "reportNo": i.report_no,
        "reportStatus": i.report_status,
        "entrustItemId": getattr(i, "entrust_item_id", None),
    }


def _sample_out(s: TaskSample, pending=None) -> dict:
    """pending：未确认（registered）的样品出入库单，驱动前端「确认中」徽标。"""
    return {
        "id": s.id,
        "sampleNo": s.sample_no or "",
        "name": s.name,
        "model": s.model,
        "vin": s.vin,
        "vehicleType": s.vehicle_type,
        "sampleDate": _d(s.sample_date),
        "inStock": s.in_stock,
        "prototypeId": s.prototype_id,
        "prototypeCode": s.prototype_code or "",
        "ownerType": s.owner_type or "customer",
        "storageCondition": s.storage_condition or "",
        "retentionUntil": _d(s.retention_until),
        "destructiveAllowed": int(s.destructive_allowed or 0),
        "disposedAt": _t(s.disposed_at) if s.disposed_at else "",
        "pendingOrder": (
            {"id": pending.id, "orderNo": pending.order_no, "orderType": pending.order_type, "status": pending.status}
            if pending
            else None
        ),
    }


def _pending_map(db: Session, sample_ids: list[int]) -> dict:
    from app.modules.procurement import service as proc_svc

    return proc_svc.pending_sample_stock_map(db, sample_ids)


def _filtered(db: Session, request: Request, page: PageParams, groups: list[str] | None = None):
    stmt = select(Task)
    if groups is not None:
        # 角色分组可见性（B5 CSV 21）：只被授予 task:group:* 的用户仅见本组任务
        stmt = stmt.where(Task.role_group.in_(groups))
    return apply_list_filters(
        stmt,
        Task,
        request.query_params,
        db,
        page,
        search_cols=["task_no", "task_name", "customer_name"],
        filter_cols={
            "status", "task_type", "biz_block", "dept_id", "owner_id",
            "contract_id", "customer_id", "role_group", "entrust_id", "project_id", "parent_task_id", "executor_id",
        },
        range_cols={"plan_finish_date", "plan_start_date", "create_time"},
        sort_cols={
            "update_time", "create_time", "id", "task_no", "plan_finish_date",
            "plan_start_date", "task_name", "task_type", "customer_name",
            "biz_block", "status", "priority",
        },
    )


@router.get("/routing-options")
def get_routing_options(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """中心 / 终任务类型路由元数据（登录即可读，供合同/委托/任务表单联动）。"""
    return routing_options(db)


@router.post("/tasks/batch-link-contract")
def batch_link_contract(
    body: S.TaskBatchContractIn,
    request: Request,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    """存量未关联合同任务批量补挂已审批合同（不猜测、不覆盖已有关联其它合同的任务）。"""
    c = db.get(Contract, body.contract_id)
    if not c or c.deleted or c.status != "approved":
        raise BizException(R.TASK_CONTRACT_NOT_APPROVED)
    linked, skipped = [], []
    for tid in dict.fromkeys(body.task_ids):
        t = db.get(Task, tid, with_for_update=True)
        if not t or t.deleted:
            skipped.append({"taskId": tid, "reason": "任务不存在"})
            continue
        if t.contract_id and t.contract_id != c.id:
            skipped.append({"taskId": tid, "reason": "已关联其它合同"})
            continue
        t.contract_id = c.id
        t.contract_no = c.contract_no or ""
        t.customer_id = c.customer_id
        t.customer_name = c.customer_name
        t.update_by = current.id
        t.update_time = datetime.now()
        linked.append(tid)
    audit(db, user_id=current.id, module="task", action="task_batch_link_contract",
          biz_type="contract", biz_id=c.id, detail={"linked": len(linked), "skipped": len(skipped)})
    db.commit()
    return {"linkedTaskIds": linked, "skipped": skipped}


@router.get("/tasks")
def list_tasks(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    stmt, total = _filtered(db, request, PageParams(page=page, size=size), ext.visible_role_groups(db, user))
    rows = db.scalars(stmt).all()
    labels = _labels(db)
    cnts = _counts_for(db, [r.id for r in rows])
    settles = _settle_map(db, [r.id for r in rows])
    return {
        "items": [_out(r, labels, cnts.get(r.id, (0, 0)), settles.get(r.id, "")) for r in rows],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/tasks/counts")
def task_counts(
    user: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    # FB202612150007 #7①②：计数必须与列表**同口径**套角色分组可见性 ——
    # 旧实现只过滤 deleted，被授予 task:group:* 的用户看到「全部 24 / 草稿 23」
    # 但列表里只有本组 1 条，页签计数与列表严重不符。
    groups = ext.visible_role_groups(db, user)
    stmt = select(Task.status, func.count()).where(Task.deleted == 0, *scope_extra_where(Task, db))
    if groups is not None:
        stmt = stmt.where(Task.role_group.in_(groups))
    rows = db.execute(stmt.group_by(Task.status)).all()
    data = {s: 0 for s in STATUSES}
    data.update({s: n for s, n in rows})
    data["all"] = sum(data.values())
    return data


def _load(db: Session, tid: int) -> Task:
    t = db.get(Task, tid)
    if not t or t.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    return t


def _apply(t: Task, body: S.TaskIn) -> None:
    t.task_name = body.task_name
    t.task_type = body.task_type
    t.content = body.content
    t.receiver = body.receiver
    t.receiver_unit = body.receiver_unit
    t.biz_block = body.biz_block
    t.dept_id = body.dept_id
    t.dept_name = body.dept_name
    t.owner_id = body.owner_id
    t.owner_name = body.owner_name
    t.executor_id = body.executor_id
    t.executor_name = body.executor_name or ""
    t.project_id = body.project_id
    t.parent_task_id = body.parent_task_id
    t.deliverable_id = body.deliverable_id
    t.party_system = body.party_system
    t.plan_finish_date = body.plan_finish_date
    # --- B5 扩展字段：仅在请求显式携带时覆盖，避免部分更新被默认值冲掉 ---
    given = body.model_fields_set
    if "plan_start_date" in given:
        t.plan_start_date = body.plan_start_date
    if "duration_hours" in given:
        t.duration_hours = body.duration_hours
    if "priority" in given:
        t.priority = body.priority
    if "role_group" in given:
        t.role_group = (body.role_group or "").strip()
    if "mesh_count" in given:
        t.mesh_count = body.mesh_count
    if "solver" in given:
        t.solver = body.solver
    if "compute_resource" in given:
        t.compute_resource = body.compute_resource
    if "compute_cores" in given:
        t.compute_cores = body.compute_cores
    if "compute_nodes" in given:
        t.compute_nodes = body.compute_nodes


def _derive(t: Task, db: Session, body: S.TaskIn, current: User) -> None:
    """派生角色分组与默认负责人（B5 CSV 20/21）。

    - 角色分组：请求未指定时按任务类型推导（仿真 / 模型 / 试验 / 委外）；
    - 负责人：请求未指定时按任务类型在字典 `task_owner_rule` 中解析对应角色负责人，
      解析不到才落到当前登录人。
    """
    if not t.role_group:
        t.role_group = ext.role_group_of(t.task_type)
    if not t.owner_id:
        owner_id, owner_name = ext.resolve_owner(db, t.task_type, t.dept_id)
        if owner_id:
            t.owner_id = owner_id
            t.owner_name = owner_name
    if not t.owner_id:
        t.owner_id = current.id
        t.owner_name = t.owner_name or current.name or current.username
    if not t.executor_id and t.owner_id:
        t.executor_id = t.owner_id
        t.executor_name = t.executor_name or t.owner_name


def _apply_task_links(db: Session, t: Task, body: S.TaskIn) -> None:
    """终任务类型路由联动与关联主数据校验（来源委托/项目/父任务/交付物/执行责任人）。"""
    ft = (body.final_task_type or "").strip()
    if ft:
        fmap = final_task_map(db)
        if ft not in fmap:
            raise BizException(R.GENERIC_PARAM, "终任务类型无效或已停用")
        info = fmap[ft]
        t.task_type = info.get("taskType") or t.task_type
        if info.get("bizBlock"):
            t.biz_block = info["bizBlock"]
        t.role_group = info.get("roleGroup") or t.role_group
        t.route_source = "manual"
    if t.executor_id:
        u = db.get(User, t.executor_id)
        if not u or u.deleted or u.status != "enabled":
            raise BizException(R.GENERIC_PARAM, "执行责任人不存在或已停用")
        t.executor_name = u.name or u.username
    elif not t.executor_name:
        t.executor_name = ""
    if t.project_id:
        from app.modules.project.models import Project

        p = db.get(Project, t.project_id)
        if not p or p.deleted:
            raise BizException(R.GENERIC_PARAM, "所属项目不存在")
    if t.deliverable_id:
        d = db.get(ContractDeliverable, t.deliverable_id)
        if not d or d.deleted:
            raise BizException(R.GENERIC_PARAM, "关联交付物不存在")


def _bind_contract(db: Session, t: Task, contract_id: int | None) -> None:
    if not contract_id:
        t.contract_id = None
        t.contract_no = ""
        t.customer_id = None
        t.customer_name = ""
        return
    c = db.get(Contract, contract_id)
    if not c or c.deleted or c.status != "approved":
        raise BizException(R.TASK_CONTRACT_NOT_APPROVED)
    t.contract_id = c.id
    t.contract_no = c.contract_no
    t.customer_id = c.customer_id
    t.customer_name = c.customer_name


@router.post("/tasks", status_code=201)
def create_task(
    body: S.TaskIn,
    current: User = Depends(require_perm("task:create")),
    db: Session = Depends(get_db),
):
    # draft 不占正式 RW 编号：提交审批时才由编号规则发放（与合同一致，F3 流程驱动）
    t = Task(task_no=None, status="draft", create_by=current.id)
    _apply(t, body)
    _bind_contract(db, t, body.contract_id)
    _apply_task_links(db, t, body)
    _derive(t, db, body, current)
    if not t.executor_id and t.owner_id:
        t.executor_id = t.owner_id
        t.executor_name = t.executor_name or t.owner_name
    db.add(t)
    db.flush()
    svc.sync_items(db, t, body.items)
    svc.sync_samples(db, t, body.samples, current)
    audit(db, user_id=current.id, module="task", action="task_create", biz_type="task", biz_id=t.id)
    db.commit()
    return _detail(db, t)


def _detail(db: Session, t: Task) -> dict:
    labels = _labels(db)
    cnts = _counts_for(db, [t.id])
    data = _out(t, labels, cnts.get(t.id, (0, 0)), _settle_map(db, [t.id]).get(t.id, ""))
    data["items"] = [_item_out(i) for i in t.items if not i.deleted]
    samples = [s for s in t.samples if not s.deleted]
    pending = _pending_map(db, [s.id for s in samples])
    data["samples"] = [_sample_out(s, pending.get(s.id)) for s in samples]
    flow_rows = db.execute(
        select(TaskSampleFlow, TaskSample.sample_no)
        .outerjoin(TaskSample, TaskSample.id == TaskSampleFlow.sample_id)
        .where(TaskSampleFlow.task_id == t.id, TaskSampleFlow.deleted == 0)
        .order_by(TaskSampleFlow.at.desc(), TaskSampleFlow.id.desc())
    ).all()
    data["logs"] = [
        {
            "id": f.id,
            "sampleNo": sample_no or "",
            "action": f.action,
            "operatorName": f.operator_name,
            "createTime": _t(f.at),
            "remark": f.remark or "",
        }
        for f, sample_no in flow_rows
    ]
    data["flow"] = _flow_info(db, t)
    return data


def _flow_info(db: Session, t: Task) -> dict | None:
    """任务立项流程实例（最新一个）+ 时间线；从未发起流程返回 None。"""
    from app.modules.approval import service as approval_svc
    from app.modules.approval.models import ApprovalInstance

    inst = db.scalar(
        select(ApprovalInstance)
        .where(
            ApprovalInstance.biz_type == "task",
            ApprovalInstance.biz_id == t.id,
            ApprovalInstance.deleted == 0,
        )
        .order_by(ApprovalInstance.id.desc())
        .limit(1)
    )
    if not inst:
        return None
    return {
        "instanceId": inst.id,
        "status": inst.status,
        "definitionCode": inst.definition_code,
        "timeline": approval_svc.instance_timeline(db, inst.id)["records"],
    }


@router.get("/tasks/{tid}")
def get_task(
    tid: int,
    user: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    ext.assert_task_visible(db, t, user)
    return _detail(db, t)


@router.put("/tasks/{tid}")
def update_task(
    tid: int,
    body: S.TaskIn,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    ext.assert_task_visible(db, t, current)
    if t.status not in ("draft", "rejected"):
        raise BizException(R.TASK_INVALID_STATE, "仅草稿/已驳回任务可编辑")
    if body.version is not None and body.version != t.version:
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK)
    _apply(t, body)
    _bind_contract(db, t, body.contract_id)
    _apply_task_links(db, t, body)
    _derive(t, db, body, current)
    if not t.executor_id and t.owner_id and not t.executor_name:
        t.executor_name = t.owner_name
    t.version += 1
    t.update_time = datetime.now()
    svc.sync_items(db, t, body.items)
    svc.sync_samples(db, t, body.samples, current)
    audit(db, user_id=current.id, module="task", action="task_update", biz_type="task", biz_id=tid)
    db.commit()
    return _detail(db, t)


@router.delete("/tasks/{tid}")
def delete_task(
    tid: int,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    ext.assert_task_visible(db, t, current)
    if t.status != "draft":
        raise BizException(R.TASK_INVALID_STATE, "仅草稿任务可删除")
    cascade = []
    for model in (TaskItem, TaskSample, TaskProcess, TaskAssignment, TaskTrace):
        ids = list(db.scalars(select(model.id).where(model.task_id == tid, model.deleted == 0)).all())
        if ids:
            cascade.append((model, ids))
    recycle.soft_delete(
        db, Task, t, user=current, title=t.task_name, module="task", resource="Task", cascade=cascade
    )
    t.update_time = datetime.now()
    audit(db, user_id=current.id, module="task", action="task_delete", biz_type="task", biz_id=tid)
    db.commit()
    return None


# ---------------- 状态动作 ----------------

_ACTION_PERM = {
    # 提交分配除主权限外还需 task:assign（种子已发该权限码）
    "submit": ("task:submit", "task:assign"),
    "finish": ("task:edit",),
    "stop": ("task:edit",),
}


def _action_endpoint(action: str):
    perms = _ACTION_PERM[action]

    def _run(
        tid: int,
        current: User = Depends(require_perm(perms[0])),
        db: Session = Depends(get_db),
    ):
        if "super" not in current.role_codes:
            for p in perms[1:]:
                if p not in current.perm_codes:
                    raise BizException(R.AUTH_FORBIDDEN, f"缺少权限：{p}", http_status=403)
        t = _load(db, tid)
        svc.transition(db, t, action, current)
        audit(db, user_id=current.id, module="task", action=f"task_{action}", biz_type="task", biz_id=tid,
              detail={"status": t.status})
        db.commit()
        return {"id": t.id, "status": t.status, "statusText": STATUS_CN.get(t.status, t.status)}

    _run.__name__ = f"task_{action}"
    return _run


for _a in ("submit", "finish", "stop"):
    router.post(f"/tasks/{{tid}}/{_a}")(_action_endpoint(_a))
del _a


# ---------------- 子条目 ----------------


@router.post("/tasks/{tid}/items", status_code=201)
def add_item(
    tid: int,
    body: S.ItemIn,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    if t.status not in ("draft", "in_progress"):
        raise BizException(R.TASK_INVALID_STATE)
    row = TaskItem(
        task_id=t.id,
        item_code=body.item_code or f"{len(t.items) + 1:02d}",
        name=body.name,
        std=body.std,
        dept=body.dept,
        inspector=body.inspector,
        qty=body.qty,
        settle_type=body.settle_type,
        need_report=body.need_report,
    )
    if row.need_report and t.task_no:
        # 草稿不占报告编号：任务提交时统一发放
        row.report_no = next_no(db, "report")
        row.report_status = "pending"
    db.add(row)
    t.update_time = datetime.now()
    db.commit()
    return _item_out(row)


@router.put("/items/{iid}")
def update_item(
    iid: int,
    body: S.ItemIn,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(TaskItem, iid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    t = _load(db, row.task_id)
    if t.status not in ("draft", "in_progress"):
        raise BizException(R.TASK_INVALID_STATE)
    row.name = body.name
    row.std = body.std
    row.dept = body.dept
    row.inspector = body.inspector
    row.qty = body.qty
    row.settle_type = body.settle_type
    if body.need_report and not row.need_report:
        row.need_report = 1
        if not row.report_no and t.task_no:
            row.report_no = next_no(db, "report")
        row.report_status = row.report_status or "pending"
    elif not body.need_report:
        row.need_report = 0
        row.report_status = ""
    if body.item_code:
        row.item_code = body.item_code
    row.update_time = datetime.now()
    db.commit()
    return _item_out(row)


@router.delete("/items/{iid}")
def delete_item(
    iid: int,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(TaskItem, iid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    t = _load(db, row.task_id)
    if t.status != "draft":
        raise BizException(R.TASK_INVALID_STATE, "仅草稿任务可删除条目")
    recycle.soft_delete(db, TaskItem, row, user=current, module="task", resource="TaskItem")
    db.commit()
    return None


# ---------------- 样品 ----------------

SAMPLE_STATUS_CN = {"in": "在库", "out": "出库"}

SAMPLE_EXPORT_COLS = [
    {"key": "sampleNo", "label": "样品编号", "width": 22},
    {"key": "name", "label": "样品名称", "width": 24},
    {"key": "model", "label": "型号", "width": 16},
    {"key": "vin", "label": "VIN", "width": 22},
    {"key": "vehicleType", "label": "车型", "width": 12},
    {"key": "taskNo", "label": "所属任务", "width": 18},
    {"key": "taskName", "label": "任务名称", "width": 30},
    {"key": "customerName", "label": "客户", "width": 24},
    {"key": "sampleDate", "label": "送样日期", "width": 12},
    {"key": "inStockText", "label": "库存状态", "width": 10},
    {"key": "createTime", "label": "创建时间", "width": 19},
]


def _sample_row(s: TaskSample, t: Task | None, pending=None) -> dict:
    return {
        **_sample_out(s, pending),
        "taskId": s.task_id,
        "taskNo": (t.task_no or "") if t else "",
        "taskName": t.task_name if t else "",
        "customerName": t.customer_name if t else "",
        "createTime": _t(s.create_time),
    }


def _filtered_samples(db: Session, request: Request, page: PageParams):
    """跨任务样品列表：JOIN 任务取编号/名称/客户；q 覆盖样品编号/名称/VIN/任务名/客户名。"""
    stmt = (
        select(TaskSample, Task)
        .join(Task, Task.id == TaskSample.task_id)
        .where(TaskSample.deleted == 0, Task.deleted == 0)
    )
    q = (request.query_params.get("q") or "").strip()
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(
                TaskSample.sample_no.like(like),
                TaskSample.name.like(like),
                TaskSample.vin.like(like),
                Task.task_name.like(like),
                Task.customer_name.like(like),
            )
        )
    stock = request.query_params.get("status")
    if stock in ("in", "out"):
        stmt = stmt.where(TaskSample.in_stock == stock)
    proto = (request.query_params.get("filters[prototype_id]") or "").strip()
    if proto.isdigit():
        stmt = stmt.where(TaskSample.prototype_id == int(proto))
    sort = (request.query_params.get("sort") or "").strip()
    sort_cols = {
        "create_time": TaskSample.create_time,
        "sample_date": TaskSample.sample_date,
        "id": TaskSample.id,
        "sample_no": TaskSample.sample_no,
        "name": TaskSample.name,
        "in_stock": TaskSample.in_stock,
        "task_name": Task.task_name,
        "task_no": Task.task_no,
        "customer_name": Task.customer_name,
    }
    col = TaskSample.create_time
    direction = "desc"
    if ":" in sort:
        key, _, d = sort.partition(":")
        if key in sort_cols:
            col = sort_cols[key]
            direction = "asc" if d == "asc" else "desc"
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = stmt.order_by(col.asc() if direction == "asc" else col.desc(), TaskSample.id.desc())
    stmt = stmt.offset((page.page - 1) * page.size).limit(page.size)
    return stmt, total


@router.get("/samples")
def list_samples(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("task:sample:list")),
    db: Session = Depends(get_db),
):
    stmt, total = _filtered_samples(db, request, PageParams(page=page, size=size))
    rows = db.execute(stmt).all()
    pending = _pending_map(db, [s.id for s, _ in rows])
    return {
        "items": [_sample_row(s, t, pending.get(s.id)) for s, t in rows],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/samples/counts")
def sample_counts(
    user: User = Depends(require_perm("task:sample:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(TaskSample.in_stock, func.count())
        .join(Task, Task.id == TaskSample.task_id)
        .where(TaskSample.deleted == 0, Task.deleted == 0)
        .group_by(TaskSample.in_stock)
    ).all()
    data = {"in": 0, "out": 0}
    data.update({s: n for s, n in rows})
    data["all"] = sum(data.values())
    return data


@router.post("/samples/export")
def export_samples(
    request: Request,
    current: User = Depends(require_perm("task:sample:list:export")),
    db: Session = Depends(get_db),
):
    stmt, _ = _filtered_samples(db, request, SimpleNamespace(page=1, size=100_000))
    rows = db.execute(stmt).all()
    pending = _pending_map(db, [s.id for s, _ in rows])
    payload_rows = []
    for s, t in rows:
        item = _sample_row(s, t, pending.get(s.id))
        item["inStockText"] = SAMPLE_STATUS_CN.get(s.in_stock, s.in_stock)
        payload_rows.append(item)
    payload = export_xlsx_styled(payload_rows, SAMPLE_EXPORT_COLS, "samples")
    audit(
        db,
        user_id=current.id,
        module="task",
        action="sample_export",
        detail={"count": len(payload_rows)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('samples')}"},
    )


@router.post("/tasks/{tid}/samples", status_code=201)
def add_sample(
    tid: int,
    body: S.SampleIn,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    if t.status in ("finished", "settled", "stopped"):
        raise BizException(R.TASK_INVALID_STATE)
    row = TaskSample(
        task_id=t.id,
        # 草稿任务无编号 → 样品同步无编号，提交时统一发放
        sample_no=svc.next_sample_no(db, t) if t.task_no else None,
        name=body.name,
        model=body.model,
        vin=body.vin,
        vehicle_type=body.vehicle_type,
        sample_date=body.sample_date,
        in_stock=body.in_stock,
    )
    svc.sync_sample_prototype(db, row, body.prototype_id)
    db.add(row)
    t.update_time = datetime.now()
    db.flush()
    db.add(
        TaskSampleFlow(
            sample_id=row.id, task_id=t.id, action="in",
            operator_id=current.id, operator_name=current.name or current.username,
            remark="初始登记",
        )
    )
    db.commit()
    return _sample_out(row)


@router.post("/samples/ai-ocr")
def ai_ocr_sample(
    file: UploadFile,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    """样品标签拍照识别：返回字段草稿（不落库，人工确认后随任务/样品保存）。"""
    from app.common import upload_policy
    from app.core.upload import read_upload_limited
    from app.modules.task import ai_sample_ocr

    return ai_sample_ocr.ai_ocr_sample(
        db, current, file.filename or "",
        read_upload_limited(file, max_upload_bytes(upload_policy.resolve(db, "task_ocr").max_mb)),
    )


@router.put("/samples/{sid}")
def update_sample(
    sid: int,
    body: S.SampleIn,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(TaskSample, sid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if row.disposed_at is not None:
        raise BizException(R.TASK_INVALID_STATE, "样品已完成处置，不可再修改或出入库")
    row.owner_type = body.owner_type or "customer"
    row.storage_condition = body.storage_condition or ""
    row.retention_until = body.retention_until
    row.destructive_allowed = 1 if body.destructive_allowed else 0
    row.name = body.name
    row.model = body.model
    row.vin = body.vin
    row.vehicle_type = body.vehicle_type
    row.sample_date = body.sample_date
    svc.sync_sample_prototype(db, row, body.prototype_id)
    if body.in_stock != row.in_stock:
        pending = _pending_map(db, [row.id]).get(row.id)
        if pending:
            raise BizException(R.TASK_INVALID_STATE, "样品存在待确认的出入库单，禁止直接调整库存状态")
        row.in_stock = body.in_stock
        db.add(
            TaskSampleFlow(
                sample_id=row.id, task_id=row.task_id, action=body.in_stock,
                operator_id=current.id, operator_name=current.name or current.username,
                remark="编辑时调整",
            )
        )
    row.update_time = datetime.now()
    db.commit()
    return _sample_out(row, _pending_map(db, [row.id]).get(row.id))


@router.delete("/samples/{sid}")
def delete_sample(
    sid: int,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(TaskSample, sid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if _pending_map(db, [sid]):
        raise BizException(R.TASK_INVALID_STATE, "样品存在待确认的出入库单，请先确认或取消")
    recycle.soft_delete(db, TaskSample, row, user=current, module="task", resource="TaskSample")
    db.commit()
    return None


@router.get("/samples/{sid}/movements")
def sample_movements(
    sid: int,
    user: User = Depends(require_perm("task:sample:list")),
    db: Session = Depends(get_db),
):
    """样品流转轨迹（0.27.0）：已关联样件台账 → 该样件的全部流水（任务出入库 + 借出归还 + 访客交接）。"""
    from app.services.sample_movements import timeline

    row = db.get(TaskSample, sid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    items = timeline(db, sample_id=sid)
    return {
        "items": items,
        "total": len(items),
        "prototypeId": row.prototype_id,
        "prototypeCode": row.prototype_code or "",
    }


def _stock(sid: int, flag: str, current: User, db: Session) -> dict:
    """样品入/出库：统一生成采购模块待确认 StockOrder，确认后才回写 in_stock。"""
    from app.modules.procurement import service as proc_svc

    row = db.get(TaskSample, sid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    order = proc_svc.register_sample_stock(db, row, flag, current)
    db.commit()
    return _sample_out(row, order)


@router.post("/samples/{sid}/in")
def sample_in(
    sid: int,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    return _stock(sid, "in", current, db)


@router.post("/samples/{sid}/out")
def sample_out(
    sid: int,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    return _stock(sid, "out", current, db)


@router.post("/samples/{sid}/stock-cancel")
def sample_stock_cancel(
    sid: int,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    """取消待确认的样品出入库登记（逻辑删单）；样品 in_stock 未动，保持原状态。"""
    from app.modules.procurement import service as proc_svc

    row = db.get(TaskSample, sid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    order = proc_svc.pending_sample_stock_map(db, [sid]).get(sid)
    if not order:
        raise BizException(R.TASK_INVALID_STATE, "无待确认的出入库单")
    proc_svc.cancel_sample_stock(db, order, current)
    db.commit()
    return _sample_out(row)


# ---------------- 导出 ----------------


@router.post("/tasks/export")
def export_tasks(
    request: Request,
    current: User = Depends(require_perm("task:list:export")),
    db: Session = Depends(get_db),
):
    stmt, _ = _filtered(
        db, request, SimpleNamespace(page=1, size=100_000), ext.visible_role_groups(db, current)
    )
    rows = db.scalars(stmt).all()
    labels = _labels(db)
    cnts = _counts_for(db, [r.id for r in rows])
    payload_rows = []
    for r in rows:
        item = _out(r, labels, cnts.get(r.id, (0, 0)))
        item["status"] = STATUS_CN.get(r.status, r.status)
        payload_rows.append(item)
    payload = export_xlsx_styled(payload_rows, EXPORT_COLS, "tasks")
    audit(
        db,
        user_id=current.id,
        module="task",
        action="task_export",
        detail={"count": len(payload_rows)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('tasks')}"},
    )


# ---------------- 进度记录（拍照记进度） ----------------


def _progress_out(r) -> dict:
    return {
        "id": r.id,
        "percent": r.percent,
        "note": r.note,
        "imagePath": r.image_path,
        "source": r.source,
        "operatorName": r.operator_name,
        "createTime": _t(r.create_time),
    }


@router.get("/tasks/{tid}/progress")
def list_progress(
    tid: int,
    _: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    """任务进度日志。

    **P2 统一分页形状**：旧实现直接返回**裸 list** —— 全站唯一一处不符合
    `{items, total, page, size}` 契约的列表端点（`ResponsiveTable` 的分页条 /
    `page_result` 都按这个形状写）。这里包一层；仍然一次返回全部（进度日志条数有限，
    不引入分页参数，避免再多一套前端状态）。

    ⚠️ 前端 `api/ai.ts::listTaskProgress` 的返回类型是 `TaskProgressLogItem[]`，
    需要改成取 `.items`（见报告「需要清单外文件改动」）。
    """
    from app.common.pagination import page_result

    _load(db, tid)
    items = svc.list_progress(db, tid)
    return page_result(items, len(items), 1, len(items))


@router.post("/tasks/{tid}/progress/ai-image")
def ai_progress_image(
    tid: int,
    file: UploadFile,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    """上传现场照片：存 uploads/task_progress/ + AI 视觉分析出进度草稿（不落库，人工确认后才写）。"""
    import uuid
    from pathlib import Path

    from app.core.config import settings

    t = _load(db, tid)
    filename = file.filename or ""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    from app.services import ai as ai_svc

    if ext not in ai_svc.IMAGE_EXTS:
        raise BizException(R.GENERIC_PARAM, f"进度照片仅支持图片格式（{'/'.join(sorted(ai_svc.IMAGE_EXTS))}）")
    from app.common import upload_policy

    data = read_upload_limited(file, max_upload_bytes(upload_policy.resolve(db, "task_image").max_mb))
    if not data:
        raise BizException(R.GENERIC_PARAM, "文件为空")
    rel = Path("task_progress") / f"{uuid.uuid4().hex}.{ext}"
    dest = Path(settings.upload_dir) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    result = svc.ai_analyze_progress(db, t, filename, data, current)
    audit(db, user_id=current.id, module="task", action="task_progress_ai", biz_type="task", biz_id=tid,
          detail={"file": filename})
    db.commit()
    return {**result, "imagePath": str(rel)}


@router.post("/tasks/{tid}/progress", status_code=201)
def add_progress(
    tid: int,
    body: S.ProgressIn,
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    # B9-C3：录入人须持有该任务依据标准的 test_item 授权（HR 3.4「未授权不能录入数据」）
    hr_auth.assert_authorized(
        db,
        current,
        auth_type=hr_auth.AUTH_TYPE_TEST_ITEM,
        methods=svc.task_standards(db, t.id),
        label="录入检测进度",
    )
    row = svc.add_progress(db, t, body, current)
    audit(db, user_id=current.id, module="task", action="task_progress_add", biz_type="task", biz_id=tid,
          detail={"percent": body.percent, "source": body.source})
    db.commit()
    return _progress_out(row)


@router.get("/progress-images/{log_id}")
def progress_image(
    log_id: int,
    _: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    """进度照片查看（按日志行鉴权 + 路径白名单 + upload_dir 边界校验）。

    三重防护：① 只认服务端生成形式的相对路径（svc.normalize_progress_image_path）；
    ② resolve 后必须仍在 upload_dir 内（防符号链接 / 相对段逃逸）；
    ③ 存量脏数据（历史 image_path 已被写入非法值）一律 404，不回落到直出。
    """
    from pathlib import Path

    from fastapi.responses import FileResponse

    from app.core.config import settings
    from app.modules.task.models import TaskProgressLog

    row = db.get(TaskProgressLog, log_id)
    if not row or row.deleted or not row.image_path:
        raise BizException(R.GENERIC_NOT_FOUND)
    try:
        rel = svc.normalize_progress_image_path(row.image_path)
    except BizException:
        raise BizException(R.GENERIC_NOT_FOUND) from None
    if not rel:
        raise BizException(R.GENERIC_NOT_FOUND)
    root = Path(settings.upload_dir).resolve()
    dest = (root / rel).resolve()
    if not dest.is_relative_to(root):
        raise BizException(R.GENERIC_NOT_FOUND)
    if not dest.is_file():
        raise BizException(R.GENERIC_NOT_FOUND, "文件已丢失")
    return FileResponse(dest)
