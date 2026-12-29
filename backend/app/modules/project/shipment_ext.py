"""项目发运深化（G-10 / F06，0.109.0）：运单段子表、只追加轨迹事件、异常闭环与发运前提示。

铁律：
- **主表 4 态不动**（`pending → shipped → signed` + `void`），结项门禁 `shipment_signed`
  读 `status='signed'` 完全不受影响。
- **轨迹事件 `prj_shipment_event` 只追加**（`AppendOnlyModel`，无改删端点、不进一键清空）；
  异常闭环也是纯追加 —— 新增 `exception_resolved` 事件指向原 `reject`/`damage` 事件 id（`ref_event_id`），不改写原记录。
- **部分签收不认定全部完成**：严格签收门禁（`shipment.strict_sign_gate` 默认 `false`）打开时，存在未解决异常事件或
  主单 `qty` 已知但累计签收事件数量不足 `qty` 时，拦截置 `signed`（报 `PROJECT_SHIPMENT_INVALID_STATE`）。
- **发运前齐套/任务完成提示**：派生只读字段 `kittingReady` / `taskCompletion` 由 `Ledger.enrich` 批量计算下发；
  `shipment.ready_gate_enabled`（默认 `false`）打开时 `ship` 边守卫才会因齐套未确认阻断发运（B-04 人工解锁齐套）。
- 关联进园车辆（`vis_freight`）与样品交接（`vis_sample_handover`）只建立 ID 关联与展示，
  **车辆进园仍独立走门岗审批核验**；
  **运输签收绝不自动核销 `ast_prototype_loan` 样件借还**，只提供关联借还单只读查询供跳转核对。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.asset.models import PrototypeLoan
from app.modules.auth.models import User
from app.modules.mes.models import Kitting
from app.modules.modelcenter.numbers import next_unique_no
from app.modules.project.models import ProjectShipment, ProjectShipmentEvent, ProjectShipmentLeg, ProjectTask
from app.modules.settings import service as settings_svc
from app.modules.visitor.models import VisitorFreight, VisitorSampleHandover

LEG_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "draft": ("dispatched", "cancelled"),
    "dispatched": ("in_transit", "exception", "cancelled"),
    "in_transit": ("delivered", "exception"),
    "exception": ("in_transit", "delivered"),
    "delivered": (),
    "cancelled": (),
}
EVENT_TYPES = {"depart", "arrive_node", "sign", "partial_sign", "reject", "damage", "return", "exception_resolved"}


def get_shipment(db: Session, sid: int) -> ProjectShipment:
    s = db.get(ProjectShipment, sid)
    if s is None or s.deleted:
        raise BizException(R.PROJECT_SHIPMENT_NOT_FOUND, "项目发运单不存在或已删除")
    return s


def _dt(v: datetime | None) -> str:
    return v.strftime("%Y-%m-%d %H:%M:%S") if v else ""


def _dt_parse(v: Any) -> datetime | None:
    if not v:
        return None
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    txt = str(v).replace("T", " ")[:19]
    if len(txt) == 10:
        txt += " 00:00:00"
    return datetime.fromisoformat(txt)


def leg_out(leg: ProjectShipmentLeg) -> dict:
    return {
        "id": leg.id,
        "legNo": leg.leg_no,
        "shipmentId": leg.shipment_id,
        "legSeq": leg.leg_seq or 1,
        "origin": leg.origin or "",
        "destination": leg.destination or "",
        "carrier": leg.carrier or "",
        "trackingNo": leg.tracking_no or "",
        "vehicleNo": leg.vehicle_no or "",
        "driverName": leg.driver_name or "",
        "driverPhone": leg.driver_phone or "",
        "planDepartAt": _dt(leg.plan_depart_at),
        "actualDepartAt": _dt(leg.actual_depart_at),
        "eta": _dt(leg.eta),
        "status": leg.status,
        "remark": leg.remark or "",
        "allowedNext": list(LEG_TRANSITIONS.get(leg.status, ())),
    }


def event_out(e: ProjectShipmentEvent) -> dict:
    return {
        "id": e.id,
        "shipmentId": e.shipment_id,
        "legId": e.leg_id,
        "eventType": e.event_type,
        "refEventId": e.ref_event_id,
        "happenAt": _dt(e.happen_at),
        "locationText": e.location_text or "",
        "quantity": float(e.quantity) if e.quantity is not None else None,
        "description": e.description or "",
        "operatorName": e.operator_name or "",
        "createTime": _dt(e.create_time),
    }


def list_legs(db: Session, sid: int) -> list[dict]:
    get_shipment(db, sid)
    rows = db.scalars(
        select(ProjectShipmentLeg)
        .where(ProjectShipmentLeg.shipment_id == sid, ProjectShipmentLeg.deleted == 0)
        .order_by(ProjectShipmentLeg.leg_seq, ProjectShipmentLeg.id)
    ).all()
    return [leg_out(leg) for leg in rows]


def list_events(db: Session, sid: int) -> list[dict]:
    get_shipment(db, sid)
    rows = db.scalars(
        select(ProjectShipmentEvent)
        .where(ProjectShipmentEvent.shipment_id == sid)
        .order_by(ProjectShipmentEvent.id.desc())
        .limit(200)
    ).all()
    return [event_out(e) for e in rows]


def unresolved_exceptions_map(db: Session, sids: list[int]) -> dict[int, list[ProjectShipmentEvent]]:
    if not sids:
        return {}
    evs = list(
        db.scalars(
            select(ProjectShipmentEvent).where(
                ProjectShipmentEvent.shipment_id.in_(sids),
                ProjectShipmentEvent.event_type.in_(("reject", "damage", "exception_resolved")),
            )
        ).all()
    )
    resolved_ids = {int(e.ref_event_id) for e in evs if e.event_type == "exception_resolved" and e.ref_event_id}
    out: dict[int, list[ProjectShipmentEvent]] = {}
    for e in evs:
        if e.event_type in ("reject", "damage") and int(e.id) not in resolved_ids:
            out.setdefault(int(e.shipment_id), []).append(e)
    return out


def _mirror_single_leg_to_main(db: Session, s: ProjectShipment) -> None:
    """单段（仅 1 条未取消运单段）时把承运商/运单号镜像回主表，便于既有列与导出直接看。"""
    actives = list(
        db.scalars(
            select(ProjectShipmentLeg).where(
                ProjectShipmentLeg.shipment_id == s.id,
                ProjectShipmentLeg.deleted == 0,
                ProjectShipmentLeg.status != "cancelled",
            )
        ).all()
    )
    if len(actives) == 1:
        leg = actives[0]
        if leg.carrier:
            s.carrier = leg.carrier
        if leg.tracking_no:
            s.tracking_no = leg.tracking_no
    db.flush()


def add_leg(db: Session, s: ProjectShipment, data: dict[str, Any], user: User) -> ProjectShipmentLeg:
    if s.status in ("signed", "void"):
        raise BizException(R.PROJECT_SHIPMENT_INVALID_STATE, "已签收或已作废的发运单不能新增运单段")
    max_seq = (
        db.scalar(
            select(func.max(ProjectShipmentLeg.leg_seq)).where(
                ProjectShipmentLeg.shipment_id == s.id, ProjectShipmentLeg.deleted == 0
            )
        )
        or 0
    )
    leg = ProjectShipmentLeg(
        leg_no=next_unique_no(db, "shipment_leg", ProjectShipmentLeg, "leg_no"),
        shipment_id=s.id,
        leg_seq=int(max_seq) + 1,
        origin=str(data.get("origin") or "")[:255],
        destination=str(data.get("destination") or s.address or "")[:255],
        carrier=str(data.get("carrier") or s.carrier or "")[:64],
        tracking_no=str(data.get("trackingNo") or "")[:64],
        vehicle_no=str(data.get("vehicleNo") or "")[:32],
        driver_name=str(data.get("driverName") or "")[:64],
        driver_phone=str(data.get("driverPhone") or "")[:32],
        plan_depart_at=_dt_parse(data.get("planDepartAt")),
        eta=_dt_parse(data.get("eta")),
        status="draft",
        remark=str(data.get("remark") or "")[:500],
        create_by=user.id,
        update_by=user.id,
    )
    db.add(leg)
    db.flush()
    _mirror_single_leg_to_main(db, s)
    return leg


def update_leg_status(
    db: Session, s: ProjectShipment, leg_id: int, data: dict[str, Any], user: User
) -> ProjectShipmentLeg:
    leg = db.get(ProjectShipmentLeg, leg_id)
    if leg is None or leg.deleted or leg.shipment_id != s.id:
        raise BizException(R.PROJECT_SHIPMENT_NOT_FOUND, "运单段不存在或不属于该发运单")
    to_st = str(data.get("status") or "").strip()
    allowed = LEG_TRANSITIONS.get(leg.status, ())
    if to_st not in allowed:
        raise BizException(
            R.PROJECT_SHIPMENT_INVALID_STATE,
            f"运单段当前状态 {leg.status} 不允许流转到 {to_st}（允许：{', '.join(allowed) or '无'}）",
        )
    note = str(data.get("description") or "").strip()
    leg.status = to_st
    if to_st == "dispatched" and not leg.actual_depart_at:
        leg.actual_depart_at = _dt_parse(data.get("happenAt")) or datetime.now()
    leg.update_by = user.id
    ev_type = {"dispatched": "depart", "in_transit": "arrive_node", "delivered": "sign"}.get(to_st, "arrive_node")
    if to_st == "exception":
        ev_type = str(data.get("exceptionType") or "damage")
        if ev_type not in ("reject", "damage"):
            ev_type = "damage"
        if not note:
            raise BizException(R.GENERIC_PARAM, "运单段登记异常必须填写异常描述")
    db.add(
        ProjectShipmentEvent(
            shipment_id=s.id,
            leg_id=leg.id,
            event_type=ev_type,
            happen_at=_dt_parse(data.get("happenAt")) or datetime.now(),
            location_text=str(data.get("locationText") or "")[:255],
            quantity=float(data["quantity"]) if data.get("quantity") not in (None, "") else None,
            description=note[:1000] or f"运单段 {leg.leg_no} 状态更新为 {to_st}",
            operator_name=(user.name or user.username or "")[:64],
        )
    )
    db.flush()
    _mirror_single_leg_to_main(db, s)
    return leg


def add_event(db: Session, s: ProjectShipment, data: dict[str, Any], user: User) -> ProjectShipmentEvent:
    ev_type = str(data.get("eventType") or "").strip()
    if ev_type not in EVENT_TYPES:
        raise BizException(R.GENERIC_PARAM, f"事件类型只能是 {'/'.join(sorted(EVENT_TYPES))}")
    ref_id = data.get("refEventId")
    if ev_type == "exception_resolved":
        if not ref_id:
            raise BizException(R.GENERIC_PARAM, "异常闭环事件必须指定要关闭的原异常事件 refEventId")
        orig = db.get(ProjectShipmentEvent, int(ref_id))
        if orig is None or orig.shipment_id != s.id or orig.event_type not in ("reject", "damage"):
            raise BizException(R.GENERIC_PARAM, "refEventId 不是本发运单下的拒收/破损异常事件")
        resolved_ids = {
            int(e.ref_event_id)
            for e in db.scalars(
                select(ProjectShipmentEvent).where(
                    ProjectShipmentEvent.shipment_id == s.id, ProjectShipmentEvent.event_type == "exception_resolved"
                )
            ).all()
            if e.ref_event_id
        }
        if int(ref_id) in resolved_ids:
            raise BizException(R.GENERIC_PARAM, "该异常事件已完成闭环留痕，请勿重复登记闭环")
    leg_id = data.get("legId")
    if leg_id:
        leg = db.get(ProjectShipmentLeg, int(leg_id))
        if leg is None or leg.deleted or leg.shipment_id != s.id:
            raise BizException(R.GENERIC_PARAM, "legId 不属于本发运单")
    desc = str(data.get("description") or "").strip()
    if ev_type in ("reject", "damage", "exception_resolved") and not desc:
        raise BizException(R.GENERIC_PARAM, "拒收/破损/异常闭环事件必须填写处理说明")
    e = ProjectShipmentEvent(
        shipment_id=s.id,
        leg_id=int(leg_id) if leg_id else None,
        event_type=ev_type,
        ref_event_id=int(ref_id) if ref_id else None,
        happen_at=_dt_parse(data.get("happenAt")) or datetime.now(),
        location_text=str(data.get("locationText") or "")[:255],
        quantity=float(data["quantity"]) if data.get("quantity") not in (None, "") else None,
        description=desc[:1000] or f"轨迹记录 {ev_type}",
        operator_name=str(data.get("operatorName") or user.name or user.username or "")[:64],
    )
    db.add(e)
    db.flush()
    return e


def shipment_sign_guard(db: Session, obj: Any, user: Any, values: dict[str, Any]) -> str | None:
    """主表 `sign`（签收）边守卫：默认开关关闭不阻断；开启后拦未闭环异常与部分签收数量不足。"""
    if not settings_svc.flag(db, "shipment.strict_sign_gate", False):
        return None
    unres = unresolved_exceptions_map(db, [int(obj.id)]).get(int(obj.id), [])
    if unres:
        return f"存在 {len(unres)} 条未闭环的拒收/破损异常事件，请先登记异常闭环事件（exception_resolved）再签收"
    if obj.qty is not None and float(obj.qty) > 0:
        evs = list(
            db.scalars(
                select(ProjectShipmentEvent).where(
                    ProjectShipmentEvent.shipment_id == obj.id,
                    ProjectShipmentEvent.event_type.in_(("sign", "partial_sign")),
                )
            ).all()
        )
        signed_total = sum(float(e.quantity or 0) for e in evs)
        if evs and signed_total + 1e-6 < float(obj.qty):
            return (
                f"当前部分签收累计数量（{signed_total:g}）不足发运数量（{float(obj.qty):g}），部分签收不能认定全部完成"
            )
    return None


def shipment_ship_readiness_guard(db: Session, obj: Any, user: Any, values: dict[str, Any]) -> str | None:
    """发运边守卫：开关 `shipment.ready_gate_enabled` 打开时，项目有齐套单但全部未人工解锁则提示拦截。"""
    if not settings_svc.flag(db, "shipment.ready_gate_enabled", False):
        return None
    if not obj.project_no:
        return None
    kits = list(db.scalars(select(Kitting).where(Kitting.deleted == 0, Kitting.project_no == obj.project_no)).all())
    if kits and not any(k.status == "ready" for k in kits):
        return f"项目 {obj.project_no} 存在齐套单但均未完成人工确认解锁（B-04），不能发运"
    return None


def enrich_shipments(db: Session, items: list[dict]) -> None:
    """发运列表/详情/导出批量富化：齐套就绪提示、任务完成度、未闭环异常数、运单段数、关联进园车辆数。"""
    if not items:
        return
    ids = [int(it["id"]) for it in items if it.get("id")]
    pnos = [str(it.get("projectNo") or "") for it in items if it.get("projectNo")]
    pids = [int(it["projectId"]) for it in items if it.get("projectId")]

    kits_ready: set[str] = set()
    kits_total: dict[str, int] = {}
    if pnos:
        for k in db.scalars(select(Kitting).where(Kitting.deleted == 0, Kitting.project_no.in_(pnos))).all():
            if k.project_no:
                kits_total[k.project_no] = kits_total.get(k.project_no, 0) + 1
                if k.status == "ready":
                    kits_ready.add(k.project_no)

    unres = unresolved_exceptions_map(db, ids)
    leg_counts: dict[int, int] = {}
    if ids:
        for sid, n in db.execute(
            select(ProjectShipmentLeg.shipment_id, func.count())
            .where(ProjectShipmentLeg.shipment_id.in_(ids), ProjectShipmentLeg.deleted == 0)
            .group_by(ProjectShipmentLeg.shipment_id)
        ).all():
            leg_counts[int(sid)] = int(n)

    freight_counts: dict[int, int] = {}
    if ids:
        for sid, n in db.execute(
            select(VisitorFreight.shipment_id, func.count())
            .where(VisitorFreight.shipment_id.in_(ids), VisitorFreight.deleted == 0)
            .group_by(VisitorFreight.shipment_id)
        ).all():
            if sid:
                freight_counts[int(sid)] = int(n)

    task_stats: dict[int, tuple[int, int]] = {}
    if pids:
        for pid, st, n in db.execute(
            select(ProjectTask.project_id, ProjectTask.status, func.count())
            .where(ProjectTask.project_id.in_(pids), ProjectTask.deleted == 0)
            .group_by(ProjectTask.project_id, ProjectTask.status)
        ).all():
            if pid is None:
                continue
            done, tot = task_stats.get(int(pid), (0, 0))
            task_stats[int(pid)] = (done + (int(n) if st == "done" else 0), tot + int(n))

    for it in items:
        iid = int(it.get("id") or 0)
        pno = str(it.get("projectNo") or "")
        pid = it.get("projectId")
        it["kittingTotal"] = kits_total.get(pno, 0)
        it["kittingReady"] = pno in kits_ready
        tdone, ttot = task_stats.get(int(pid), (0, 0)) if pid else (0, 0)
        it["taskCompletion"] = round(tdone * 100.0 / ttot, 1) if ttot else None
        it["unresolvedExceptionCount"] = len(unres.get(iid, []))
        it["legCount"] = leg_counts.get(iid, 0)
        it["freightCount"] = freight_counts.get(iid, 0)


def related_freights(db: Session, s: ProjectShipment) -> list[dict]:
    rows = list(
        db.scalars(
            select(VisitorFreight)
            .where(VisitorFreight.shipment_id == s.id, VisitorFreight.deleted == 0)
            .order_by(VisitorFreight.id.desc())
        ).all()
    )
    return [
        {
            "id": r.id,
            "freightNo": r.freight_no,
            "plateNo": r.plate_no or "",
            "driverName": r.driver_name or "",
            "shipperCompany": r.shipper_company or "",
            "docDeposited": bool(r.doc_deposited),
            "phoneDeposited": bool(r.phone_deposited),
            "status": r.status or "",
            "goodsName": r.goods_name or "",
        }
        for r in rows
    ]


def related_sample_handovers(db: Session, s: ProjectShipment) -> list[dict]:
    rows = list(
        db.scalars(
            select(VisitorSampleHandover)
            .where(VisitorSampleHandover.shipment_id == s.id, VisitorSampleHandover.deleted == 0)
            .order_by(VisitorSampleHandover.id.desc())
        ).all()
    )
    return [
        {
            "id": r.id,
            "handoverNo": r.handover_no,
            "sampleNo": r.sample_no or "",
            "sampleName": r.sample_name or "",
            "qty": float(r.qty) if r.qty is not None else None,
            "status": r.status or "",
        }
        for r in rows
    ]


def related_prototype_loans(db: Session, s: ProjectShipment) -> list[dict]:
    """只读关联样件借还记录：绝不因运输签收自动核销借还单（按 v6/F06 批复）。"""
    if not s.project_id:
        return []
    rows = list(
        db.scalars(
            select(PrototypeLoan)
            .where(PrototypeLoan.project_id == s.project_id, PrototypeLoan.deleted == 0)
            .order_by(PrototypeLoan.id.desc())
            .limit(50)
        ).all()
    )
    return [
        {
            "id": r.id,
            "loanNo": r.loan_no,
            "prototypeCode": r.prototype_code or "",
            "prototypeName": r.prototype_name or "",
            "borrowerName": r.borrower_name or "",
            "dueDate": r.due_date.isoformat() if r.due_date else "",
            "status": r.status or "",
            "overdue": bool(r.overdue),
        }
        for r in rows
    ]


def link_freight_to_shipment(
    db: Session, s: ProjectShipment, freight_id: int, leg_id: int | None, user: User
) -> VisitorFreight:
    f = db.get(VisitorFreight, int(freight_id))
    if f is None or f.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "货运车辆登记单不存在")
    if leg_id:
        leg = db.get(ProjectShipmentLeg, int(leg_id))
        if leg is None or leg.deleted or leg.shipment_id != s.id:
            raise BizException(R.GENERIC_PARAM, "运单段不属于本发运单")
    f.shipment_id = s.id
    f.leg_id = int(leg_id) if leg_id else f.leg_id
    f.update_by = user.id
    db.flush()
    return f
