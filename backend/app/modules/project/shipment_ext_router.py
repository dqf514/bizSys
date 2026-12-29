"""项目发运扩展路由（G-10 / F06，0.109.0）：同前缀 `/project` 分文件，复用 `project:shipment:*` 既有权限。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.project import shipment_ext as ext

router = APIRouter(prefix="/project", tags=["项目发运扩展"], route_class=EnvelopeRoute)


@router.get("/shipments/{sid}/legs")
def get_legs(
    sid: int,
    current: User = Depends(require_perm("project:shipment:list")),
    db: Session = Depends(get_db),
):
    return {"items": ext.list_legs(db, sid)}


@router.post("/shipments/{sid}/legs", status_code=201)
def post_leg(
    sid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("project:shipment:edit")),
    db: Session = Depends(get_db),
):
    s = ext.get_shipment(db, sid)
    leg = ext.add_leg(db, s, payload, current)
    audit(
        db,
        user_id=current.id,
        module="project",
        action="shipment_leg_create",
        biz_type="prj_shipment",
        biz_id=s.id,
        detail={"legNo": leg.leg_no, "vehicleNo": leg.vehicle_no, "trackingNo": leg.tracking_no},
    )
    db.commit()
    return ext.leg_out(leg)


@router.post("/shipments/{sid}/legs/{leg_id}/status")
def post_leg_status(
    sid: int,
    leg_id: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("project:shipment:edit")),
    db: Session = Depends(get_db),
):
    s = ext.get_shipment(db, sid)
    leg = ext.update_leg_status(db, s, leg_id, payload, current)
    audit(
        db,
        user_id=current.id,
        module="project",
        action="shipment_leg_status",
        biz_type="prj_shipment",
        biz_id=s.id,
        detail={"legNo": leg.leg_no, "status": leg.status},
    )
    db.commit()
    return ext.leg_out(leg)


@router.get("/shipments/{sid}/events")
def get_events(
    sid: int,
    current: User = Depends(require_perm("project:shipment:list")),
    db: Session = Depends(get_db),
):
    # 只读端点：无任何改删端点（只追加表）
    return {"items": ext.list_events(db, sid)}


@router.post("/shipments/{sid}/events", status_code=201)
def post_event(
    sid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("project:shipment:edit")),
    db: Session = Depends(get_db),
):
    s = ext.get_shipment(db, sid)
    ev = ext.add_event(db, s, payload, current)
    audit(
        db,
        user_id=current.id,
        module="project",
        action="shipment_event_append",
        biz_type="prj_shipment",
        biz_id=s.id,
        detail={
            "eventType": ev.event_type,
            "refEventId": ev.ref_event_id,
            "quantity": float(ev.quantity) if ev.quantity is not None else None,
        },
        strict=ev.event_type in ("reject", "damage", "exception_resolved"),
        reason=ev.description if ev.event_type in ("reject", "damage", "exception_resolved") else None,
    )
    db.commit()
    return ext.event_out(ev)


@router.get("/shipments/{sid}/relations")
def get_relations(
    sid: int,
    current: User = Depends(require_perm("project:shipment:list")),
    db: Session = Depends(get_db),
):
    """关联进园车辆、门岗样品交接与样件借还（只读跳转参考；不自动核销借还）。"""
    s = ext.get_shipment(db, sid)
    return {
        "freights": ext.related_freights(db, s),
        "sampleHandovers": ext.related_sample_handovers(db, s),
        "prototypeLoans": ext.related_prototype_loans(db, s),
    }


@router.post("/shipments/{sid}/freights/link")
def link_freight(
    sid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("project:shipment:edit")),
    db: Session = Depends(get_db),
):
    s = ext.get_shipment(db, sid)
    f = ext.link_freight_to_shipment(
        db, s, int(payload.get("freightId") or 0), payload.get("legId") and int(payload["legId"]), current
    )
    audit(
        db,
        user_id=current.id,
        module="project",
        action="shipment_link_freight",
        biz_type="prj_shipment",
        biz_id=s.id,
        detail={"freightNo": f.freight_no, "freightId": f.id},
    )
    db.commit()
    return {"ok": True, "freightId": f.id, "shipmentId": s.id}
