"""物料排程预留、库存可用量统一口径与物料申领单闭环（G-04）。

核心口径：
1. 库存物理账仍只有 `ast_ledger`（`item_stock` = 入库累计 − 出库累计）一本账，绝不另建库存账。
2. **可用量 = 在库结存 − 其它已发布方案有效物料预留**（`ast_stock_reservation` `status='reserved'`）。
3. 物料申领单 `ast_material_req` 走「草稿 → 提交审批（无流程定义时直通待出库）→ 生成出库单 →
   库房确认出库（写 `ast_ledger`）→ 回写已发数量并核销对应预留」闭环，绝不出现「提交申领就扣库存」。
4. 确认出库后必须同步释放/核销预留 —— 库存已减少，若预留不释放，`可用量 = 在库 − 预留` 会把同一批物料扣两次。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import notify as notify_svc
from app.common import recycle
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.asset.models import (
    Item,
    MaterialReq,
    MaterialReqItem,
    StockReservation,
    Warehouse,
)
from app.modules.asset.service import item_stock, load_item
from app.modules.auth.models import User
from app.modules.opsitem import service as ops_svc
from app.modules.opsitem.models import OpsActionItem
from app.modules.production.models import ProdSchedule
from app.modules.task.models import Task
from app.services.numbering import next_no

REQ_STATUSES = (
    "draft", "approving", "approved", "partial_issued", "issued", "rejected", "cancelled",
)
REQ_STATUS_CN = {
    "draft": "草稿",
    "approving": "审批中",
    "approved": "待出库",
    "partial_issued": "部分出库",
    "issued": "已出库完成",
    "rejected": "已驳回",
    "cancelled": "已取消",
}


def _t(v: datetime | date | None) -> str:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, date):
        return v.isoformat()
    return ""


def _f(v: Any) -> float:
    return float(v or 0)


# ---------------- 预留与可用量 ----------------


def reserved_qty(db: Session, item_id: int, exclude_plan_id: int | None = None) -> float:
    stmt = select(func.coalesce(func.sum(StockReservation.qty), 0)).where(
        StockReservation.item_id == item_id,
        StockReservation.status == "reserved",
        StockReservation.deleted == 0,
    )
    if exclude_plan_id:
        stmt = stmt.where(StockReservation.plan_id != exclude_plan_id)
    return _f(db.scalar(stmt))


def available_stock(db: Session, item_id: int, exclude_plan_id: int | None = None) -> float:
    """统一物料可用量口径 = 在库结存 − 其它已发布方案有效预留。"""
    return item_stock(db, item_id) - reserved_qty(db, item_id, exclude_plan_id=exclude_plan_id)


def sync_plan_reservations(db: Session, plan_id: int, release_missing: bool = True) -> int:
    """按方案内非冲突物料排程行刷新预留账（同事务，幂等更新已有行）。"""
    rows = list(
        db.scalars(
            select(ProdSchedule).where(
                ProdSchedule.plan_id == plan_id,
                ProdSchedule.deleted == 0,
                ProdSchedule.resource_type == "material",
                ProdSchedule.status.not_in(("conflict", "cancelled")),
            )
        ).all()
    )
    totals: dict[tuple[int, int], float] = {}
    meta: dict[tuple[int, int], tuple[str, str]] = {}
    for r in rows:
        if r.resource_id is None:
            continue
        key = (int(r.resource_id), int(r.task_id or 0))
        totals[key] = totals.get(key, 0.0) + _f(r.quantity)
        meta[key] = (r.resource_code or "", r.resource_name or "")

    existing = {
        (int(x.item_id), int(x.task_id)): x
        for x in db.scalars(
            select(StockReservation).where(StockReservation.plan_id == plan_id)
        ).all()
    }
    count = 0
    for key, qty in totals.items():
        item_id, task_id = key
        row = existing.get(key)
        if row is None:
            row = StockReservation(plan_id=plan_id, item_id=item_id, task_id=task_id, create_by=0)
            db.add(row)
        row.qty = qty
        row.status = "reserved" if qty > 0 else "released"
        row.item_code, row.item_name = meta[key]
        row.update_time = datetime.now()
        count += 1
    if release_missing:
        for key, row in existing.items():
            if key not in totals and row.status == "reserved":
                row.status = "released"
                row.update_time = datetime.now()
    db.flush()
    return count


def release_plan_reservations(db: Session, plan_id: int) -> int:
    rows = list(
        db.scalars(
            select(StockReservation).where(
                StockReservation.plan_id == plan_id,
                StockReservation.status == "reserved",
            )
        ).all()
    )
    for r in rows:
        r.status = "released"
        r.update_time = datetime.now()
    db.flush()
    return len(rows)


def release_task_reservations(db: Session, task_id: int) -> int:
    rows = list(
        db.scalars(
            select(StockReservation).where(
                StockReservation.task_id == task_id,
                StockReservation.status == "reserved",
            )
        ).all()
    )
    for r in rows:
        r.status = "released"
        r.update_time = datetime.now()
    db.flush()
    return len(rows)


# ---------------- 缺料事项联动 ----------------


def record_material_shortage(
    db: Session,
    task: Task,
    item: Item | None,
    need_qty: float,
    available_qty: float,
) -> None:
    """排程/齐套发现缺料时建立幂等缺料事项（同任务同物料只一条活跃事项）。"""
    short = max(need_qty - available_qty, 0.0)
    item_id = item.id if item else 0
    owner_id = task.executor_id or task.owner_id
    u = db.get(User, owner_id) if owner_id else None
    ops_svc.ensure_item(
        db,
        item_type="material_shortage",
        dedupe_key=f"task:{task.id}:item:{item_id}",
        title=f"物料缺料提醒：{item.name if item else '未命名物料'}（缺口 {short:g}）",
        content=(
            f"任务 {task.task_no or task.id}（{task.task_name}）需物料 "
            f"{item.name if item else ''} {need_qty:g}，当前可用 {max(available_qty, 0):g}，"
            f"缺口 {short:g}{item.unit if item else ''}。请及时办理申领或转采购申请。"
        ),
        biz_type="material_shortage",
        biz_id=item_id,
        biz_no=task.task_no or "",
        priority="high" if short > need_qty * 0.5 else "normal",
        assignee_id=owner_id,
        assignee_name=(u.name or u.username) if u else (task.owner_name or ""),
        link="/asset/material-reqs",
        quantity=short,
        notify=True,
    )


def _reconcile_shortage_items_for_item(db: Session, item_id: int) -> None:
    """补料/入库或发料后复核缺料事项：当前可用量已能覆盖缺口则自动标「已解决待确认」并通知。"""
    rows = list(
        db.scalars(
            select(OpsActionItem).where(
                OpsActionItem.item_type == "material_shortage",
                OpsActionItem.biz_id == item_id,
                OpsActionItem.status.in_(("open", "processing")),
                OpsActionItem.deleted == 0,
            )
        ).all()
    )
    if not rows:
        return
    avail = available_stock(db, item_id)
    now = datetime.now()
    for r in rows:
        gap = _f(r.quantity)
        if avail + 0.0001 >= max(gap, 0):
            r.status = "resolved"
            r.resolved_at = now
            r.resolution = f"库存补足复核通过（当前可用 {avail:g} ≥ 缺口 {gap:g}），待确认领料"
            r.update_time = now
            if r.assignee_id:
                notify_svc.notify(
                    db,
                    [r.assignee_id],
                    f"缺料已补足，请办理领料：{r.title}",
                    f"物料可用量已恢复至 {avail:g}，请确认申领并发料。",
                    biz_type="ops_item",
                    biz_id=r.id,
                    link=r.link or "/ops-items",
                )
    db.flush()


# ---------------- 申领单业务 ----------------


def req_item_out(it: MaterialReqItem) -> dict[str, Any]:
    return {
        "id": it.id,
        "itemId": it.item_id,
        "itemCode": it.item_code or "",
        "itemName": it.item_name or "",
        "spec": it.spec or "",
        "unit": it.unit or "",
        "reqQty": _f(it.req_qty),
        "issuedQty": _f(it.issued_qty),
        "purpose": it.purpose or "",
    }


def req_out(db: Session, r: MaterialReq, with_items: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": r.id,
        "reqNo": r.req_no or "",
        "taskId": r.task_id,
        "taskNo": r.task_no or "",
        "projectId": r.project_id,
        "projectNo": r.project_no or "",
        "planId": r.plan_id,
        "center": r.center or "",
        "applicantId": r.applicant_id,
        "applicantName": r.applicant_name or "",
        "deptId": r.dept_id,
        "deptName": r.dept_name or "",
        "warehouseId": r.warehouse_id,
        "warehouseName": r.warehouse_name or "",
        "warehouse": r.warehouse or "",
        "sourceType": r.source_type or "",
        "sourceId": r.source_id,
        "status": r.status,
        "statusText": REQ_STATUS_CN.get(r.status, r.status),
        "flowInstanceId": r.flow_instance_id,
        "remark": r.remark or "",
        "version": r.version or 0,
        "createTime": _t(r.create_time),
        "updateTime": _t(r.update_time),
    }
    if with_items:
        items = list(
            db.scalars(
                select(MaterialReqItem).where(
                    MaterialReqItem.req_id == r.id, MaterialReqItem.deleted == 0
                )
            ).all()
        )
        data["items"] = [req_item_out(it) for it in items]
    return data


def load_req(db: Session, rid: int, lock: bool = False) -> MaterialReq:
    stmt = select(MaterialReq).where(MaterialReq.id == rid, MaterialReq.deleted == 0)
    if lock:
        stmt = stmt.with_for_update()
    r = db.scalar(stmt)
    if not r:
        raise BizException(R.GENERIC_NOT_FOUND, "物料申领单不存在")
    return r


def _replace_req_items(db: Session, req: MaterialReq, items_in: list[Any]) -> None:
    if not items_in:
        raise BizException(R.GENERIC_PARAM, "申领单至少需要一行物料明细")
    existing = {
        it.id: it
        for it in db.scalars(
            select(MaterialReqItem).where(MaterialReqItem.req_id == req.id, MaterialReqItem.deleted == 0)
        ).all()
    }
    keep = {x.id for x in items_in if getattr(x, "id", None)}
    for iid, row in existing.items():
        if iid not in keep:
            if _f(row.issued_qty) > 0:
                raise BizException(R.GENERIC_PARAM, "已有出库记录的行不能删除，可调整数量")
            recycle.soft_delete(db, MaterialReqItem, row, module="asset", resource="MaterialReqItem")
    seen_items: set[int] = set()
    for body in items_in:
        iid = int(body.item_id)
        if iid in seen_items:
            raise BizException(R.GENERIC_PARAM, "同一申领单中同一物料请合并为一行填写")
        seen_items.add(iid)
        qty = _f(body.req_qty)
        if qty <= 0:
            raise BizException(R.GENERIC_PARAM, "申领数量必须大于 0")
        _, code, name, unit, _ = load_item(db, iid)
        row = existing.get(body.id) if getattr(body, "id", None) else None
        if row is None:
            row = MaterialReqItem(req_id=req.id, item_id=iid)
            db.add(row)
        row.item_code = code
        row.item_name = name
        row.spec = getattr(db.get(Item, iid), "spec", "") or ""
        row.unit = unit or body.unit or ""
        row.req_qty = qty
        if _f(row.issued_qty) > qty:
            raise BizException(R.GENERIC_PARAM, "申领数量不能小于已出库数量")
        row.purpose = body.purpose or ""
    db.flush()


def create_material_req(db: Session, body, user: User) -> MaterialReq:
    r = MaterialReq(
        req_no="",
        status="draft",
        create_by=user.id,
        update_by=user.id,
    )
    r.req_no = next_no(db, "material_req")
    r.task_id = body.task_id
    if body.task_id:
        t = db.get(Task, body.task_id)
        if not t or t.deleted:
            raise BizException(R.GENERIC_PARAM, "关联任务不存在")
        r.task_no = t.task_no or ""
        r.project_id = r.project_id or t.project_id
        r.center = body.center or r.center
    r.project_id = body.project_id if body.project_id is not None else r.project_id
    r.plan_id = body.plan_id
    r.center = body.center or r.center
    r.applicant_id = body.applicant_id or user.id
    r.applicant_name = body.applicant_name or user.name or user.username
    r.dept_id = body.dept_id or user.dept_id
    r.dept_name = body.dept_name or user.dept_name or ""
    r.warehouse_id = body.warehouse_id
    r.warehouse_name = body.warehouse_name or ""
    r.warehouse = body.warehouse or ""
    if r.warehouse_id and not r.warehouse_name:
        w = db.get(Warehouse, r.warehouse_id)
        if w:
            r.warehouse_name = w.name
    r.source_type = body.source_type or "manual"
    r.source_id = body.source_id
    r.remark = body.remark or ""
    db.add(r)
    db.flush()
    _replace_req_items(db, r, body.items)
    return r


def update_material_req(db: Session, r: MaterialReq, body, user: User) -> MaterialReq:
    if r.status not in ("draft", "rejected"):
        raise BizException(R.GENERIC_PARAM, f"状态「{REQ_STATUS_CN.get(r.status, r.status)}」不允许编辑")
    if body.version is not None and body.version != r.version:
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK)
    if body.task_id is not None:
        r.task_id = body.task_id
        t = db.get(Task, body.task_id)
        if not t or t.deleted:
            raise BizException(R.GENERIC_PARAM, "关联任务不存在")
        r.task_no = t.task_no or ""
    r.plan_id = body.plan_id
    r.center = body.center or r.center
    if body.warehouse_id is not None:
        r.warehouse_id = body.warehouse_id
        w = db.get(Warehouse, body.warehouse_id) if body.warehouse_id else None
        r.warehouse_name = w.name if w else r.warehouse_name
    r.remark = body.remark or ""
    r.update_by = user.id
    r.update_time = datetime.now()
    _replace_req_items(db, r, body.items)
    return r


def material_req_pass_through(db: Session, row, initiator=None) -> None:
    row.status = "approved"
    row.version = (row.version or 0) + 1
    row.update_time = datetime.now()
    db.flush()


def _on_req_approved(event) -> None:
    if event.biz_type != "material_req":
        return
    db: Session = event.db
    r = db.get(MaterialReq, event.biz_id)
    if not r or r.deleted or r.status != "approving":
        return
    r.status = "approved"
    r.flow_instance_id = event.instance_id
    r.update_time = datetime.now()
    db.flush()
    _notify_req_ready(db, r)


def _on_req_rejected(event) -> None:
    if event.biz_type != "material_req":
        return
    db: Session = event.db
    r = db.get(MaterialReq, event.biz_id)
    if not r or r.deleted or r.status != "approving":
        return
    r.status = "rejected"
    r.flow_instance_id = event.instance_id
    r.update_time = datetime.now()
    db.flush()


def _notify_req_ready(db: Session, r: MaterialReq) -> None:
    if r.applicant_id:
        notify_svc.notify(
            db,
            [r.applicant_id],
            f"申领单已批准可出库：{r.req_no}",
            f"您的物料申领单 {r.req_no} 已进入待出库状态，可生成出库单到库房领料。",
            biz_type="material_req",
            biz_id=r.id,
            link="/asset/material-reqs",
        )
    # 关闭对应的「待申领/缺料提醒」提示类事项中属于该任务的申请提醒（缺料事项在真实发料出库后再闭环）
    if r.task_id:
        ops_svc.close_items(
            db, "material_apply", f"task:{r.task_id}", resolution=f"已提交申领单 {r.req_no}", to_status="resolved"
        )


def submit_material_req(db: Session, r: MaterialReq, user: User) -> MaterialReq:
    from app.modules.approval import registry
    from app.modules.approval import service as approval_svc

    if r.status not in ("draft", "rejected"):
        raise BizException(R.GENERIC_PARAM, "仅草稿或已驳回申领单可提交")
    items = list(
        db.scalars(
            select(MaterialReqItem).where(MaterialReqItem.req_id == r.id, MaterialReqItem.deleted == 0)
        ).all()
    )
    if not items:
        raise BizException(R.GENERIC_PARAM, "申领明细不能为空")
    decision = registry.decide_submission(db, "material_req")
    if decision["mode"] == "blocked":
        raise BizException(R.GENERIC_PARAM, "物料申领审批开关已开启但未配置启用的流程定义，请先配置流程或关闭开关")
    if decision["mode"] == "pass_through":
        material_req_pass_through(db, r, user)
        _notify_req_ready(db, r)
        return r

    definition = decision["definition"]
    r.status = "approving"
    r.version = (r.version or 0) + 1
    r.update_time = datetime.now()
    db.flush()
    inst = approval_svc.start(
        db,
        biz_type="material_req",
        biz_id=r.id,
        definition_code=definition.code,
        title=f"{r.req_no} 物料申领",
        initiator=user,
        form_snapshot={"reqNo": r.req_no, "taskNo": r.task_no, "itemCount": len(items)},
        variables={"item_count": len(items)},
    )
    r.flow_instance_id = inst.id
    db.flush()
    return r


def register_material_req_flow_handlers() -> None:
    from app.common.events import ApprovalCompleted, ApprovalRejected, subscribe

    subscribe(ApprovalCompleted, _on_req_approved)
    subscribe(ApprovalRejected, _on_req_rejected)


# ---------------- 生成出库单 & 出库确认回写（与 procurement 交互走 service） ----------------


def create_outbound_for_req(db: Session, r: MaterialReq, user: User):
    from app.modules.procurement.models import StockOrder, StockOrderItem

    if r.status not in ("approved", "partial_issued"):
        raise BizException(R.GENERIC_PARAM, "仅待出库或部分出库状态的申领单可生成出库单")
    # 幂等：已有同来源未确认出库单直接返回既有单据，避免重复生成
    open_orders = list(
        db.scalars(
            select(StockOrder).where(
                StockOrder.source_type == "material_req",
                StockOrder.source_id == r.id,
                StockOrder.order_type == "out",
                StockOrder.deleted == 0,
                StockOrder.status == "registered",
            )
        ).all()
    )
    if open_orders:
        return open_orders[0], False

    items = list(
        db.scalars(
            select(MaterialReqItem).where(MaterialReqItem.req_id == r.id, MaterialReqItem.deleted == 0)
        ).all()
    )
    remain = [(it, _f(it.req_qty) - _f(it.issued_qty)) for it in items if _f(it.req_qty) - _f(it.issued_qty) > 0.0001]
    if not remain:
        raise BizException(R.GENERIC_PARAM, "申领单已全部发料完成")

    order = StockOrder(
        order_no=next_no(db, "stock_out"),
        order_type="out",
        contract_id=None,
        contract_no="",
        contract_name="",
        warehouse=r.warehouse or "",
        warehouse_id=r.warehouse_id,
        warehouse_name=r.warehouse_name or "",
        handler_id=r.applicant_id or user.id,
        handler_name=r.applicant_name or "",
        order_date=datetime.now(),
        remark=f"物料申领单 {r.req_no} 领料出库（任务 {r.task_no or '-'}）",
        status="registered",
        source_type="material_req",
        source_id=r.id,
        create_by=user.id,
        update_by=user.id,
    )
    db.add(order)
    db.flush()
    for it, qty in remain:
        db.add(
            StockOrderItem(
                order_id=order.id,
                item_id=it.item_id,
                item_code=it.item_code,
                item_name=it.item_name,
                spec=it.spec,
                unit=it.unit,
                quantity=round(qty, 2),
                price=None,
                remark=it.purpose or "",
            )
        )
    db.flush()
    return order, True


def on_stock_out_confirmed(db: Session, order) -> None:
    """采购/通用出库单确认写 ast_ledger 后调用（同事务）：回写申领与核销预留（防双扣）。"""
    if order.source_type == "material_req" and order.source_id:
        r = db.get(MaterialReq, order.source_id, with_for_update=True)
        if r and not r.deleted:
            from app.modules.procurement.models import StockOrderItem

            order_items = list(
                db.scalars(
                    select(StockOrderItem).where(StockOrderItem.order_id == order.id, StockOrderItem.deleted == 0)
                ).all()
            )
            req_items = list(
                db.scalars(
                    select(MaterialReqItem).where(
                        MaterialReqItem.req_id == r.id, MaterialReqItem.deleted == 0
                    )
                ).all()
            )
            # 同一申领单已有其它确认出库单数量 + 本单数量 ≤ 申领量（本单尚未计入 issued_qty）
            used_by_item: dict[int, float] = {}
            for oi in order_items:
                qty = _f(oi.quantity)
                matched = None
                if oi.item_id:
                    matched = next((x for x in req_items if x.item_id == oi.item_id), None)
                if matched is None:
                    matched = next(
                        (x for x in req_items if x.item_name == oi.item_name and (x.spec or "") == (oi.spec or "")),
                        None,
                    )
                if matched is None:
                    raise BizException(R.GENERIC_PARAM, f"出库明细「{oi.item_name}」不在申领单 {r.req_no} 内，不能确认")
                used_by_item[matched.id] = used_by_item.get(matched.id, 0.0) + qty

            for it in req_items:
                add_q = used_by_item.get(it.id, 0.0)
                if add_q <= 0:
                    continue
                remain = _f(it.req_qty) - _f(it.issued_qty)
                if add_q > remain + 0.0001:
                    raise BizException(
                        R.GENERIC_PARAM,
                        f"出库数量超过申领剩余量：{it.item_name} 剩余可发 {max(remain, 0):g}，本次出库 {add_q:g}",
                    )
                it.issued_qty = round(_f(it.issued_qty) + add_q, 4)
            r.version = (r.version or 0) + 1
            all_done = all(_f(it.issued_qty) >= _f(it.req_qty) - 0.0001 for it in req_items)
            r.status = "issued" if all_done else "partial_issued"
            r.update_time = datetime.now()
            db.flush()

            # 核销预留：按任务已预留行冲减本次出库数量（预留随货出库释放，杜绝双扣）
            if r.task_id:
                task_res = list(
                    db.scalars(
                        select(StockReservation).where(
                            StockReservation.task_id == r.task_id,
                            StockReservation.status == "reserved",
                        ).with_for_update()
                    ).all()
                )
                res_by_item: dict[int, list[StockReservation]] = {}
                for tr in task_res:
                    res_by_item.setdefault(int(tr.item_id), []).append(tr)
                for it in req_items:
                    rem_issue = used_by_item.get(it.id, 0.0)
                    for tr in res_by_item.get(it.item_id, []):
                        if rem_issue <= 0:
                            break
                        consume = min(_f(tr.qty), rem_issue)
                        tr.qty = max(_f(tr.qty) - consume, 0.0)
                        rem_issue -= consume
                        if _f(tr.qty) <= 0.0001:
                            tr.status = "issued"
                            tr.qty = 0
            db.flush()

            if all_done:
                if r.applicant_id:
                    notify_svc.notify(
                        db,
                        [r.applicant_id],
                        f"物料已发料出库完成：{r.req_no}",
                        f"申领单 {r.req_no} 已全部出库完成，请到库房领取使用。",
                        biz_type="material_req",
                        biz_id=r.id,
                        link="/asset/material-reqs",
                    )
            # 按物料关闭/复核对应缺料事项（物料齐料复核 + 关闭已领料缺口）
            for it in req_items:
                gap_remaining = max(_f(it.req_qty) - _f(it.issued_qty), 0.0)
                if gap_remaining <= 0.0001:
                    _close_shortage_for_task_item(db, r.task_id, it.item_id, resolution=f"申领单 {r.req_no} 已全部发料")
                else:
                    _reconcile_shortage_items_for_item(db, it.item_id)
            return

    # 通用出库（非申领来源）：若关联任务释放预留由下方入口处理
    _reconcile_items_in_order(db, order, outbound=True)


def _close_shortage_for_task_item(db: Session, task_id: int | None, item_id: int, resolution: str) -> None:
    if not task_id:
        return
    rows = list(
        db.scalars(
            select(OpsActionItem).where(
                OpsActionItem.item_type == "material_shortage",
                OpsActionItem.dedupe_key == f"task:{task_id}:item:{item_id}",
                OpsActionItem.status.in_(("open", "processing")),
                OpsActionItem.deleted == 0,
            )
        ).all()
    )
    now = datetime.now()
    for r in rows:
        r.status = "resolved"
        r.resolved_at = now
        r.resolution = resolution[:1000]
        r.update_time = now
    db.flush()


def _reconcile_items_in_order(db: Session, order, outbound: bool) -> None:
    from app.modules.procurement.models import StockOrderItem

    item_ids = [
        iid
        for (iid,) in db.execute(
            select(StockOrderItem.item_id).where(
                StockOrderItem.order_id == order.id, StockOrderItem.deleted == 0, StockOrderItem.item_id.is_not(None)
            )
        ).all()
        if iid
    ]
    for iid in set(item_ids):
        _reconcile_shortage_items_for_item(db, int(iid))


def on_stock_in_confirmed(db: Session, order) -> None:
    """入库确认写库存账后调用（同事务）：触发相关物料缺料复核（E15 补料反馈闭环）。"""
    _reconcile_items_in_order(db, order, outbound=False)
