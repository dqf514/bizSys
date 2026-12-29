"""在线任务委托（B2）：委托单状态机、受理发号、生成任务草稿、抄送业务负责人。

行业口径（汽车检测/检验/认证与风洞实验室通用流程）：
    客户在线提交委托申请（基于已审批合同）→ 客户经理受理（技术要求澄清）→ 生成任务草稿
    → 任务流转到试验/加工/仿真执行 → 报告交付 → 委托关闭。
「业务经理代提交」用于电话/邮件委托的补录，来源标记 source=staff 以便区分。
"""

from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.common import notify as notify_svc
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.contract.models import Contract, ContractDeliverable
from app.modules.task.models import Task, TaskEntrust, TaskEntrustItem, TaskItem
from app.services.biz_routing import center_map, default_owner_for_center, entrust_default_map, final_task_map
from app.services.numbering import next_no

# 委托类型 → 业务板块 / 任务类型（受理生成任务时使用）
TYPE_BIZ_BLOCK = {
    "sim": "cfd",
    "model": "model_center",
    "test": "windtunnel_dept",
    "outsource": "",
}
TYPE_TASK_TYPE = {
    "sim": "cfd",
    "model": "model",
    "test": "windtunnel",
    "outsource": "outsource",
}

# 状态机：允许的前置状态 → 目标状态
TRANSITIONS: dict[str, tuple[set[str], str]] = {
    "submit": ({"draft", "rejected"}, "submitted"),
    "accept": ({"submitted"}, "accepted"),
    "reject": ({"submitted"}, "rejected"),
    "dispatch": ({"accepted"}, "dispatched"),
    "close": ({"dispatched"}, "closed"),
    "cancel": ({"draft", "submitted", "accepted"}, "cancelled"),
}

STATUS_CN = {
    "draft": "草稿",
    "submitted": "待受理",
    "accepted": "已受理",
    "rejected": "已驳回",
    "dispatched": "已生成任务",
    "closed": "已关闭",
    "cancelled": "已取消",
}
STATUSES = list(STATUS_CN)

# 访客管理人员权限点（B3 落地后自动生效；当前无此权限时跳过抄送）
VISITOR_ADMIN_PERM = "visitor:visit:list"


def transition(db: Session, entrust: TaskEntrust, action: str) -> TaskEntrust:
    """按状态机流转；受理时发放委托单号。"""
    spec = TRANSITIONS.get(action)
    if not spec:
        raise BizException(R.GENERIC_PARAM, f"未知动作：{action}")
    allowed, target = spec
    if entrust.status not in allowed:
        raise BizException(
            R.TASK_ENTRUST_INVALID_STATE,
            f"状态「{STATUS_CN.get(entrust.status, entrust.status)}」不允许执行「{action}」",
        )
    if action == "accept" and not entrust.entrust_no:
        entrust.entrust_no = next_no(db, "entrust")
        db.flush()
    entrust.status = target
    entrust.version += 1
    entrust.update_time = datetime.now()
    return entrust


def _default_biz_block_for_entrust(db: Session, entrust_type: str) -> str:
    em = entrust_default_map(db)
    ft = em.get(entrust_type or "", "")
    info = final_task_map(db).get(ft) or {}
    if info.get("bizBlock"):
        return info["bizBlock"]
    return TYPE_BIZ_BLOCK.get(entrust_type or "", "")


def load_contract(db: Session, contract_id: int | None) -> Contract | None:
    """取委托关联合同；必须已审批通过。"""
    if not contract_id:
        return None
    c = db.get(Contract, contract_id)
    if not c or c.deleted or c.status != "approved":
        raise BizException(R.TASK_ENTRUST_CONTRACT_INVALID)
    return c


def create_entrust(
    db: Session,
    body,
    *,
    source: str = "portal",
    applicant_type: str = "portal",
    applicant_id: int | None = None,
    applicant_name: str = "",
    applicant_phone: str = "",
    customer_id: int | None = None,
    customer_name: str = "",
    handler_id: int | None = None,
    handler_name: str = "",
) -> TaskEntrust:
    """创建委托单（status=submitted，客户自助与业务代提交提交后即待受理）。"""
    contract = load_contract(db, body.contract_id)
    if contract:
        customer_id = contract.customer_id
        customer_name = contract.customer_name
    if not customer_id:
        raise BizException(R.CRM_ACCOUNT_NOT_BOUND, "委托单必须关联已审批的合同或绑定往来单位")

    entrust = TaskEntrust(
        title=body.title,
        entrust_type=body.entrust_type or "",
        contract_id=contract.id if contract else None,
        contract_no=contract.contract_no or "" if contract else "",
        customer_id=customer_id,
        customer_name=customer_name,
        biz_block=_default_biz_block_for_entrust(db, body.entrust_type or ""),
        source=source,
        applicant_type=applicant_type,
        applicant_id=applicant_id,
        applicant_name=applicant_name,
        applicant_phone=applicant_phone,
        requirement=body.requirement,
        sample_desc=body.sample_desc,
        plan_start_date=body.plan_start_date,
        plan_end_date=body.plan_end_date,
        priority=body.priority or "normal",
        amount=body.amount,
        remark=body.remark,
        status="submitted",
        handler_id=handler_id,
        handler_name=handler_name,
        create_by=applicant_id,
    )
    db.add(entrust)
    db.flush()
    sync_items(db, entrust, body.items)
    return entrust


def sync_items(db: Session, entrust: TaskEntrust, items) -> None:
    """整体替换委托明细（按 id 保留）。"""
    keep_ids = {i.id for i in items if getattr(i, "id", None)}
    for old in list(entrust.items):
        if old.id not in keep_ids:
            db.delete(old)
    existing = {i.id: i for i in entrust.items}
    order = 1
    for body in items:
        row = existing.get(body.id) if body.id else None
        if row is None:
            row = TaskEntrustItem(entrust_id=entrust.id)
            db.add(row)
            entrust.items.append(row)
        row.item_code = body.item_code or f"{order:02d}"
        row.name = body.name
        row.std = body.std
        row.qty = body.qty
        row.need_report = body.need_report
        row.report_type = body.report_type
        row.remark = body.remark
        order += 1
    db.flush()


def notify_biz_owner(db: Session, entrust: TaskEntrust, operator_id: int | None = None) -> int:
    """抄送业务负责人（受理后）。返回写入的通知条数。"""
    if not entrust.biz_owner_id:
        return 0
    return notify_svc.notify(
        db,
        [entrust.biz_owner_id],
        title=f"客户委托待执行：{entrust.entrust_no or entrust.title}",
        content=f"{entrust.customer_name} · {entrust.title}",
        biz_type="entrust",
        biz_id=entrust.id,
        link=f"/task/entrusts?id={entrust.id}",
        exclude_user_id=operator_id,
    )


def dispatch_to_task(
    db: Session,
    entrust: TaskEntrust,
    operator,
    body=None,
) -> Task:
    """受理后按委托单生成任务草稿（字典驱动路由，兼容客户型无合同委托，负责人不默认操作人）。"""
    from app.modules.settings import service as settings_svc

    contract = load_contract(db, entrust.contract_id)
    if not contract and not entrust.customer_id:
        raise BizException(R.TASK_ENTRUST_CONTRACT_INVALID)

    owner_id = getattr(body, "owner_id", None) if body else None
    dept_id = getattr(body, "dept_id", None) if body else None
    plan_finish = getattr(body, "plan_finish_date", None) if body else None

    em = entrust_default_map(db)
    ft_code = getattr(body, "final_task_type", "") if body else ""
    ft_code = ft_code or em.get(entrust.entrust_type or "", "")
    fmap = final_task_map(db)
    info = fmap.get(ft_code) or {}
    center_code = (getattr(body, "center", "") if body else "") or info.get("center") or ""
    cmap = center_map(db)
    c_info = cmap.get(center_code) or {}

    r_owner_id, r_owner_name, c_dept_id, c_dept_name = default_owner_for_center(
        db, center_code, explicit_owner_id=owner_id
    )
    if not owner_id:
        owner_id = r_owner_id
        owner_name = r_owner_name
    else:
        owner_name = (getattr(body, "owner_name", "") if body else "") or r_owner_name
    if not dept_id:
        dept_id = c_dept_id
        dept_name = c_dept_name
    else:
        from app.modules.admin.models import Dept

        d = db.get(Dept, dept_id)
        dept_name = (d.name if d and not d.deleted else "") or (getattr(body, "dept_name", "") if body else "")

    task_type = info.get("taskType") or TYPE_TASK_TYPE.get(entrust.entrust_type or "", "")
    biz_block = (
        (c_info.get("bizBlock") if center_code else "")
        or (info.get("bizBlock") if not center_code or info.get("center") == center_code else "")
        or entrust.biz_block
        or ""
    )
    # 若显式给了中心，承担板块跟随承担中心；否则用终任务类型推导板块
    if center_code and c_info.get("bizBlock"):
        biz_block = c_info["bizBlock"]

    task = Task(
        task_no=None,
        task_name=entrust.title,
        task_type=task_type,
        contract_id=contract.id if contract else None,
        contract_no=(contract.contract_no or "") if contract else "",
        customer_id=contract.customer_id if contract else entrust.customer_id,
        customer_name=contract.customer_name if contract else (entrust.customer_name or ""),
        biz_block=biz_block,
        dept_id=dept_id,
        dept_name=dept_name or "",
        owner_id=owner_id,
        owner_name=owner_name or "",
        executor_id=owner_id,
        executor_name=owner_name or "",
        entrust_id=entrust.id,
        route_source="auto",
        content=entrust.requirement or "",
        receiver=entrust.applicant_name,
        receiver_unit=entrust.customer_name,
        plan_start_date=entrust.plan_start_date,
        plan_finish_date=plan_finish or entrust.plan_end_date,
        status="draft",
        create_by=getattr(operator, "id", None),
    )
    db.add(task)
    db.flush()
    from app.modules.task import extension as ext

    task.role_group = info.get("roleGroup") or ext.role_group_of(task.task_type) or task.role_group or ""
    order = 1
    for item in entrust.items:
        if item.deleted:
            continue
        db.add(
            TaskItem(
                task_id=task.id,
                item_code=item.item_code or f"{order:02d}",
                name=item.name,
                std=item.std,
                qty=item.qty,
                need_report=item.need_report,
                entrust_item_id=item.id,
            )
        )
        order += 1
    db.flush()

    entrust.task_id = task.id
    entrust.task_no = task.task_no or ""
    if contract:
        from app.modules.opsitem import service as ops_svc

        ops_svc.close_items(
            db,
            "contract_to_dispatch",
            f"{contract.id}",
            resolution=f"已生成任务草稿（委托 {entrust.entrust_no or entrust.id}）",
            to_status="resolved",
        )
    if (
        settings_svc.flag(db, "ops.notify.task_assign", True)
        and owner_id
        and owner_id != getattr(operator, "id", None)
    ):
        notify_svc.notify(
            db,
            [owner_id],
            f"新任务待提交：{task.task_name}",
            f"客户 {task.customer_name or ''} 委托已生成任务草稿，请核对后提交立项审批。",
            biz_type="task",
            biz_id=task.id,
            link="/task/tasks",
            exclude_user_id=getattr(operator, "id", None),
        )
    return task


def split_dispatch(db: Session, entrust: TaskEntrust, operator, body) -> list[Task]:
    """跨中心拆单：单事务原子创建/复用各中心子任务，防重复幂等，不改委托既有状态枚举。

    - 委托状态要求 accepted（submitted 自动先受理）；已 dispatched 且非幂等重放直接拒绝。
    - `request_id` 相同直接返回首次生成的任务集合。
    - `deliverable_id` 在该委托下已有关联任务时幂等复用，不重复建任务。
    """
    from app.modules.project.models import Project
    from app.modules.task import extension as ext

    eid = entrust.id
    locked = db.scalar(select(TaskEntrust).where(TaskEntrust.id == eid).with_for_update())
    if not locked or locked.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    entrust = locked

    req_id = (body.request_id or "").strip()
    if req_id:
        existing = list(
            db.scalars(
                select(Task)
                .where(Task.entrust_id == eid, Task.route_request_id == req_id, Task.deleted == 0)
                .order_by(Task.id)
            ).all()
        )
        if existing:
            return existing

    if entrust.status == "submitted":
        transition(db, entrust, "accept")
    if entrust.status != "accepted":
        st_label = STATUS_CN.get(entrust.status, entrust.status)
        raise BizException(R.TASK_ENTRUST_INVALID_STATE, f"当前委托状态「{st_label}」不允许拆单分发")

    items = list(body.items or [])
    if not items:
        raise BizException(R.GENERIC_PARAM, "拆单至少需要一条中心子任务")

    contract = load_contract(db, entrust.contract_id)
    fmap = final_task_map(db)
    cmap = center_map(db)

    # 校验委托明细 ID 合法集合
    valid_item_ids = {it.id for it in entrust.items if not it.deleted}
    used_item_ids: set[int] = set()
    used_deliverables: set[int] = set()

    parent_task = None
    if body.create_parent:
        p_owner_id, p_owner_name, p_dept_id, p_dept_name = default_owner_for_center(
            db, "", explicit_owner_id=body.parent_owner_id
        )
        parent_task = Task(
            task_no=None,
            task_name=(body.parent_task_name or f"{entrust.title}（统筹父任务）")[:255],
            task_type="model" if not items else (fmap.get(items[0].final_task_type, {}).get("taskType") or "model"),
            contract_id=contract.id if contract else None,
            contract_no=(contract.contract_no or "") if contract else "",
            customer_id=entrust.customer_id,
            customer_name=entrust.customer_name or "",
            biz_block="",
            dept_id=p_dept_id,
            dept_name=p_dept_name,
            owner_id=p_owner_id or getattr(operator, "id", None),
            owner_name=p_owner_name or getattr(operator, "name", ""),
            executor_id=p_owner_id or getattr(operator, "id", None),
            executor_name=p_owner_name or getattr(operator, "name", ""),
            entrust_id=eid,
            route_source="manual",
            route_request_id=(req_id + ":P")[:64] if req_id else "",
            plan_start_date=entrust.plan_start_date,
            plan_finish_date=entrust.plan_end_date,
            content=entrust.requirement or "",
            status="draft",
            create_by=getattr(operator, "id", None),
        )
        db.add(parent_task)
        db.flush()
        parent_task.role_group = ext.role_group_of(parent_task.task_type)

    created: list[Task] = []
    for idx, spec in enumerate(items, start=1):
        ft = (spec.final_task_type or "").strip()
        if ft not in fmap:
            raise BizException(R.GENERIC_PARAM, f"第 {idx} 行终任务类型「{ft}」无效或未启用")
        info = fmap[ft]
        center = (spec.center or info.get("center") or "").strip()
        if not center:
            raise BizException(R.GENERIC_PARAM, f"第 {idx} 行（{info.get('label')}）未确定承担中心，请人工指定牵头中心")
        if center not in cmap:
            raise BizException(R.GENERIC_PARAM, f"第 {idx} 行承担中心「{center}」不存在或未启用")
        c_info = cmap[center]

        if spec.deliverable_id:
            if spec.deliverable_id in used_deliverables:
                raise BizException(R.GENERIC_PARAM, "同一次拆单中同一交付物不能重复分配给多张任务")
            used_deliverables.add(spec.deliverable_id)
            d_row = db.get(ContractDeliverable, spec.deliverable_id)
            if not d_row or d_row.deleted or (contract and d_row.contract_id != contract.id):
                raise BizException(R.GENERIC_PARAM, f"第 {idx} 行关联交付物不存在或不属于该合同")
            # 已有同交付物任务 → 幂等复用
            dup = db.scalar(
                select(Task).where(
                    Task.entrust_id == eid,
                    Task.deliverable_id == spec.deliverable_id,
                    Task.deleted == 0,
                )
            )
            if dup is not None:
                created.append(dup)
                continue

        dept_id = spec.dept_id or (c_info.get("deptIds")[0] if c_info.get("deptIds") else None)
        owner_id, owner_name, _, _ = default_owner_for_center(db, center, explicit_owner_id=spec.owner_id)
        dept_name = ""
        if dept_id:
            from app.modules.admin.models import Dept

            dd = db.get(Dept, dept_id)
            dept_name = dd.name if dd and not dd.deleted else ""
        exec_id = spec.executor_id or owner_id
        exec_name = ""
        if exec_id:
            from app.modules.auth.models import User

            eu = db.get(User, exec_id)
            exec_name = (eu.name or eu.username) if eu and not eu.deleted else ""
        if spec.project_id:
            pr = db.get(Project, spec.project_id)
            if not pr or pr.deleted:
                raise BizException(R.GENERIC_PARAM, f"第 {idx} 行所属项目不存在")

        t_name = (spec.task_name or "").strip() or f"{entrust.title} · {c_info.get('label') or center}"
        task = Task(
            task_no=None,
            task_name=t_name[:255],
            task_type=info.get("taskType") or "",
            contract_id=contract.id if contract else None,
            contract_no=(contract.contract_no or "") if contract else "",
            customer_id=entrust.customer_id if not contract else contract.customer_id,
            customer_name=entrust.customer_name if not contract else (contract.customer_name or ""),
            biz_block=c_info.get("bizBlock") or info.get("bizBlock") or "",
            dept_id=dept_id,
            dept_name=dept_name,
            owner_id=owner_id,
            owner_name=owner_name,
            executor_id=exec_id,
            executor_name=exec_name,
            parent_task_id=parent_task.id if parent_task else None,
            project_id=spec.project_id,
            deliverable_id=spec.deliverable_id,
            entrust_id=eid,
            route_source="auto" if not spec.center else "manual",
            route_request_id=req_id,
            content=entrust.requirement or "",
            receiver=entrust.applicant_name,
            receiver_unit=entrust.customer_name,
            plan_start_date=spec.plan_start_date or entrust.plan_start_date,
            plan_finish_date=spec.plan_finish_date or entrust.plan_end_date,
            duration_hours=spec.duration_hours or 8.0,
            status="draft",
            create_by=getattr(operator, "id", None),
        )
        db.add(task)
        db.flush()
        task.role_group = info.get("roleGroup") or ext.role_group_of(task.task_type)

        # 分配委托明细：显式 item_ids 优先，否则分配尚未分配的明细
        if spec.item_ids:
            chosen = [iid for iid in spec.item_ids if iid in valid_item_ids and iid not in used_item_ids]
        else:
            chosen = sorted(valid_item_ids - used_item_ids)
        used_item_ids.update(chosen)
        item_map = {it.id: it for it in entrust.items}
        order = 1
        for iid in chosen:
            src = item_map[iid]
            db.add(
                TaskItem(
                    task_id=task.id,
                    item_code=src.item_code or f"{order:02d}",
                    name=src.name,
                    std=src.std,
                    qty=src.qty,
                    need_report=src.need_report,
                    entrust_item_id=src.id,
                )
            )
            order += 1
        db.flush()
        created.append(task)

    entrust.task_id = created[0].id
    entrust.task_no = created[0].task_no or ""
    if not body.partial and entrust.status == "accepted":
        transition(db, entrust, "dispatch")
        entrust.task_id = created[0].id
        entrust.task_no = created[0].task_no or ""

    recipient_ids = {uid for t in created for uid in (t.owner_id, t.executor_id) if uid}
    if recipient_ids:
        notify_svc.notify(
            db,
            list(recipient_ids),
            f"任务已分配：{entrust.title}",
            f"委托 {entrust.entrust_no or entrust.id} 已拆分生成 {len(created)} 项中心任务，请核对任务要求并提交立项。",
            biz_type="entrust",
            biz_id=entrust.id,
            link="/task/tasks",
            exclude_user_id=getattr(operator, "id", None),
        )
    if contract:
        from app.modules.opsitem import service as ops_svc

        ops_svc.close_items(
            db, "contract_to_dispatch", f"{contract.id}",
            resolution=f"已拆单生成 {len(created)} 项任务", to_status="resolved",
        )
    return created


def close_by_task(db: Session, task_id: int) -> None:
    """任务完成后自动关闭来源委托（仅当该委托下所有未软删任务均已完成/结算/停止时才关闭，幂等）。"""
    t = db.get(Task, task_id)
    entrust_id = getattr(t, "entrust_id", None) if t else None
    q = select(TaskEntrust).where(TaskEntrust.deleted == 0)
    if entrust_id:
        q = q.where(or_(TaskEntrust.id == entrust_id, TaskEntrust.task_id == task_id))
    else:
        q = q.where(TaskEntrust.task_id == task_id)
    ents = list(db.scalars(q.limit(5)).all())
    for entrust in ents:
        if entrust.status != "dispatched":
            continue
        child_q = select(func.count()).select_from(Task).where(
            Task.deleted == 0,
            Task.status.not_in(("finished", "settled", "stopped")),
        )
        if entrust_id:
            child_q = child_q.where(or_(Task.entrust_id == entrust.id, Task.id == entrust.task_id))
        else:
            child_q = child_q.where(Task.id == task_id)
        open_cnt = db.scalar(child_q) or 0
        # 当前任务若已处于完成/停止状态，不阻止关闭；其它未完成子任务会阻止
        self_open = bool(t and t.status not in ("finished", "settled", "stopped"))
        if open_cnt <= (1 if self_open else 0):
            entrust.status = "closed"
            entrust.version += 1
            entrust.update_time = datetime.now()
    db.flush()
