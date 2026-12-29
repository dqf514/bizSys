"""供应商准入、证照名录与考察审核路由（0.107.0，前缀 `/crm/suppliers`）。

权限码均登记在 `init_data.py::MENU_TREE` 的两个页面与按钮子项上：
- `crm:supplierAudit:{list,create,edit,submit,ncr}` → 菜单 `SupplierAudits`
- `crm:supplierCert:{list,create,edit,delete,status,snapshot,scorecard}` → 菜单 `SupplierCerts`
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Body, Depends, File, Query, Request, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.common import recycle
from app.common import upload_policy as up
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams, page_result
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.crm import supplier_service as svc
from app.modules.crm.models import (
    Customer,
    SupplierAudit,
    SupplierAuditItem,
    SupplierCert,
    SupplierListSnapshot,
    SupplierScorecard,
)

router = APIRouter(prefix="/crm/suppliers", tags=["供应商准入与审核"], route_class=EnvelopeRoute)


def _json_file(payload: Any, filename: str) -> Response:
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _supplier_row_out(c: Customer) -> dict:
    return {
        "id": c.id,
        "customerNo": c.customer_no,
        "name": c.name,
        "taxNo": c.tax_no or "",
        "partnerType": c.partner_type,
        "supplyCategory": c.supply_category or "",
        "admitStatus": c.admit_status or "",
        "cooperationStatus": c.cooperation_status or "",
        "admitStage": c.admit_stage or "",
        "riskLevel": c.risk_level or "",
        "lifecycleState": svc.lifecycle_of(c),
        "status": c.status,
        "ndaValidTo": c.nda_valid_to.isoformat() if c.nda_valid_to else "",
    }


# ---------------- 供应商准入总览（13 态视图） ----------------


@router.get("/overview")
def supplier_overview(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("crm:supplierCert:list")),
    db: Session = Depends(get_db),
):
    stmt = select(Customer).where(Customer.deleted == 0, Customer.partner_type.in_(("supplier", "both")))
    stmt, _total = apply_list_filters(
        stmt,
        Customer,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["name", "customer_no", "tax_no"],
        filter_cols={"admit_status", "cooperation_status", "risk_level", "status"},
        sort_cols={"id", "customer_no", "create_time", "update_time"},
    )
    lc_filter = request.query_params.get("lifecycleState") or ""
    all_filtered = list(db.scalars(stmt).all())
    matched = [c for c in all_filtered if not lc_filter or svc.lifecycle_of(c) == lc_filter]
    items = [_supplier_row_out(c) for c in matched[(page - 1) * size : page * size]]
    all_rows = list(
        db.scalars(select(Customer).where(Customer.deleted == 0, Customer.partner_type.in_(("supplier", "both")))).all()
    )
    dist: dict[str, int] = {}
    for c in all_rows:
        lc = svc.lifecycle_of(c)
        dist[lc] = dist.get(lc, 0) + 1
    return {"items": items, "total": len(matched), "page": page, "size": size, "lifecycleCounts": dist}


# ---------------- 证照管理 ----------------


@router.get("/certs")
def list_certs(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    customer_id: int = Query(0, alias="customerId"),
    current: User = Depends(require_perm("crm:supplierCert:list")),
    db: Session = Depends(get_db),
):
    stmt = select(SupplierCert)
    extra = [SupplierCert.customer_id == customer_id] if customer_id else []
    stmt, total = apply_list_filters(
        stmt,
        SupplierCert,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["cert_no", "issuing_body", "cert_type"],
        filter_cols={"customer_id", "cert_type", "status"},
        sort_cols={"id", "valid_to", "create_time"},
        extra_where=extra or None,
    )
    rows = list(db.scalars(stmt).all())
    ids = [r.id for r in rows]
    counts: dict[int, int] = {}
    if ids:
        from app.common.attachments import Attachment

        for owner_id, n in db.execute(
            select(Attachment.owner_id, func.count())
            .where(
                Attachment.domain == "supplier_cert",
                Attachment.owner_id.in_(ids),
                Attachment.deleted == 0,
            )
            .group_by(Attachment.owner_id)
        ).all():
            counts[int(owner_id)] = int(n)
    return page_result([svc.cert_out(r, counts.get(r.id, 0)) for r in rows], total, page, size)


@router.post("/certs", status_code=201)
def create_cert(
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierCert:create")),
    db: Session = Depends(get_db),
):
    row = svc.create_cert(db, payload, current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_cert_create",
        biz_type="crm_supplier_cert",
        biz_id=row.id,
        detail={"customerId": row.customer_id, "certType": row.cert_type, "certNo": row.cert_no},
    )
    db.commit()
    return svc.cert_out(row)


@router.put("/certs/{cid}")
def update_cert(
    cid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierCert:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(SupplierCert, cid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "证照不存在")
    svc.update_cert(db, row, payload, current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_cert_update",
        biz_type="crm_supplier_cert",
        biz_id=row.id,
        detail={"certType": row.cert_type, "validTo": row.valid_to.isoformat() if row.valid_to else ""},
    )
    db.commit()
    return svc.cert_out(row)


@router.delete("/certs/{cid}")
def delete_cert(
    cid: int,
    current: User = Depends(require_perm("crm:supplierCert:delete")),
    db: Session = Depends(get_db),
):
    row = db.get(SupplierCert, cid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "证照不存在")
    recycle.soft_delete(
        db, SupplierCert, row, user=current, module="crm", resource="supplier_cert", title=row.cert_no or f"证照{cid}"
    )
    audit(db, user_id=current.id, module="crm", action="supplier_cert_delete", biz_type="crm_supplier_cert", biz_id=cid)
    db.commit()
    return None


@router.post("/certs/{cid}/verify")
def verify_cert(
    cid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierCert:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(SupplierCert, cid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "证照不存在")
    svc.verify_cert_manual(db, row, payload, current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_cert_verify",
        biz_type="crm_supplier_cert",
        biz_id=row.id,
        detail={"verifyResult": row.verify_result},
        strict=True,
        reason=row.verify_note,
    )
    db.commit()
    return svc.cert_out(row)


@router.post("/certs/{cid}/attachment")
def upload_cert_attachment(
    cid: int,
    file: UploadFile = File(...),
    current: User = Depends(require_perm("crm:supplierCert:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(SupplierCert, cid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "证照不存在")
    pol = up.resolve(db, "supplier_cert")
    a = att.save_upload(
        db,
        file,
        domain="supplier_cert",
        allowed_ext=pol.allowed_ext,
        max_bytes=int(pol.max_mb * 1024 * 1024),
        uploader=current,
        owner_type="supplier_cert",
        owner_id=row.id,
        category="supplier_cert",
    )
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_cert_attachment_upload",
        biz_type="crm_supplier_cert",
        biz_id=row.id,
        detail={"attachmentId": a.id, "fileName": a.file_name},
    )
    db.commit()
    return att.base_out(a, f"/api/v1/crm/suppliers/certs/{row.id}/attachment/{a.id}/download")


@router.get("/certs/{cid}/attachments")
def list_cert_attachments(
    cid: int,
    current: User = Depends(require_perm("crm:supplierCert:list")),
    db: Session = Depends(get_db),
):
    rows = att.list_of(db, "supplier_cert", owner_type="supplier_cert", owner_id=cid)
    return {"items": [att.base_out(a, f"/api/v1/crm/suppliers/certs/{cid}/attachment/{a.id}/download") for a in rows]}


@router.get("/certs/{cid}/attachment/{aid}/download")
def download_cert_attachment(
    cid: int,
    aid: int,
    current: User = Depends(require_perm("crm:supplierCert:list")),
    db: Session = Depends(get_db),
):
    a = att.get(db, "supplier_cert", aid)
    if a is None or a.deleted or a.owner_type != "supplier_cert" or a.owner_id != cid:
        raise BizException(R.GENERIC_NOT_FOUND, "证照附件不存在")
    return att.file_response(a, inline=False)


@router.post("/certs/scan-due")
def trigger_cert_scan(
    current: User = Depends(require_perm("crm:supplierCert:edit")),
    db: Session = Depends(get_db),
):
    res = svc.scan_supplier_cert_due(db)
    audit(
        db, user_id=current.id, module="crm", action="supplier_cert_scan_due", biz_type="crm_supplier_cert", detail=res
    )
    db.commit()
    return res


# ---------------- 供应商状态治理 ----------------


@router.post("/customers/{customer_id}/status")
def change_status(
    customer_id: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierCert:status")),
    db: Session = Depends(get_db),
):
    c = svc.assert_supplier(db.get(Customer, customer_id))
    old_state = f"{c.admit_status}/{c.cooperation_status}"
    action = str(payload.get("action") or "")
    reason = str(payload.get("reason") or "")
    svc.change_supplier_status(db, c, action, reason, current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_status_change",
        biz_type="crm_customer",
        biz_id=c.id,
        field_name="admit_status",
        old_value=old_state,
        new_value=f"{c.admit_status}/{c.cooperation_status}",
        detail={"action": action, "lifecycleState": svc.lifecycle_of(c)},
        strict=True,
        reason=reason,
    )
    db.commit()
    return _supplier_row_out(c)


# ---------------- 名录快照 ----------------


@router.get("/snapshots")
def list_snapshots(
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("crm:supplierCert:list")),
    db: Session = Depends(get_db),
):
    total = db.scalar(select(func.count()).select_from(SupplierListSnapshot)) or 0
    rows = list(
        db.scalars(
            select(SupplierListSnapshot)
            .order_by(SupplierListSnapshot.version_no.desc())
            .offset((page - 1) * size)
            .limit(size)
        ).all()
    )
    return page_result([svc.snapshot_out(r) for r in rows], total, page, size)


@router.post("/snapshots/publish")
def publish_snapshot_endpoint(
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierCert:snapshot")),
    db: Session = Depends(get_db),
):
    row = svc.publish_snapshot(db, str(payload.get("reason") or "手动签发合格名录版本"), current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_snapshot_publish",
        biz_type="crm_supplier_list_snapshot",
        biz_id=row.id,
        detail={"versionNo": row.version_no, "contentHash": row.content_hash},
        strict=True,
        reason=row.publish_reason,
    )
    db.commit()
    return svc.snapshot_out(row, with_items=True)


@router.get("/snapshots/diff")
def diff_snapshots(
    from_id: int = Query(..., alias="fromId"),
    to_id: int = Query(..., alias="toId"),
    current: User = Depends(require_perm("crm:supplierCert:list")),
    db: Session = Depends(get_db),
):
    a = db.get(SupplierListSnapshot, from_id)
    b = db.get(SupplierListSnapshot, to_id)
    if a is None or b is None:
        raise BizException(R.GENERIC_NOT_FOUND, "快照版本不存在")
    return svc.snapshot_diff(a, b)


@router.get("/snapshots/{sid}")
def get_snapshot(
    sid: int,
    current: User = Depends(require_perm("crm:supplierCert:list")),
    db: Session = Depends(get_db),
):
    row = db.get(SupplierListSnapshot, sid)
    if row is None:
        raise BizException(R.GENERIC_NOT_FOUND, "快照版本不存在")
    return svc.snapshot_out(row, with_items=True)


# ---------------- 审核模板 JSON 配置与导入导出 ----------------


@router.get("/audit-templates")
def list_templates(
    current: User = Depends(require_perm("crm:supplierAudit:list")),
    db: Session = Depends(get_db),
):
    return {"items": svc.get_templates(db)}


@router.post("/audit-templates")
def save_template_endpoint(
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierAudit:edit")),
    db: Session = Depends(get_db),
):
    entry = svc.save_template(db, payload, current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_audit_template_save",
        biz_type="supplier_audit_template",
        detail={"code": entry["code"], "version": entry["version"]},
    )
    db.commit()
    return entry


@router.get("/audit-templates/export")
def export_templates(
    current: User = Depends(require_perm("crm:supplierAudit:list")),
    db: Session = Depends(get_db),
):
    return _json_file(
        {"schema": "bizsys.supplier-audit-templates/v1", "templates": svc.get_templates(db)},
        "supplier-audit-templates.json",
    )


@router.post("/audit-templates/import")
def import_templates_endpoint(
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierAudit:edit")),
    db: Session = Depends(get_db),
):
    n = svc.import_templates(db, payload, current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_audit_template_import",
        biz_type="supplier_audit_template",
        detail={"count": n},
    )
    db.commit()
    return {"imported": n}


# ---------------- 审核单 ----------------


@router.get("/audits/counts")
def audit_counts(
    current: User = Depends(require_perm("crm:supplierAudit:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(SupplierAudit.status, func.count()).where(SupplierAudit.deleted == 0).group_by(SupplierAudit.status)
    ).all()
    data = {s: int(n) for s, n in rows if s}
    data["all"] = sum(data.values())
    return data


@router.get("/audits")
def list_audits(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("crm:supplierAudit:list")),
    db: Session = Depends(get_db),
):
    stmt = select(SupplierAudit)
    stmt, total = apply_list_filters(
        stmt,
        SupplierAudit,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["audit_no", "supplier_name"],
        filter_cols={"status", "audit_type", "customer_id", "conclusion"},
        sort_cols={"id", "audit_date", "create_time", "score"},
    )
    rows = list(db.scalars(stmt).all())
    ids = [r.id for r in rows]
    cnt_map: dict[int, int] = {}
    if ids:
        for aid, n in db.execute(
            select(SupplierAuditItem.audit_id, func.count())
            .where(SupplierAuditItem.audit_id.in_(ids), SupplierAuditItem.deleted == 0)
            .group_by(SupplierAuditItem.audit_id)
        ).all():
            cnt_map[int(aid)] = int(n)
    return page_result([svc.audit_out(r, cnt_map.get(r.id, 0)) for r in rows], total, page, size)


@router.post("/audits", status_code=201)
def create_audit_endpoint(
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierAudit:create")),
    db: Session = Depends(get_db),
):
    row = svc.create_audit(db, payload, current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_audit_create",
        biz_type="supplier_audit",
        biz_id=row.id,
        detail={"auditNo": row.audit_no, "customerId": row.customer_id, "auditType": row.audit_type},
    )
    db.commit()
    return svc.audit_out(row, len(svc.list_audit_items(db, row.id)))


@router.get("/audits/{aid}")
def get_audit_detail(
    aid: int,
    current: User = Depends(require_perm("crm:supplierAudit:list")),
    db: Session = Depends(get_db),
):
    row = svc.get_audit(db, aid)
    items = svc.list_audit_items(db, row.id)
    return {
        "audit": svc.audit_out(row, len(items)),
        "items": [svc.item_out(it) for it in items],
        "quality": svc.related_audit_quality(db, row.id),
        "capasDetail": _capas_full_for_audit(db, row.id),
    }


def _capas_full_for_audit(db: Session, aid: int) -> list[dict]:
    from app.modules.quality.models import Capa, Nonconformity

    ncr_nos = [
        n.ncr_no
        for n in db.scalars(
            select(Nonconformity).where(Nonconformity.deleted == 0, Nonconformity.supplier_audit_id == aid)
        ).all()
    ]
    cond = Capa.supplier_audit_id == aid
    if ncr_nos:
        cond = cond | Capa.ncr_no.in_(ncr_nos)
    rows = db.scalars(select(Capa).where(Capa.deleted == 0, cond).order_by(Capa.id.desc()).limit(50)).all()
    return [
        {
            "id": c.id,
            "capaNo": c.capa_no or "",
            "ncrNo": c.ncr_no or "",
            "status": c.status or "",
            "d1Team": c.d1_team or "",
            "d2Problem": c.d2_problem or "",
            "d3Containment": c.d3_containment or "",
            "d4RootCause": c.d4_root_cause or "",
            "d5Corrective": c.d5_corrective or "",
            "d6Implement": c.d6_implement or "",
            "d7Prevent": c.d7_prevent or "",
            "d8Closeout": c.d8_closeout or "",
        }
        for c in rows
    ]


@router.put("/audits/{aid}")
def update_audit_endpoint(
    aid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierAudit:edit")),
    db: Session = Depends(get_db),
):
    row = svc.get_audit(db, aid)
    svc._check_audit_editable(row)
    for key, col, ln in (
        ("auditor", "auditor", 64),
        ("riskLevel", "risk_level", 16),
        ("summary", "summary", 1000),
        ("admitTargetStatus", "admit_target_status", 16),
    ):
        if key in payload:
            setattr(row, col, str(payload[key] or "")[:ln])
    if "auditDate" in payload and payload["auditDate"]:
        row.audit_date = date.fromisoformat(str(payload["auditDate"])[:10])
    row.update_by = current.id
    db.flush()
    db.commit()
    return svc.audit_out(row)


@router.post("/audits/{aid}/scores")
def save_scores_endpoint(
    aid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierAudit:edit")),
    db: Session = Depends(get_db),
):
    row = svc.get_audit(db, aid)
    items_payload = payload.get("items") or []
    if not isinstance(items_payload, list):
        raise BizException(R.GENERIC_PARAM, "items 必须是数组")
    summary = svc.save_audit_scores(db, row, items_payload, current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_audit_score",
        biz_type="supplier_audit",
        biz_id=row.id,
        detail={"auditNo": row.audit_no, "score": summary["score"], "conclusion": summary["conclusion"]},
    )
    db.commit()
    return {
        "audit": svc.audit_out(row),
        "summary": summary,
        "items": [svc.item_out(it) for it in svc.list_audit_items(db, row.id)],
    }


@router.post("/audits/{aid}/submit")
def submit_audit_endpoint(
    aid: int,
    current: User = Depends(require_perm("crm:supplierAudit:submit")),
    db: Session = Depends(get_db),
):
    row = svc.get_audit(db, aid)
    instance = svc.submit_audit_flow(db, row, current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_audit_submit",
        biz_type="supplier_audit",
        biz_id=row.id,
        detail={"auditNo": row.audit_no, "instanceId": instance.id if instance else None, "status": row.status},
    )
    db.commit()
    return svc.audit_out(row)


@router.post("/audits/{aid}/ncrs")
def generate_ncrs_endpoint(
    aid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierAudit:ncr")),
    db: Session = Depends(get_db),
):
    row = svc.get_audit(db, aid)
    ncr_ids = svc.generate_audit_ncrs(db, row, current)
    created_capas: list[int] = []
    if payload.get("createCapa", True) and ncr_ids:
        from app.modules.modelcenter.numbers import next_unique_no
        from app.modules.quality.models import Capa, Nonconformity

        for nid in ncr_ids:
            ncr = db.get(Nonconformity, nid)
            if ncr is None:
                continue
            capa = Capa(
                capa_no=next_unique_no(db, "capa", Capa, "capa_no"),
                ncr_no=ncr.ncr_no,
                source_type="supplier_audit",
                project_no="",
                status="open",
                due_date=date.today() + timedelta(days=30),
                supplier_audit_id=row.id,
                remark=f"由供应商审核 {row.audit_no} 不符合项生成 8D 草稿",
                create_by=current.id,
                update_by=current.id,
            )
            db.add(capa)
            db.flush()
            created_capas.append(capa.id)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_audit_ncr_create",
        biz_type="supplier_audit",
        biz_id=row.id,
        detail={"ncrIds": ncr_ids, "capaIds": created_capas},
    )
    db.commit()
    return {
        "createdNcrIds": ncr_ids,
        "createdCapaIds": created_capas,
        "audit": svc.audit_out(row),
        "quality": svc.related_audit_quality(db, row.id),
        "capasDetail": _capas_full_for_audit(db, row.id),
    }


# ---------------- 绩效评分卡 ----------------


@router.get("/scorecards")
def list_scorecards(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("crm:supplierCert:list")),
    db: Session = Depends(get_db),
):
    stmt = select(SupplierScorecard).where(SupplierScorecard.deleted == 0)
    stmt, total = apply_list_filters(
        stmt,
        SupplierScorecard,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["supplier_name", "period"],
        filter_cols={"customer_id", "period", "grade", "light"},
        sort_cols={"id", "period", "total_score"},
    )
    rows = list(db.scalars(stmt).all())
    return page_result([svc.scorecard_out(r) for r in rows], total, page, size)


@router.post("/scorecards")
def upsert_scorecard_endpoint(
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("crm:supplierCert:scorecard")),
    db: Session = Depends(get_db),
):
    cid = int(payload.get("customerId") or 0)
    period = str(payload.get("period") or "").strip() or date.today().strftime("%Y-%m")
    c = svc.assert_supplier(db.get(Customer, cid))
    row = svc.compute_scorecard(db, c, period, payload, current)
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="supplier_scorecard_upsert",
        biz_type="crm_supplier_scorecard",
        biz_id=row.id,
        detail={
            "customerId": cid,
            "period": period,
            "totalScore": float(row.total_score) if row.total_score is not None else None,
        },
    )
    db.commit()
    return svc.scorecard_out(row)
