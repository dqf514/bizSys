"""采购服务：状态机约束 + 审批事件订阅 + 关联档案装载。"""

import json
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.events import ApprovalCompleted, ApprovalRejected, ApprovalWithdrawn, subscribe
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.procurement.models import (
    PurchaseContract,
    PurchaseRequest,
    StockOrder,
    StockOrderItem,
    TenderBid,
    TenderProject,
)
from app.services.numbering import next_no

EDITABLE = ("draft", "rejected")


def check_editable(status: str) -> None:
    if status == "approving":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "审批中单据禁止编辑")
    if status not in EDITABLE:
        raise BizException(R.PROCUREMENT_INVALID_STATE, f"状态「{status}」不允许编辑")


def request_snapshot(r: PurchaseRequest) -> dict:
    return {
        "requestNo": r.request_no or "",
        "title": r.title,
        "taskId": r.task_id,
        "taskNo": r.task_no,
        "taskName": r.task_name,
        "purchaseMethod": r.purchase_method,
        "budgetAmount": float(r.budget_amount) if r.budget_amount is not None else None,
        "expectDate": r.expect_date.strftime("%Y-%m-%d") if r.expect_date else "",
        "status": r.status,
        "items": [
            {
                "itemName": i.item_name,
                "spec": i.spec,
                "unit": i.unit,
                "quantity": float(i.quantity),
                "estimatePrice": float(i.estimate_price) if i.estimate_price is not None else None,
            }
            for i in (r.items or [])
            if not i.deleted
        ],
    }


def contract_snapshot(c: PurchaseContract) -> dict:
    return {
        "contractNo": c.contract_no or "",
        "name": c.name,
        "requestId": c.request_id,
        "requestNo": c.request_no,
        "supplierId": c.supplier_id,
        "supplierName": c.supplier_name,
        "amount": float(c.amount) if c.amount is not None else None,
        "status": c.status,
        "handlerName": c.handler_name,
    }


def form_snapshot(obj) -> dict:
    snap = request_snapshot(obj) if isinstance(obj, PurchaseRequest) else contract_snapshot(obj)
    return json.loads(json.dumps(snap, ensure_ascii=False, default=str))


def load_task(db: Session, task_id: int) -> tuple[str, str]:
    from app.modules.task.models import Task

    row = db.execute(select(Task.task_no, Task.task_name).where(Task.id == task_id, Task.deleted == 0)).first()
    if not row:
        raise BizException(R.GENERIC_NOT_FOUND, "关联任务不存在")
    return row[0], row[1]


def load_supplier_name(db: Session, supplier_id: int) -> str:
    """供应商必须是启用的 supplier/both 往来单位。"""
    from app.modules.crm.models import Customer

    row = db.execute(
        select(Customer.name, Customer.partner_type, Customer.status).where(
            Customer.id == supplier_id, Customer.deleted == 0
        )
    ).first()
    if not row or row[1] not in ("supplier", "both") or row[2] != "enabled":
        raise BizException(R.PROCUREMENT_SUPPLIER_INVALID)
    return row[0]


def _handle_completed(event: ApprovalCompleted) -> None:
    if event.biz_type not in ("purchase_request", "purchase_contract", "tender_award"):
        return
    db: Session = event.db
    if event.biz_type == "tender_award":
        _award_completed(db, event.biz_id, event.instance_id)
        return
    model = PurchaseRequest if event.biz_type == "purchase_request" else PurchaseContract
    obj = db.get(model, event.biz_id)
    if not obj or obj.deleted or obj.status != "approving":
        return
    obj.status = "approved"
    obj.flow_instance_id = event.instance_id
    obj.update_time = datetime.now()


def _handle_rejected(event: ApprovalRejected) -> None:
    if event.biz_type not in ("purchase_request", "purchase_contract", "tender_award"):
        return
    db: Session = event.db
    if event.biz_type == "tender_award":
        # 定标被驳回 → 回到评标中，可重新选择投标再提交
        t = db.get(TenderProject, event.biz_id)
        if t and not t.deleted and t.status == "awarding":
            t.status = "evaluating"
            t.award_bid_id = None
            t.flow_instance_id = event.instance_id
            t.update_time = datetime.now()
        return
    model = PurchaseRequest if event.biz_type == "purchase_request" else PurchaseContract
    obj = db.get(model, event.biz_id)
    if not obj or obj.deleted or obj.status != "approving":
        return
    obj.status = "rejected"
    obj.flow_instance_id = event.instance_id
    obj.update_time = datetime.now()


def _handle_withdrawn(event: ApprovalWithdrawn) -> None:
    """撤回后回写 draft（可编辑/可再提交），避免单据卡在 approving。"""
    if event.biz_type not in ("purchase_request", "purchase_contract", "tender_award"):
        return
    db: Session = event.db
    if event.biz_type == "tender_award":
        t = db.get(TenderProject, event.biz_id)
        if t and not t.deleted and t.status == "awarding":
            t.status = "evaluating"
            t.award_bid_id = None
            t.flow_instance_id = event.instance_id
            t.update_time = datetime.now()
        return
    model = PurchaseRequest if event.biz_type == "purchase_request" else PurchaseContract
    obj = db.get(model, event.biz_id)
    if not obj or obj.deleted or obj.status != "approving":
        return
    obj.status = "draft"
    obj.flow_instance_id = event.instance_id
    obj.update_time = datetime.now()


def _award_completed(db: Session, tender_id: int, instance_id: int) -> None:
    """定标审批通过：awarding → awarded，中标投标/单位/金额落库（门户公示口径）。"""
    t = db.get(TenderProject, tender_id)
    if not t or t.deleted or t.status != "awarding" or not t.award_bid_id:
        return
    bid = db.get(TenderBid, t.award_bid_id)
    if not bid or bid.deleted:
        return
    t.status = "awarded"
    t.winner_bid_id = bid.id
    t.winner_name = bid.company_name
    t.winner_amount = bid.price
    t.award_bid_id = None
    t.flow_instance_id = instance_id
    t.update_time = datetime.now()


def tender_snapshot(t: TenderProject, bid: TenderBid | None) -> dict:
    return json.loads(json.dumps({
        "tenderNo": t.tender_no or "",
        "name": t.name,
        "tenderMethod": t.tender_method,
        "budgetAmount": float(t.budget_amount) if t.budget_amount is not None else None,
        "winnerBidId": bid.id if bid else None,
        "winnerName": bid.company_name if bid else "",
        "winnerAmount": float(bid.price) if bid else None,
        "status": t.status,
    }, ensure_ascii=False, default=str))


def register_flow_handlers() -> None:
    """F5：审批处理器注册入口，由 ``app.modules.approval.wiring.install()`` 显式装配。

    不再在模块 import 时自动订阅 —— 漏一个 import 就会让单据永久卡在 approving。
    """
    subscribe(ApprovalCompleted, _handle_completed)
    subscribe(ApprovalRejected, _handle_rejected)
    subscribe(ApprovalWithdrawn, _handle_withdrawn)



# ---------------- 样品出入库（统一走 StockOrder 登记→确认流程） ----------------

SOURCE_SAMPLE = "sample"


def pending_sample_stock_map(db: Session, sample_ids: list[int]) -> dict[int, "StockOrder"]:
    """sample_id -> 最新一张未确认（registered）样品出入库单；用于派生「确认中」徽标与防重。"""
    if not sample_ids:
        return {}
    rows = db.scalars(
        select(StockOrder)
        .where(
            StockOrder.source_type == SOURCE_SAMPLE,
            StockOrder.source_id.in_(sample_ids),
            StockOrder.status == "registered",
            StockOrder.deleted == 0,
        )
        .order_by(StockOrder.id.desc())
    ).all()
    result: dict[int, StockOrder] = {}
    for o in rows:
        result.setdefault(o.source_id, o)
    return result


def register_sample_stock(db: Session, sample, order_type: str, user) -> "StockOrder":
    """样品入/出库登记：生成待确认 StockOrder（source_type=sample），in_stock 确认前不变。"""
    from app.modules.task.models import Task

    if order_type not in ("in", "out"):
        raise BizException(R.GENERIC_PARAM, "非法出入库类型")
    if sample.id in pending_sample_stock_map(db, [sample.id]):
        raise BizException(R.TASK_INVALID_STATE, "存在待确认的出入库单，请先确认或取消")
    if sample.in_stock == order_type:
        raise BizException(R.TASK_INVALID_STATE, "样品已在该状态")
    task = db.get(Task, sample.task_id)
    remark_bits = []
    if sample.vin:
        remark_bits.append(f"VIN:{sample.vin}")
    if sample.sample_no:
        remark_bits.append(f"编号:{sample.sample_no}")
    order = StockOrder(
        order_no=next_no(db, "stock_in" if order_type == "in" else "stock_out"),
        order_type=order_type,
        status="registered",
        handler_id=user.id,
        handler_name=user.name or user.username,
        order_date=date.today(),
        remark=f"样品出入库 任务:{task.task_name if task else sample.task_id}",
        source_type=SOURCE_SAMPLE,
        source_id=sample.id,
        create_by=user.id,
        items=[
            StockOrderItem(
                item_name=sample.name,
                spec=sample.model or "",
                unit="",
                quantity=1,
                price=None,
                remark=" ".join(remark_bits),
            )
        ],
    )
    db.add(order)
    db.flush()
    audit(
        db,
        user_id=user.id,
        module="procurement",
        action="stock_order_create",
        biz_type="stock_order",
        biz_id=order.id,
        detail={"orderType": order_type, "sourceType": SOURCE_SAMPLE, "sampleId": sample.id, "taskId": sample.task_id},
    )
    return order


def confirm_sample_stock(db: Session, order: "StockOrder", user) -> None:
    """样品出入库单确认回写：翻转样品 in_stock 并补写样品流水（在确认事务内调用）。"""
    from app.modules.task.models import TaskSample, TaskSampleFlow

    sample = db.get(TaskSample, order.source_id, with_for_update=True)
    if not sample or sample.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "关联样品不存在，无法确认")
    if sample.in_stock == order.order_type:
        raise BizException(R.TASK_INVALID_STATE, "样品已在目标状态，无法确认")
    sample.in_stock = order.order_type
    sample.update_time = datetime.now()
    db.add(
        TaskSampleFlow(
            sample_id=sample.id,
            task_id=sample.task_id,
            action=order.order_type,
            operator_id=user.id,
            operator_name=user.name or user.username,
            remark=f"出入库单 {order.order_no} 确认",
        )
    )


def cancel_sample_stock(db: Session, order: "StockOrder", user) -> None:
    """取消未确认的样品出入库登记（逻辑删）；样品 in_stock 未动，无需回写。"""
    if order.status != "registered":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "仅已登记单据可取消")
    recycle.soft_delete(db, StockOrder, order, user=user, module="procurement", resource="StockOrder")
    order.update_time = datetime.now()
    audit(
        db,
        user_id=user.id,
        module="procurement",
        action="stock_order_delete",
        biz_type="stock_order",
        biz_id=order.id,
        detail={"sourceType": SOURCE_SAMPLE, "sampleId": order.source_id},
    )


# ---------------- 库存一本账（0.26.0）：采购出入库确认 → ast_ledger ----------------
#
# 采购线（pur_request → pur_contract → pur_stock_order）此前只记"纸面出入库"，
# 资产线（ast_purchase_order → ast_receipt → ast_ledger）另有一套库存 —— 同一批物资
# 两本账。0.26.0 起：采购出入库单**确认即写 ast_ledger**，存货在库数量只有一个口径。
#
# 口径：
# - 样品单（source_type=sample）不记账 —— 样品是另一条台账（task_sample / ast_prototype）。
# - 明细必须能落到存货台账（ast_item）：显式 item_id 优先，否则按「品名 + 规格」**唯一**
#   精确匹配；匹配不到或重名 → 确认被拒（95004），不允许"纸面入库、账上没货"。
# - 出库先校验可用库存（ast_ledger 派生），不足拒绝（95005）。


def resolve_stock_warehouse(db: Session, warehouse_id: int | None, warehouse_code: str) -> tuple[int | None, str]:
    """解析台账仓库：显式 id 优先，其次按字典 `warehouse` 的 code 匹配 `ast_warehouse.code`。"""
    from app.modules.asset.models import Warehouse

    if warehouse_id:
        w = db.get(Warehouse, warehouse_id)
        if not w or w.deleted:
            raise BizException(R.ASSET_WAREHOUSE_INVALID)
        return w.id, w.name
    code = (warehouse_code or "").strip()
    if not code:
        return None, ""
    w = db.scalar(select(Warehouse).where(Warehouse.code == code, Warehouse.deleted == 0))
    return (w.id, w.name) if w else (None, "")


def resolve_stock_item(db: Session, *, item_id: int | None, item_name: str, spec: str):
    """解析存货台账：显式 `item_id` 优先；否则按（品名 + 规格）**唯一**精确匹配。

    返回 `ast_item` 或 None —— None 表示未匹配（确认时拦截）。
    """
    from app.modules.asset.models import Item

    if item_id:
        it = db.get(Item, item_id)
        if not it or it.deleted:
            raise BizException(R.ASSET_ITEM_NOT_FOUND)
        return it
    name = (item_name or "").strip()
    spec_ = (spec or "").strip()
    if not name:
        return None
    rows = db.scalars(select(Item).where(Item.name == name, Item.spec == spec_, Item.deleted == 0)).all()
    return rows[0] if len(rows) == 1 else None


def write_stock_ledger(db: Session, order: "StockOrder", user) -> int:
    """确认采购出入库单时写库存流水（`ast_ledger`），返回写入行数；样品单不记账。"""
    from app.modules.asset import service as asset_svc
    from app.modules.asset.models import Location

    if order.source_type == SOURCE_SAMPLE:
        return 0

    resolved: list[tuple[StockOrderItem, object]] = []
    unresolved: list[StockOrderItem] = []
    for line in [i for i in (order.items or []) if not i.deleted]:
        it = resolve_stock_item(db, item_id=line.item_id, item_name=line.item_name, spec=line.spec)
        if it is None:
            unresolved.append(line)
        else:
            resolved.append((line, it))
    if unresolved:
        names = "、".join(
            sorted({(i.item_name or "").strip() + (f" / {i.spec}" if i.spec else "") for i in unresolved})
        )
        raise BizException(
            R.PROCUREMENT_STOCK_ITEM_UNRESOLVED,
            f"以下明细未匹配到存货台账，请先选择存货后再确认：{names}",
        )

    if order.order_type == "out":
        # 同一单内同存货多行要累计校验可用库存
        need: dict[int, float] = {}
        for line, it in resolved:
            need[it.id] = need.get(it.id, 0.0) + float(line.quantity or 0)
        for item_id, qty in need.items():
            have = asset_svc.item_stock(db, item_id)
            if have + 0.0001 < round(qty, 2):
                raise BizException(
                    R.PROCUREMENT_STOCK_NOT_ENOUGH,
                    f"存货库存不足（现存 {have}，本次出库 {round(qty, 2)}）",
                )

    written = 0
    for line, it in resolved:
        line.item_id = it.id
        line.item_code = it.code
        location_id, location_code = None, ""
        if it.default_location_id:
            loc = db.get(Location, it.default_location_id)
            if loc and not loc.deleted and (not order.warehouse_id or loc.warehouse_id == order.warehouse_id):
                location_id, location_code = loc.id, loc.code
        price = line.price if line.price is not None else it.unit_price
        asset_svc.write_ledger(
            db,
            direction=order.order_type,
            item_id=it.id,
            item_code=it.code,
            item_name=it.name,
            unit=line.unit or it.unit or "",
            quantity=float(line.quantity or 0),
            warehouse_id=order.warehouse_id,
            warehouse_name=order.warehouse_name or "",
            location_id=location_id,
            location_code=location_code,
            unit_price=float(price) if price is not None else None,
            reason=f"stock_{order.order_type}",
            biz_type="stock_order",
            biz_id=order.id,
            biz_no=order.order_no,
            operator_id=user.id,
            operator_name=user.name or user.username,
            dept_id=getattr(user, "dept_id", None),
            dept_name=getattr(user, "dept_name", "") or "",
            remark=line.remark or "",
        )
        written += 1
    return written
