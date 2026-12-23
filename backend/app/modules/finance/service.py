"""财务服务：开票审批事件订阅 + 快照 + 结算金额口径（0.28.0）。"""

import json
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.events import ApprovalCompleted, ApprovalRejected, ApprovalWithdrawn, subscribe
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.finance.models import Invoice, Settlement, SettlementAdjust


def _dec(value) -> Decimal:
    return Decimal(str(value if value is not None else 0))


# 供 router 复用（金额统一走 Decimal 口径，避免 float 精度漂移）
dec = _dec


def contract_balance(db: Session, contract_id: int | None, *, exclude_settlement_id: int | None = None) -> Decimal:
    """合同可开票余额（0.28.0）= 合同金额 − 同合同其它结算单（未驳回）金额合计。

    合同不存在 / 未填金额 → 0（调用方据此判断「能不能推导」，不要拿 0 当真余额用）。
    已驳回的结算单不占额度（它会被重新提交或作废），当前单据自身要排除（否则调整时越减越少）。
    """
    if not contract_id:
        return Decimal("0")
    from app.modules.contract.models import Contract

    c = db.get(Contract, contract_id)
    if not c or c.deleted or c.amount is None:
        return Decimal("0")
    stmt = select(func.coalesce(func.sum(Settlement.amount), 0)).where(
        Settlement.contract_id == contract_id,
        Settlement.deleted == 0,
        Settlement.status != "rejected",
    )
    if exclude_settlement_id:
        stmt = stmt.where(Settlement.id != exclude_settlement_id)
    balance = _dec(c.amount) - _dec(db.scalar(stmt))
    return balance if balance > 0 else Decimal("0")


def contract_balances_map(db: Session, contract_ids) -> dict[int, Decimal]:
    """批量计算合同可开票余额（与 contract_balance 同公式），消除候选下拉逐合同查库。"""
    ids = sorted({int(x) for x in contract_ids if x})
    if not ids:
        return {}
    from app.modules.contract.models import Contract

    rows = db.execute(
        select(Contract.id, Contract.amount).where(Contract.id.in_(ids), Contract.deleted == 0)
    ).all()
    amounts = {int(r[0]): r[1] for r in rows}
    sums_rows = db.execute(
        select(Settlement.contract_id, func.coalesce(func.sum(Settlement.amount), 0))
        .where(
            Settlement.contract_id.in_(ids),
            Settlement.deleted == 0,
            Settlement.status != "rejected",
        )
        .group_by(Settlement.contract_id)
    ).all()
    used = {int(cid): _dec(v) for cid, v in sums_rows}
    out: dict[int, Decimal] = {}
    for cid in ids:
        amt = amounts.get(cid)
        if amt is None:
            out[cid] = Decimal("0")
            continue
        bal = _dec(amt) - used.get(cid, Decimal("0"))
        out[cid] = bal if bal > 0 else Decimal("0")
    return out


def derive_amount(
    db: Session,
    *,
    contract_id: int | None,
    amount=None,
    exclude_settlement_id: int | None = None,
) -> tuple[Decimal, Decimal, Decimal]:
    """结算金额口径：返回 ``(base 推导基数, adjust 人工调整, total 结算金额)``。

    - ``amount`` 不传 → 纯推导：``total = base``，base 必须 > 0，否则 80004；
    - ``amount`` 传了 → 人工口径：``adjust = amount - base``，差额进调整留痕。
    两种口径都不拒绝「超出合同余额」—— 偏差本来就是调整留痕要记的东西。
    """
    base = contract_balance(db, contract_id, exclude_settlement_id=exclude_settlement_id)
    if amount is None:
        if base <= 0:
            raise BizException(R.FINANCE_SETTLEMENT_AMOUNT_REQUIRED)
        return base, Decimal("0"), base
    adjust = _dec(amount) - base
    total = base + adjust
    if total <= 0:
        raise BizException(R.FINANCE_SETTLEMENT_AMOUNT_INVALID)
    return base, adjust, total


def record_adjust(
    db: Session,
    s: Settlement,
    *,
    action: str,
    before,
    after,
    base,
    reason: str = "",
    operator=None,
) -> SettlementAdjust:
    """写一条结算金额调整留痕（只新增，历史不回改）。"""
    row = SettlementAdjust(
        settlement_id=s.id,
        action=action,
        before_amount=_dec(before),
        after_amount=_dec(after),
        delta=_dec(after) - _dec(before),
        base_amount=_dec(base),
        reason=(reason or "")[:500],
        operator_id=getattr(operator, "id", None),
        operator_name=(getattr(operator, "name", "") or getattr(operator, "username", "") or "") if operator else "",
        create_by=getattr(operator, "id", None),
    )
    db.add(row)
    db.flush()
    return row



def snapshot(s: Settlement) -> dict:
    return {
        "settlementNo": s.settlement_no,
        "taskId": s.task_id,
        "taskNo": s.task_no,
        "customerName": s.customer_name,
        "contractNo": s.contract_no,
        "amount": str(s.amount),
        "baseAmount": str(s.base_amount),
        "adjustAmount": str(s.adjust_amount),
        "invoiceableAmount": str(s.invoiceable_amount),
        "status": s.status,
    }


def form_snapshot(s: Settlement) -> dict:
    return json.loads(json.dumps(snapshot(s), ensure_ascii=False, default=str))


def _handle_completed(event: ApprovalCompleted) -> None:
    """开票审批通过 → 结算单 invoiced，并生成发票行（invoice_no 待财务登记）。
    结算审批通过 → 结算单 pending（可开票），任务 finished → settled。"""
    db: Session = event.db
    if event.biz_type == "settlement":
        s = db.get(Settlement, event.biz_id)
        if not s or s.deleted or s.status != "approving":
            return
        s.status = "pending"
        s.approval_instance_id = event.instance_id
        s.update_time = datetime.now()
        from app.modules.task.models import Task

        t = db.get(Task, s.task_id)
        if t and not t.deleted and t.status == "finished":
            t.status = "settled"
            t.version += 1
            t.update_time = datetime.now()
        return
    if event.biz_type != "invoice":
        return
    s = db.get(Settlement, event.biz_id)
    if not s or s.deleted or s.status != "invoicing":
        return
    s.status = "invoiced"
    s.approval_instance_id = event.instance_id
    s.update_time = datetime.now()
    db.add(
        Invoice(
            settlement_id=s.id,
            amount=s.invoiceable_amount,
            status="issued",
            approval_instance_id=event.instance_id,
            create_by=event.operator_id,
        )
    )
    db.flush()


def _rollback_pending(db: Session, biz_id: int, instance_id: int) -> None:
    s = db.get(Settlement, biz_id)
    if not s or s.deleted or s.status != "invoicing":
        return
    s.status = "pending"
    s.approval_instance_id = instance_id
    s.update_time = datetime.now()


def _rollback_settlement(db: Session, biz_id: int, instance_id: int) -> None:
    """结算审批驳回/撤回 → rejected（可重新提交）；任务保持 finished。"""
    s = db.get(Settlement, biz_id)
    if not s or s.deleted or s.status != "approving":
        return
    s.status = "rejected"
    s.approval_instance_id = instance_id
    s.update_time = datetime.now()


def _handle_rejected(event: ApprovalRejected) -> None:
    if event.biz_type == "settlement":
        _rollback_settlement(event.db, event.biz_id, event.instance_id)
        return
    if event.biz_type != "invoice":
        return
    _rollback_pending(event.db, event.biz_id, event.instance_id)


def _handle_withdrawn(event: ApprovalWithdrawn) -> None:
    if event.biz_type == "settlement":
        _rollback_settlement(event.db, event.biz_id, event.instance_id)
        return
    if event.biz_type != "invoice":
        return
    _rollback_pending(event.db, event.biz_id, event.instance_id)


def register_flow_handlers() -> None:
    """F5：审批处理器注册入口，由 ``app.modules.approval.wiring.install()`` 显式装配。

    不再在模块 import 时自动订阅 —— 漏一个 import 就会让单据永久卡在 approving。
    """
    subscribe(ApprovalCompleted, _handle_completed)
    subscribe(ApprovalRejected, _handle_rejected)
    subscribe(ApprovalWithdrawn, _handle_withdrawn)

