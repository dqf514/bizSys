"""外部供应商门户协同接口（P4-E / F12，0.108.0）。

安全边界（B-19「默认关闭、启用后仅受控字段」）：
- 复用 `partner_user`（`account_type='supplier'`）与 `perm_scope` 两个新值：
  `supplier_profile`（资料/证照/整改协同）与 `outsourcing`（外协进度/交接确认）。
- 两个 scope **默认任何账号都不带**（管理员在「门户账号」里显式勾选并绑定供应商单位后才开通）；
  每个端点都经 `_supplier_guard(scope)` 双重校验：账号为 `supplier` 类型 + 已绑定 `customer_id` + 具备该 scope。
- **横向隔离与字段白名单**：所有数据一律按 `partner.customer_id` 过滤；查不到或属于别的单位一律报
  `10002`（不区分「不存在」与「无权」，防 ID 枚举）；绝不直接返回内部 `_customer_out` 或审核评分细则。
  - 证照：供应商只能看/提交本单位的证照（新提交状态为 `pending_review`，**不计入能力核验有效证照**，
    须内部审核员在内部页改为 `valid` 才生效）；**不能**写 `admit_status`/`cooperation_status` 等审核结论。
  - 整改：仅返回发给本单位的不符合项整改要求（`description`/`dueDate`/`status`），供应商只能提交
    整改措施文本（更新 `containment/root_cause` 与对应 8D D3/D4/D5），**不能改验证/关闭状态**。
  - 外协：**不返回外协金额/价格/成本行**，只回单号/零件/版本/数量/交期/状态与节点进度；供应商只能填报
    进度说明与三方交接里的「供应商确认」栏，不能代填项目或仓库确认。
"""

from __future__ import annotations

from types import SimpleNamespace

from fastapi import APIRouter, Body, Depends, File, Query, UploadFile
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.common import upload_policy as up
from app.common.audit import record as audit
from app.core import response as R
from app.core.db import get_db
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.crm import supplier_service as crm_sup_svc
from app.modules.crm.models import Customer, SupplierAudit, SupplierCert
from app.modules.mes import outsourcing_ext as os_ext
from app.modules.mes.models import Outsourcing, OutsourcingHandover
from app.modules.portal.deps import require_partner_scope
from app.modules.portal.models import PartnerUser
from app.modules.quality.models import Capa, Nonconformity

router = APIRouter(prefix="/portal/supplier", tags=["门户供应商协同"], route_class=EnvelopeRoute)


def _supplier_guard(scope: str):
    base_dep = require_partner_scope(scope)

    def _dep(partner: PartnerUser = Depends(base_dep)) -> PartnerUser:
        if partner.account_type != "supplier" or not partner.customer_id:
            raise BizException(R.PORTAL_SCOPE_DENIED, "供应商协同仅限已绑定供应商单位的供应商类型账号")
        return partner

    return _dep


def _partner_actor(partner: PartnerUser) -> SimpleNamespace:
    return SimpleNamespace(
        id=None,
        name=f"门户·{partner.contact_name or partner.company_name or partner.username}"[:64],
        username=partner.username or "portal_supplier",
    )


def _own_company(db: Session, partner: PartnerUser) -> Customer:
    c = db.get(Customer, int(partner.customer_id or 0))
    if c is None or c.deleted or c.partner_type not in ("supplier", "both"):
        raise BizException(R.GENERIC_NOT_FOUND, "账号绑定的供应商单位不存在")
    return c


def _own_cert(db: Session, cid: int, partner: PartnerUser) -> SupplierCert:
    row = db.get(SupplierCert, cid)
    if row is None or row.deleted or row.customer_id != int(partner.customer_id):
        raise BizException(R.GENERIC_NOT_FOUND, "证照不存在")
    return row


def _own_ncr(db: Session, ncr_id: int, partner: PartnerUser) -> Nonconformity:
    n = db.get(Nonconformity, ncr_id)
    if n is None or n.deleted or not n.supplier_audit_id:
        raise BizException(R.GENERIC_NOT_FOUND, "整改事项不存在")
    aud = db.get(SupplierAudit, n.supplier_audit_id)
    if aud is None or aud.deleted or aud.customer_id != int(partner.customer_id):
        raise BizException(R.GENERIC_NOT_FOUND, "整改事项不存在")
    return n


def _own_os(db: Session, oid: int, partner: PartnerUser) -> Outsourcing:
    o = db.get(Outsourcing, oid)
    if o is None or o.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "外协单不存在")
    cust = _own_company(db, partner)
    if o.supplier_id != cust.id:
        if not (o.supplier_id is None and o.supplier and o.supplier == cust.customer_no):
            raise BizException(R.GENERIC_NOT_FOUND, "外协单不存在")
    return o


# ---------------- 企业资料与证照（scope=supplier_profile） ----------------


@router.get("/profile")
def my_profile(
    partner: PartnerUser = Depends(_supplier_guard("supplier_profile")),
    db: Session = Depends(get_db),
):
    c = _own_company(db, partner)
    return {
        "company": {
            "id": c.id,
            "name": c.name,
            "customerNo": c.customer_no,
            "taxNo": c.tax_no or "",
            "supplyCategory": c.supply_category or "",
            "contactPerson": c.contact_person or "",
            "contactPhone": c.contact_phone or "",
        },
        "admission": {
            # 只回状态码让供应商知道自己办到哪一步；不下发内部风险评级、评分细则或内部评语
            "admitStatus": c.admit_status or "",
            "lifecycleState": crm_sup_svc.lifecycle_of(c),
        },
        "account": {
            "username": partner.username,
            "contactName": partner.contact_name or "",
            "phone": partner.phone or "",
        },
    }


@router.put("/profile/contact")
def update_contact(
    payload: dict = Body(default_factory=dict),
    partner: PartnerUser = Depends(_supplier_guard("supplier_profile")),
    db: Session = Depends(get_db),
):
    c = _own_company(db, partner)
    c.contact_person = str(payload.get("contactPerson") or c.contact_person or "")[:64]
    c.contact_phone = str(payload.get("contactPhone") or c.contact_phone or "")[:32]
    partner.contact_name = str(payload.get("contactName") or partner.contact_name or "")[:64]
    partner.phone = str(payload.get("phone") or partner.phone or "")[:32]
    if payload.get("email") is not None:
        partner.email = str(payload.get("email") or "")[:128]
    db.flush()
    audit(
        db,
        user_id=0,
        module="portal",
        action="portal_supplier_contact_update",
        biz_type="partner_user",
        biz_id=partner.id,
        detail={"partnerUsername": partner.username, "customerId": c.id},
    )
    db.commit()
    return {"ok": True, "contactPerson": c.contact_person or "", "contactPhone": c.contact_phone or ""}


@router.get("/certs")
def my_certs(
    partner: PartnerUser = Depends(_supplier_guard("supplier_profile")),
    db: Session = Depends(get_db),
):
    rows = list(
        db.scalars(
            select(SupplierCert)
            .where(SupplierCert.customer_id == int(partner.customer_id), SupplierCert.deleted == 0)
            .order_by(SupplierCert.id.desc())
        ).all()
    )
    items = []
    for r in rows:
        d = crm_sup_svc.cert_out(r)
        # 门户只暴露证照基础信息与状态，不回内部核验备注以外的内部字段
        items.append(
            {
                "id": d["id"],
                "certType": d["certType"],
                "certNo": d["certNo"],
                "issuingBody": d["issuingBody"],
                "scopeText": d["scopeText"],
                "scopeItems": d["scopeItems"],
                "validFrom": d["validFrom"],
                "validTo": d["validTo"],
                "expired": d["expired"],
                "status": d["status"],
                "statusHint": d["statusHint"],
            }
        )
    return {"items": items}


@router.post("/certs", status_code=201)
def submit_cert(
    payload: dict = Body(default_factory=dict),
    partner: PartnerUser = Depends(_supplier_guard("supplier_profile")),
    db: Session = Depends(get_db),
):
    # 强制归属本单位 + 初始状态 pending_review（内部审核后才生效）
    payload = dict(payload)
    payload["customerId"] = int(partner.customer_id)
    payload["status"] = "pending_review"
    row = crm_sup_svc.create_cert(db, payload, _portal_user_stub(partner))
    row.create_by = None
    db.flush()
    from app.modules.modelcenter.recipients import notify_by_perm

    notify_by_perm(
        db,
        "crm:supplierCert:edit",
        f"供应商门户提交证照待审核：{row.cert_type}",
        f"供应商 {cname_of(db, row.customer_id)} 在门户提交了证照「{row.cert_no or row.cert_type}」，请审核确认。",
        biz_type="crm_supplier_cert",
        biz_id=row.id,
        link="/procurement/supplier-certs",
    )
    audit(
        db,
        user_id=0,
        module="portal",
        action="portal_supplier_cert_submit",
        biz_type="crm_supplier_cert",
        biz_id=row.id,
        detail={"customerId": row.customer_id, "certType": row.cert_type, "partnerUsername": partner.username},
    )
    db.commit()
    return {"id": row.id, "status": row.status, "certType": row.cert_type, "certNo": row.cert_no or ""}


def _portal_user_stub(partner: PartnerUser) -> SimpleNamespace:
    return SimpleNamespace(id=None, name=f"门户:{partner.username}", username=partner.username)


def cname_of(db: Session, cid: int) -> str:
    c = db.get(Customer, cid)
    return c.name if c else str(cid)


@router.put("/certs/{cid}")
def update_pending_cert(
    cid: int,
    payload: dict = Body(default_factory=dict),
    partner: PartnerUser = Depends(_supplier_guard("supplier_profile")),
    db: Session = Depends(get_db),
):
    row = _own_cert(db, cid, partner)
    if row.status != "pending_review":
        raise BizException(R.GENERIC_PARAM, "只有「待审核」状态的证照可修改重提；已生效证照请联系采购审核人员")
    payload = dict(payload)
    payload.pop("customerId", None)
    payload.pop("status", None)
    crm_sup_svc.update_cert(db, row, payload, _portal_user_stub(partner))
    db.commit()
    return {"id": row.id, "status": row.status}


@router.post("/certs/{cid}/attachment")
def upload_own_cert_file(
    cid: int,
    file: UploadFile = File(...),
    partner: PartnerUser = Depends(_supplier_guard("supplier_profile")),
    db: Session = Depends(get_db),
):
    row = _own_cert(db, cid, partner)
    if row.status not in ("pending_review", "valid"):
        raise BizException(R.GENERIC_PARAM, "该证照当前状态不允许上传附件")
    pol = up.resolve(db, "supplier_cert")
    a = att.save_upload(
        db,
        file,
        domain="supplier_cert",
        allowed_ext=pol.allowed_ext,
        max_bytes=int(pol.max_mb * 1024 * 1024),
        uploader=None,
        owner_type="supplier_cert",
        owner_id=row.id,
        category="supplier_cert",
        remark=f"供应商门户上传（账号 {partner.username}）",
    )
    audit(
        db,
        user_id=0,
        module="portal",
        action="portal_supplier_cert_file_upload",
        biz_type="crm_supplier_cert",
        biz_id=row.id,
        detail={"attachmentId": a.id, "partnerUsername": partner.username},
    )
    db.commit()
    return {"id": a.id, "name": a.file_name or ""}


@router.get("/certs/{cid}/attachment/{aid}/download")
def download_own_cert_file(
    cid: int,
    aid: int,
    partner: PartnerUser = Depends(_supplier_guard("supplier_profile")),
    db: Session = Depends(get_db),
):
    _own_cert(db, cid, partner)
    a = att.get(db, "supplier_cert", aid)
    if a is None or a.deleted or a.owner_type != "supplier_cert" or a.owner_id != cid:
        raise BizException(R.GENERIC_NOT_FOUND, "证照附件不存在")
    return att.file_response(a, inline=False)


# ---------------- 整改协同（scope=supplier_profile） ----------------


@router.get("/rectifications")
def my_rectifications(
    partner: PartnerUser = Depends(_supplier_guard("supplier_profile")),
    db: Session = Depends(get_db),
):
    aid_rows = list(
        db.scalars(
            select(SupplierAudit.id).where(
                SupplierAudit.customer_id == int(partner.customer_id), SupplierAudit.deleted == 0
            )
        ).all()
    )
    audit_nos = list(
        db.scalars(
            select(SupplierAudit.audit_no).where(
                SupplierAudit.customer_id == int(partner.customer_id), SupplierAudit.deleted == 0
            )
        ).all()
    )
    conds = [Nonconformity.supplier_audit_id.in_(aid_rows)] if aid_rows else []
    if audit_nos:
        conds.append(and_(Nonconformity.source_type == "supplier_audit", Nonconformity.source_no.in_(audit_nos)))
    ncrs = (
        list(
            db.scalars(
                select(Nonconformity)
                .where(Nonconformity.deleted == 0, or_(*conds))
                .order_by(Nonconformity.id.desc())
                .limit(100)
            ).all()
        )
        if conds
        else []
    )
    items = [
        {
            "id": n.id,
            "ncrNo": n.ncr_no or "",
            "description": n.description or "",
            "dueDate": n.due_date.isoformat() if n.due_date else "",
            "status": n.status or "",
            "containment": n.containment or "",
            "rootCause": n.root_cause or "",
            "disposition": n.disposition or "",
        }
        for n in ncrs
    ]
    return {"items": items}


@router.post("/rectifications/{ncr_id}/submit")
def submit_rectification(
    ncr_id: int,
    payload: dict = Body(default_factory=dict),
    partner: PartnerUser = Depends(_supplier_guard("supplier_profile")),
    db: Session = Depends(get_db),
):
    n = _own_ncr(db, ncr_id, partner)
    containment = str(payload.get("containment") or "").strip()
    root_cause = str(payload.get("rootCause") or "").strip()
    corrective = str(payload.get("corrective") or "").strip()
    if not (containment and root_cause and corrective):
        raise BizException(R.GENERIC_PARAM, "整改说明必须同时填写：临时遏制措施、根本原因、纠正措施")
    # 只写整改内容字段，**不改 n.status / capa.status 状态机**（闭环验证归内部质量人员）
    n.containment = containment[:2000]
    n.root_cause = root_cause[:2000]
    n.update_by = None
    capas = list(db.scalars(select(Capa).where(Capa.deleted == 0, Capa.ncr_no == n.ncr_no)).all())
    for c in capas:
        c.d3_containment = containment[:2000]
        c.d4_root_cause = root_cause[:2000]
        c.d5_corrective = corrective[:2000]
        c.update_by = None
    audit(
        db,
        user_id=0,
        module="portal",
        action="portal_supplier_rectification_submit",
        biz_type="qms_nonconformity",
        biz_id=n.id,
        detail={"ncrNo": n.ncr_no, "partnerUsername": partner.username},
    )
    from app.modules.modelcenter.recipients import notify_by_perm

    notify_by_perm(
        db,
        "quality:nonconformity:edit",
        f"供应商已提交整改说明：{n.ncr_no}",
        f"供应商门户提交了不符合单 {n.ncr_no} 的整改措施，请内部质量人员验证（未自动关闭或改变状态）。",
        biz_type="qms_nonconformity",
        biz_id=n.id,
        link="/modelcenter/nonconformities",
    )
    db.commit()
    return {"ok": True, "status": n.status}


# ---------------- 外协协同（scope=outsourcing） ----------------


def _os_portal_out(db: Session, o: Outsourcing) -> dict:
    nodes = os_ext.list_nodes(db, o.id)
    node_items = [
        {
            "nodeCode": n["nodeCode"],
            "nodeName": n["nodeName"],
            "status": n["status"],
            "externalProgressPct": n["externalProgressPct"],
            "externalReportNote": n["externalReportNote"],
            "planDate": n["planDate"],
        }
        for n in nodes
        if n["nodeCode"] in ("material_issue", "machining", "first_piece", "ship_return")
    ]
    return {
        "id": o.id,
        "orderNo": o.order_no,
        "partNo": o.part_no or "",
        "revision": o.revision or "",
        "content": o.content or "",
        "qty": float(o.qty) if o.qty is not None else None,
        "promisedDate": o.promised_date.isoformat() if o.promised_date else "",
        "status": o.status,
        "nodes": node_items,
        "handovers": [
            {
                "id": h.id,
                "handoverNo": h.handover_no,
                "quantity": h.quantity,
                "status": h.status,
                "projectConfirmed": bool(h.project_by),
                "warehouseConfirmed": bool(h.warehouse_by),
                "supplierConfirmed": bool(h.supplier_by),
            }
            for h in [row for row in _handovers_raw(db, o.id)]
        ],
    }


def _handovers_raw(db: Session, oid: int) -> list[OutsourcingHandover]:
    return list(
        db.scalars(
            select(OutsourcingHandover).where(
                OutsourcingHandover.outsourcing_id == oid, OutsourcingHandover.deleted == 0
            )
        ).all()
    )


@router.get("/outsourcing")
def my_outsourcing(
    page: int = Query(1, ge=1, le=100),
    size: int = Query(20, ge=1, le=100),
    partner: PartnerUser = Depends(_supplier_guard("outsourcing")),
    db: Session = Depends(get_db),
):
    cust = _own_company(db, partner)
    cond = or_(
        Outsourcing.supplier_id == cust.id,
        (Outsourcing.supplier_id.is_(None) & (Outsourcing.supplier == cust.customer_no)),
    )
    rows = list(
        db.scalars(
            select(Outsourcing)
            .where(Outsourcing.deleted == 0, cond)
            .order_by(Outsourcing.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        ).all()
    )
    total = int(db.scalar(select(func.count()).select_from(Outsourcing).where(Outsourcing.deleted == 0, cond)) or 0)
    # 注意：外协出参白名单**刻意不含 price/金额**
    return {"items": [_os_portal_out(db, o) for o in rows], "total": total}


@router.post("/outsourcing/{oid}/progress")
def report_os_progress(
    oid: int,
    payload: dict = Body(default_factory=dict),
    partner: PartnerUser = Depends(_supplier_guard("outsourcing")),
    db: Session = Depends(get_db),
):
    o = _own_os(db, oid, partner)
    node_code = str(payload.get("nodeCode") or "machining")[:32]
    actor = _partner_actor(partner)
    data = {
        "note": payload.get("note"),
        "progressPct": payload.get("progressPct"),
        "expectedFinishDate": payload.get("expectedFinishDate"),
    }
    n = os_ext.update_node_progress(db, o, node_code, data, actor)  # type: ignore[arg-type]
    audit(
        db,
        user_id=0,
        module="portal",
        action="portal_outsourcing_progress",
        biz_type="mes_outsourcing",
        biz_id=o.id,
        detail={
            "orderNo": o.order_no,
            "nodeCode": node_code,
            "pct": n.external_progress_pct,
            "partnerUsername": partner.username,
        },
    )
    db.commit()
    return {"ok": True, "nodeCode": n.node_code, "status": n.status, "progressPct": n.external_progress_pct}


@router.post("/outsourcing/{oid}/handovers/{hid}/confirm")
def confirm_os_handover_supplier_part(
    oid: int,
    hid: int,
    partner: PartnerUser = Depends(_supplier_guard("outsourcing")),
    db: Session = Depends(get_db),
):
    o = _own_os(db, oid, partner)
    h = db.get(OutsourcingHandover, hid)
    if h is None or h.deleted or h.outsourcing_id != o.id:
        raise BizException(R.GENERIC_NOT_FOUND, "交接单不存在")
    # 供应商门户只填供应商一方确认栏（传固定 part='supplier'，忽略客户端其它参数）
    hh = os_ext.confirm_handover(db, h.id, "supplier", _partner_actor(partner))  # type: ignore[arg-type]
    audit(
        db,
        user_id=0,
        module="portal",
        action="portal_outsourcing_handover_confirm",
        biz_type="mes_outsourcing",
        biz_id=o.id,
        detail={"handoverNo": h.handover_no, "status": hh.status, "partnerUsername": partner.username},
    )
    db.commit()
    return {"ok": True, "handoverStatus": hh.status, "supplierConfirmed": bool(hh.supplier_by)}
