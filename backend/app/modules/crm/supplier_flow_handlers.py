"""供应商审核审批钩子（`supplier_audit` 绑定回调，0.107.0）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.modules.auth.models import User
from app.modules.crm import supplier_service as svc
from app.modules.crm.models import Customer


def on_audit_approved(db: Session, row: SupplierAuditLike, event: Any) -> None:
    """审核批准：按目标准入结论回写 `crm_customer` 并签发新版合格名录签名快照。"""
    target = (row.admit_target_status or "qualified").strip()
    # 评审一票否决或结论为不合格时，即便人工审批通过也不得直接升为「合格」：最多限用整改
    if (row.veto_failed or row.conclusion == "fail") and target == "qualified":
        target = "limited"
        row.admit_target_status = "limited"
    cust = db.get(Customer, row.customer_id)
    if cust is not None and not cust.deleted:
        cust.admit_status = target
        if target == "qualified":
            cust.cooperation_status = "active"
            cust.admit_stage = "qualified"
        elif target == "limited":
            cust.admit_stage = "rectifying"
        elif target == "disabled":
            cust.cooperation_status = "suspended"
            cust.admit_stage = "frozen"
        if row.risk_level:
            cust.risk_level = row.risk_level
        row.risk_level = cust.risk_level or row.risk_level
        db.flush()

    creator = db.get(User, row.create_by) if row.create_by else None
    svc.publish_snapshot(db, f"供应商审核单 {row.audit_no} 审批通过（{row.supplier_name} → {target}）", creator)


class SupplierAuditLike:
    """类型占位（避免循环 import 时类型标注运行时依赖）。"""

    admit_target_status: str
    customer_id: int
    risk_level: str
    audit_no: str
    supplier_name: str
    create_by: int | None


def on_audit_rejected(db: Session, row: Any, event: Any) -> None:
    """驳回：只记录驳回结论说明，不改动供应商原有准入/合作状态。"""
    comment = str(getattr(event, "comment", "") or "").strip()
    if comment:
        row.summary = f"{(row.summary or '')} [驳回意见:{comment}]"[:1000]
    db.flush()
