"""物料申领单路由（prefix /asset，与资产域同前缀分文件惯例）。"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.asset import material_service as svc
from app.modules.asset.models import MaterialReq, MaterialReqItem
from app.modules.asset.schemas import MaterialReqIn
from app.modules.auth.models import User

router = APIRouter(prefix="/asset", tags=["物料申领"], route_class=EnvelopeRoute)


def _base_stmt():
    return select(MaterialReq).where(MaterialReq.deleted == 0)


@router.get("/material-reqs")
def list_material_reqs(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("asset:materialReq:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        _base_stmt(),
        MaterialReq,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["req_no", "task_no", "project_no", "applicant_name", "remark"],
        filter_cols={"status", "task_id", "project_id", "center", "applicant_id", "source_type", "source_id"},
        range_cols={"create_time"},
        sort_cols={"update_time", "create_time", "id", "req_no", "status"},
        default_sort=("id", "desc"),
    )
    rows = list(db.scalars(stmt).all())
    return {"items": [svc.req_out(db, r, with_items=False) for r in rows], "total": total, "page": page, "size": size}


@router.get("/material-reqs/counts")
def material_req_counts(
    user: User = Depends(require_perm("asset:materialReq:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(MaterialReq.status, func.count()).where(MaterialReq.deleted == 0).group_by(MaterialReq.status)
    ).all()
    counts = {s: int(c) for s, c in rows}
    out = {"all": sum(counts.values())}
    for st in svc.REQ_STATUSES:
        out[st] = counts.get(st, 0)
    return out


@router.get("/material-reqs/{rid}")
def get_material_req(
    rid: int,
    user: User = Depends(require_perm("asset:materialReq:list")),
    db: Session = Depends(get_db),
):
    return svc.req_out(db, svc.load_req(db, rid))


@router.post("/material-reqs", status_code=201)
def create_material_req(
    body: MaterialReqIn,
    request: Request,
    current: User = Depends(require_perm("asset:materialReq:create")),
    db: Session = Depends(get_db),
):
    r = svc.create_material_req(db, body, current)
    audit(db, user_id=current.id, module="asset", action="material_req_create",
          biz_type="material_req", biz_id=r.id, detail={"reqNo": r.req_no})
    db.commit()
    return svc.req_out(db, r)


@router.put("/material-reqs/{rid}")
def update_material_req(
    rid: int,
    body: MaterialReqIn,
    request: Request,
    current: User = Depends(require_perm("asset:materialReq:edit")),
    db: Session = Depends(get_db),
):
    r = svc.load_req(db, rid, lock=True)
    svc.update_material_req(db, r, body, current)
    audit(db, user_id=current.id, module="asset", action="material_req_update",
          biz_type="material_req", biz_id=r.id)
    db.commit()
    return svc.req_out(db, r)


@router.delete("/material-reqs/{rid}")
def delete_material_req(
    rid: int,
    current: User = Depends(require_perm("asset:materialReq:delete")),
    db: Session = Depends(get_db),
):
    r = svc.load_req(db, rid, lock=True)
    if r.status not in ("draft", "rejected"):
        raise BizException(R.GENERIC_PARAM, "仅草稿或已驳回申领单可删除")
    for it in db.scalars(
        select(MaterialReqItem).where(MaterialReqItem.req_id == r.id, MaterialReqItem.deleted == 0)
    ).all():
        recycle.soft_delete(db, MaterialReqItem, it, user=current, module="asset", resource="MaterialReqItem")
    recycle.soft_delete(db, MaterialReq, r, user=current, module="asset", resource="MaterialReq")
    audit(db, user_id=current.id, module="asset", action="material_req_delete",
          biz_type="material_req", biz_id=rid)
    db.commit()
    return None


@router.post("/material-reqs/{rid}/submit")
def submit_material_req(
    rid: int,
    request: Request,
    current: User = Depends(require_perm("asset:materialReq:submit")),
    db: Session = Depends(get_db),
):
    r = svc.load_req(db, rid, lock=True)
    svc.submit_material_req(db, r, current)
    audit(db, user_id=current.id, module="asset", action="material_req_submit",
          biz_type="material_req", biz_id=rid, detail={"status": r.status})
    db.commit()
    return svc.req_out(db, r)


@router.post("/material-reqs/{rid}/cancel")
def cancel_material_req(
    rid: int,
    current: User = Depends(require_perm("asset:materialReq:edit")),
    db: Session = Depends(get_db),
):
    r = svc.load_req(db, rid, lock=True)
    if r.status not in ("draft", "approved", "partial_issued"):
        raise BizException(R.GENERIC_PARAM, "当前状态不允许取消")
    if r.status == "partial_issued":
        raise BizException(R.GENERIC_PARAM, "已部分出库的申领单不能取消，如需补余量请联系库房核对")
    r.status = "cancelled"
    r.version = (r.version or 0) + 1
    db.flush()
    audit(db, user_id=current.id, module="asset", action="material_req_cancel",
          biz_type="material_req", biz_id=rid)
    db.commit()
    return svc.req_out(db, r)


@router.post("/material-reqs/{rid}/create-outbound")
def create_outbound(
    rid: int,
    current: User = Depends(require_perm("asset:materialReq:edit")),
    db: Session = Depends(get_db),
):
    r = svc.load_req(db, rid, lock=True)
    order, created = svc.create_outbound_for_req(db, r, current)
    audit(db, user_id=current.id, module="asset", action="material_req_outbound",
          biz_type="material_req", biz_id=rid, detail={"orderNo": order.order_no, "created": created})
    db.commit()
    return {"stockOrderId": order.id, "orderNo": order.order_no, "created": created}


@router.post("/material-reqs/{rid}/to-purchase-request")
def to_purchase_request(
    rid: int,
    current: User = Depends(require_perm("procurement:request:create")),
    db: Session = Depends(get_db),
):
    """把申领单未满足部分转为采购申请草稿（B-02：只生成草稿待办，不提交/不自动审批）。"""
    from app.modules.procurement.models import PurchaseRequest, PurchaseRequestItem

    r = svc.load_req(db, rid, lock=True)
    marker = f"[来源申领单 {r.req_no}]"
    existing = db.scalar(
        select(PurchaseRequest).where(
            PurchaseRequest.deleted == 0,
            PurchaseRequest.demand_source == "kitting_gap",
            PurchaseRequest.remark.like(f"%{marker}%"),
        ).order_by(PurchaseRequest.id.desc()).limit(1)
    )
    if existing and existing.status == "draft":
        return {"requestId": existing.id, "requestNo": existing.request_no or "", "created": False}

    items = list(
        db.scalars(
            select(MaterialReqItem).where(MaterialReqItem.req_id == r.id, MaterialReqItem.deleted == 0)
        ).all()
    )
    pr = PurchaseRequest(
        request_no=None,
        title=f"缺料采购申请（来源 {r.req_no}）",
        task_id=r.task_id,
        task_no=r.task_no or "",
        task_name="",
        purchase_method="",
        budget_amount=None,
        reason=f"任务物料申领缺口补料（来源申领单 {r.req_no}）",
        remark=f"{marker} 自动生成采购申请草稿，请采购部核实库存后提交审批。",
        status="draft",
        demand_source="kitting_gap",
        project_id=r.project_id,
        create_by=current.id,
        update_by=current.id,
    )
    db.add(pr)
    db.flush()
    added = 0
    for it in items:
        remain = float(it.req_qty or 0) - float(it.issued_qty or 0)
        if remain <= 0.0001:
            continue
        db.add(
            PurchaseRequestItem(
                request_id=pr.id,
                item_name=it.item_name,
                spec=it.spec or "",
                unit=it.unit or "",
                quantity=round(remain, 2),
                estimate_price=None,
                remark=it.purpose or "",
            )
        )
        added += 1
    if added == 0:
        raise BizException(R.GENERIC_PARAM, "申领明细已全部发料，无缺口可转采购")
    db.flush()
    audit(db, user_id=current.id, module="procurement", action="purchase_request_from_shortage",
          biz_type="pur_request", biz_id=pr.id, detail={"materialReqId": r.id, "reqNo": r.req_no})
    db.commit()
    return {"requestId": pr.id, "requestNo": pr.request_no or "", "created": True}
