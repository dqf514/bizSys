"""任务扩展路由 /api/v1/task（B5 CSV 19–21）。

工序流转（task_process）、七维分配（task_assignment）、全过程追溯（task_trace）、
操作流程图，以及按任务类型解析默认负责人。
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_any_perm, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.hr import authorization as hr_auth
from app.modules.task import extension as ext
from app.modules.task import schemas as S
from app.modules.task import service as svc
from app.modules.task.models import MASTER_DIMENSIONS, Task, TaskAssignment, TaskProcess, TaskTrace

router = APIRouter(prefix="/task", tags=["task"], route_class=EnvelopeRoute)


def _load_task(db: Session, tid: int) -> Task:
    task = db.get(Task, tid)
    if not task or task.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "任务不存在")
    return task


def _load_process(db: Session, pid: int) -> TaskProcess:
    row = db.get(TaskProcess, pid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "工序不存在")
    return row


def _load_assignment(db: Session, aid: int) -> TaskAssignment:
    row = db.get(TaskAssignment, aid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "分配记录不存在")
    return row


def _load_trace(db: Session, tid: int) -> TaskTrace:
    row = db.get(TaskTrace, tid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "追溯节点不存在")
    return row


# ---------------- 工序流转 ----------------


@router.get("/tasks/{tid}/processes")
def list_processes(
    tid: int,
    user: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    task = _load_task(db, tid)
    ext.assert_task_visible(db, task, user)
    rows = ext.list_processes(db, tid)
    return {"items": [ext.process_out(r) for r in rows], "total": len(rows)}


@router.post("/tasks/{tid}/processes", status_code=201)
def create_process(
    tid: int,
    body: S.ProcessIn,
    request: Request,
    current: User = Depends(require_perm("task:process:edit")),
    db: Session = Depends(get_db),
):
    task = _load_task(db, tid)
    ext.assert_task_visible(db, task, current)
    row = ext.add_process(db, task, body, current)
    audit(
        db, user_id=current.id, module="task", action="process_create",
        biz_type="task_process", biz_id=row.id,
        detail={"taskNo": task.task_no, "process": row.process_code},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return ext.process_out(row)


@router.put("/processes/{pid}")
def update_process(
    pid: int,
    body: S.ProcessUpdateIn,
    request: Request,
    current: User = Depends(require_perm("task:process:edit")),
    db: Session = Depends(get_db),
):
    row = _load_process(db, pid)
    task = _load_task(db, row.task_id)
    ext.assert_task_visible(db, task, current)
    if row.status in ("done", "skipped"):
        raise BizException(R.TASK_PROCESS_INVALID_STATE, "已结束的工序不可修改")
    if body.seq is not None:
        row.seq = body.seq
    if body.process_code:
        row.process_code = body.process_code
    if body.process_name:
        row.process_name = body.process_name
    if body.planned_start is not None:
        row.planned_start = body.planned_start
    if body.planned_end is not None:
        row.planned_end = body.planned_end
    if body.operator_id is not None:
        row.operator_id = body.operator_id
    if body.operator_name:
        row.operator_name = body.operator_name
    if body.dept_id is not None:
        row.dept_id = body.dept_id
    if body.dept_name:
        row.dept_name = body.dept_name
    if body.remark is not None:
        row.remark = body.remark
    if body.doc_id is not None or body.instrument_id is not None or body.env_zone is not None:
        _apply_six_m_extras(
            db, row,
            body.doc_id if body.doc_id is not None else row.doc_id,
            body.instrument_id if body.instrument_id is not None else row.instrument_id,
            body.env_zone if body.env_zone is not None else row.env_zone,
        )
    db.flush()
    audit(
        db, user_id=current.id, module="task", action="process_update",
        biz_type="task_process", biz_id=row.id, detail={"taskNo": task.task_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return ext.process_out(row)


@router.post("/processes/{pid}/start")
def start_process(
    pid: int,
    request: Request,
    current: User = Depends(require_perm("task:process:edit")),
    db: Session = Depends(get_db),
):
    row = _load_process(db, pid)
    task = _load_task(db, row.task_id)
    ext.assert_task_visible(db, task, current)
    ext.start_process(db, task, row, current)
    audit(
        db, user_id=current.id, module="task", action="process_start",
        biz_type="task_process", biz_id=row.id, detail={"taskNo": task.task_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return ext.process_out(row)


@router.post("/processes/{pid}/finish")
def finish_process(
    pid: int,
    request: Request,
    current: User = Depends(require_perm("task:process:edit")),
    db: Session = Depends(get_db),
):
    row = _load_process(db, pid)
    task = _load_task(db, row.task_id)
    ext.assert_task_visible(db, task, current)
    ext.finish_process(db, task, row, current)
    audit(
        db, user_id=current.id, module="task", action="process_finish",
        biz_type="task_process", biz_id=row.id, detail={"taskNo": task.task_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return ext.process_out(row)


@router.post("/processes/{pid}/skip")
def skip_process(
    pid: int,
    request: Request,
    current: User = Depends(require_perm("task:process:edit")),
    db: Session = Depends(get_db),
):
    row = _load_process(db, pid)
    task = _load_task(db, row.task_id)
    ext.assert_task_visible(db, task, current)
    ext.skip_process(db, task, row, current)
    audit(
        db, user_id=current.id, module="task", action="process_skip",
        biz_type="task_process", biz_id=row.id, detail={"taskNo": task.task_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return ext.process_out(row)


@router.delete("/processes/{pid}")
def delete_process(
    pid: int,
    request: Request,
    current: User = Depends(require_perm("task:process:edit")),
    db: Session = Depends(get_db),
):
    row = _load_process(db, pid)
    task = _load_task(db, row.task_id)
    ext.assert_task_visible(db, task, current)
    if row.status == "running":
        raise BizException(R.TASK_PROCESS_INVALID_STATE, "进行中的工序不可删除")
    recycle.soft_delete(db, TaskProcess, row, user=current, module="task", resource="TaskProcess")
    ext.sync_current_process(db, task)
    audit(
        db, user_id=current.id, module="task", action="process_delete",
        biz_type="task_process", biz_id=row.id, detail={"taskNo": task.task_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": pid, "deleted": True}


# ---------------- 七维分配 ----------------


@router.get("/tasks/{tid}/assignments")
def list_assignments(
    tid: int,
    user: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    task = _load_task(db, tid)
    ext.assert_task_visible(db, task, user)
    rows = ext.list_assignments(db, tid)
    return {"items": [ext.assignment_out(r) for r in rows], "total": len(rows)}


def _assert_assignment_auth(db: Session, task: Task, row: TaskAssignment, current: User) -> None:
    """B9-C3 派工授权校验（新建与编辑**共用**，0.32.0 起编辑也要过）。

    - 派「人」→ 受派人须持有该任务依据标准的 test_item 授权；
    - 派「机」→ 派工人须持有覆盖该设备的 device 授权（无授权不得把设备纳入任务资源）。

    读 `row.ref_id`（类型化引用列）而不是入参 —— 0.32.0 之前前端从不提交 `resourceId`，
    这道闸门对「纯文本派工」实际上一直没生效。
    """
    ref_id = row.ref_id
    if row.dimension == "person" and ref_id:
        assignee = db.get(User, ref_id)
        if assignee:
            hr_auth.assert_authorized(
                db,
                assignee,
                auth_type=hr_auth.AUTH_TYPE_TEST_ITEM,
                methods=svc.task_standards(db, task.id),
                label=f"承接任务 {task.task_no}",
            )
    elif row.dimension == "equipment" and ref_id:
        hr_auth.assert_authorized(
            db,
            current,
            auth_type=hr_auth.AUTH_TYPE_DEVICE,
            device_id=ref_id,
            label=f"调度设备 {row.resource_name or ref_id}",
        )


@router.get("/assignment-options")
def assignment_options(
    dimension: str = Query("person", max_length=16),
    q: str = Query("", max_length=64),
    current: User = Depends(require_any_perm("task:assignment:edit", "task:list")),
    db: Session = Depends(get_db),
):
    """七维分配的资源候选（0.32.0）。

    挂在任务域自己的权限上：选个设备 / 物料不需要先去要资产域的权限。
    无主数据的维度（法 / 环 / 测 / 安）返回空数组。
    """
    if dimension not in MASTER_DIMENSIONS:
        return []
    return ext.assignment_resource_options(db, dimension, q.strip())


def _apply_six_m_extras(db: Session, row: TaskAssignment, doc_id, instrument_id, env_zone) -> None:
    """法/环/测扩展关联列校验与写入（不干扰 apply_resource 的 dimension 主数据约束）。"""
    if doc_id:
        from app.modules.quality.models import ControlledDoc

        doc = db.get(ControlledDoc, int(doc_id))
        if not doc or doc.deleted or doc.status == "void":
            raise BizException(R.GENERIC_PARAM, "关联的受控文件不存在或已作废")
        row.doc_id = doc.id
    else:
        row.doc_id = None
    if instrument_id:
        from app.modules.asset.metrology_models import MetrologyInstrument

        inst = db.get(MetrologyInstrument, int(instrument_id))
        if not inst or inst.deleted:
            raise BizException(R.GENERIC_PARAM, "关联的计量器具不存在")
        row.instrument_id = inst.id
    else:
        row.instrument_id = None
    row.env_zone = (env_zone or "").strip()[:64]


@router.post("/tasks/{tid}/assignments", status_code=201)
def create_assignment(
    tid: int,
    body: S.AssignmentIn,
    request: Request,
    current: User = Depends(require_perm("task:assignment:edit")),
    db: Session = Depends(get_db),
):
    task = _load_task(db, tid)
    ext.assert_task_visible(db, task, current)
    row = TaskAssignment(
        task_id=tid,
        dimension=body.dimension,
        qty=body.qty,
        unit=body.unit,
        status=body.status or "pending",
        assigner_id=current.id,
        assigner_name=current.name or "",
        planned_at=body.planned_at,
        remark=body.remark,
    )
    # 资源引用：主数据维度校验存在性并派生编码 / 名称，其余维度只落文本
    ext.apply_resource(db, row, body.resource_id, body.resource_name, body.resource_code)
    _apply_six_m_extras(db, row, body.doc_id, body.instrument_id, body.env_zone)
    _assert_assignment_auth(db, task, row, current)
    db.add(row)
    db.flush()
    audit(
        db, user_id=current.id, module="task", action="assignment_create",
        biz_type="task_assignment", biz_id=row.id,
        detail={"taskNo": task.task_no, "dimension": row.dimension},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return ext.assignment_out(row)


@router.put("/assignments/{aid}")
def update_assignment(
    aid: int,
    body: S.AssignmentUpdateIn,
    request: Request,
    current: User = Depends(require_perm("task:assignment:edit")),
    db: Session = Depends(get_db),
):
    row = _load_assignment(db, aid)
    task = _load_task(db, row.task_id)
    ext.assert_task_visible(db, task, current)
    new_dim = body.dimension or row.dimension
    dim_changed = new_dim != row.dimension
    # 资源引用只在「换了维度 / 给了 id / 改了文本」时重算；只改状态 / 数量不动引用
    ref_touched = (
        dim_changed
        or body.resource_id is not None
        or body.resource_name is not None
        or body.resource_code is not None
    )
    if ref_touched:
        row.dimension = new_dim
        name = body.resource_name if body.resource_name is not None else row.resource_name
        code = body.resource_code if body.resource_code is not None else row.resource_code
        ext.apply_resource(db, row, body.resource_id, name, code)
    if body.qty is not None:
        row.qty = body.qty
    if body.unit:
        row.unit = body.unit
    if body.status:
        row.status = body.status
        if body.status == "confirmed" and not row.confirmed_at:
            row.confirmed_at = datetime.now()
    if body.planned_at is not None:
        row.planned_at = body.planned_at
    if body.remark is not None:
        row.remark = body.remark
    # 资源 / 维度变了，或本次要把分配推进到「已分配 / 已确认」（真正生效的派工动作）
    # → 重跑 B9-C3 授权校验（授权被撤销后不得继续派工 / 确认）
    if ref_touched or body.status in ("allocated", "confirmed"):
        _assert_assignment_auth(db, task, row, current)
    db.flush()
    audit(
        db, user_id=current.id, module="task", action="assignment_update",
        biz_type="task_assignment", biz_id=row.id, detail={"taskNo": task.task_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return ext.assignment_out(row)


@router.delete("/assignments/{aid}")
def delete_assignment(
    aid: int,
    request: Request,
    current: User = Depends(require_perm("task:assignment:edit")),
    db: Session = Depends(get_db),
):
    row = _load_assignment(db, aid)
    task = _load_task(db, row.task_id)
    ext.assert_task_visible(db, task, current)
    recycle.soft_delete(db, TaskAssignment, row, user=current, module="task", resource="TaskAssignment")
    audit(
        db, user_id=current.id, module="task", action="assignment_delete",
        biz_type="task_assignment", biz_id=row.id, detail={"taskNo": task.task_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": aid, "deleted": True}


# ---------------- 全过程追溯 ----------------


@router.get("/tasks/{tid}/traces")
def list_traces(
    tid: int,
    user: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    task = _load_task(db, tid)
    ext.assert_task_visible(db, task, user)
    rows = ext.list_traces(db, tid)
    return {"items": ext.traces_out(db, rows), "total": len(rows)}


@router.post("/tasks/{tid}/traces", status_code=201)
def create_trace(
    tid: int,
    body: S.TraceIn,
    request: Request,
    current: User = Depends(require_perm("task:trace:edit")),
    db: Session = Depends(get_db),
):
    task = _load_task(db, tid)
    ext.assert_task_visible(db, task, current)
    row = ext.add_trace(db, task, body, current)
    audit(
        db, user_id=current.id, module="task", action="trace_create",
        biz_type="task_trace", biz_id=row.id,
        detail={"taskNo": task.task_no, "node": row.node_code},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return ext.traces_out(db, [row])[0]


@router.delete("/traces/{tid}")
def delete_trace(
    tid: int,
    request: Request,
    current: User = Depends(require_perm("task:trace:edit")),
    db: Session = Depends(get_db),
):
    row = _load_trace(db, tid)
    task = _load_task(db, row.task_id)
    ext.assert_task_visible(db, task, current)
    recycle.soft_delete(db, TaskTrace, row, user=current, module="task", resource="TaskTrace")
    audit(
        db, user_id=current.id, module="task", action="trace_delete",
        biz_type="task_trace", biz_id=row.id, detail={"taskNo": task.task_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": tid, "deleted": True}


# ---------------- 操作流程图 / 负责人解析 ----------------


@router.get("/tasks/{tid}/operation-flow")
def operation_flow(
    tid: int,
    user: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    """任务操作流程图：工序节点 + 全过程追溯节点。"""
    task = _load_task(db, tid)
    ext.assert_task_visible(db, task, user)
    return ext.operation_flow(db, task)


@router.get("/tasks/{tid}/owner-suggestion")
def owner_suggestion(
    tid: int,
    user: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    """按任务类型推荐默认负责人（CSV 20：按任务类型流转至对应负责人）。"""
    task = _load_task(db, tid)
    owner_id, owner_name = ext.resolve_owner(db, task.task_type, task.dept_id)
    return {
        "taskId": task.id,
        "taskType": task.task_type,
        "roleGroup": task.role_group or ext.role_group_of(task.task_type),
        "roleGroupText": ext.GROUP_CN.get(
            task.role_group or ext.role_group_of(task.task_type),
            task.role_group or ext.role_group_of(task.task_type),
        ),
        "ownerId": owner_id,
        "ownerName": owner_name,
    }
