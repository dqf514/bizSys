"""采购路由 /api/v1/procurement：申请 / 合同（会签）/ 出入库。"""

from datetime import datetime
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.data_scope import scope_extra_where
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_any_perm, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.approval import service as approval_svc
from app.modules.auth.models import User
from app.modules.procurement import schemas as S
from app.modules.procurement import service as svc
from app.modules.procurement.models import (
    PurchaseContract,
    PurchaseRequest,
    PurchaseRequestItem,
    StockOrder,
    StockOrderItem,
    TenderProject,
)
from app.services.excel import export_xlsx_styled, now_filename
from app.services.numbering import next_no

router = APIRouter(prefix="/procurement", tags=["procurement"], route_class=EnvelopeRoute)

STATUS_CN = {
    "draft": "草稿",
    "approving": "审批中",
    "approved": "已通过",
    "rejected": "已驳回",
    "voided": "已作废",
}
STOCK_STATUS_CN = {"registered": "已登记", "confirmed": "已确认"}
ORDER_TYPE_CN = {"in": "入库", "out": "出库"}
SOURCE_TYPE_CN = {"": "采购", "purchase": "采购", "sample": "样品"}

REQUEST_EXPORT_COLS = [
    {"key": "requestNo", "label": "申请编号", "width": 18},
    {"key": "title", "label": "申请标题", "width": 32},
    {"key": "taskNo", "label": "关联任务", "width": 16},
    {"key": "purchaseMethod", "label": "采购方式", "width": 12},
    {"key": "budgetAmount", "label": "预算金额(元)", "width": 14},
    {"key": "expectDate", "label": "期望到货", "width": 12},
    {"key": "status", "label": "状态", "width": 10},
    {"key": "createTime", "label": "创建时间", "width": 19},
]

CONTRACT_EXPORT_COLS = [
    {"key": "contractNo", "label": "合同编号", "width": 18},
    {"key": "name", "label": "合同名称", "width": 32},
    {"key": "supplierName", "label": "供应商", "width": 28},
    {"key": "requestNo", "label": "来源申请", "width": 16},
    {"key": "amount", "label": "金额(元)", "width": 14},
    {"key": "signDate", "label": "签订日期", "width": 12},
    {"key": "handlerName", "label": "经办人", "width": 10},
    {"key": "status", "label": "状态", "width": 10},
    {"key": "createTime", "label": "创建时间", "width": 19},
]

STOCK_EXPORT_COLS = [
    {"key": "orderNo", "label": "单号", "width": 18},
    {"key": "orderType", "label": "类型", "width": 8},
    {"key": "sourceType", "label": "来源", "width": 8},
    {"key": "sourceRef", "label": "来源单据", "width": 26},
    {"key": "contractNo", "label": "采购合同", "width": 18},
    {"key": "warehouse", "label": "仓库", "width": 12},
    {"key": "orderDate", "label": "出入库日期", "width": 12},
    {"key": "handlerName", "label": "经办人", "width": 10},
    {"key": "status", "label": "状态", "width": 10},
    {"key": "createTime", "label": "创建时间", "width": 19},
]


def _t(v) -> str:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return v or ""


def _d(v) -> str:
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    return v or ""


def _check_version(obj, version: int | None) -> None:
    if version is not None and version != obj.version:
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK)


# ---------------- 采购申请 ----------------


def _request_out(r: PurchaseRequest) -> dict:
    return {
        "id": r.id,
        "requestNo": r.request_no or "",
        "title": r.title,
        "taskId": r.task_id,
        "taskNo": r.task_no,
        "taskName": r.task_name,
        "purchaseMethod": r.purchase_method,
        "budgetAmount": float(r.budget_amount) if r.budget_amount is not None else None,
        "expectDate": _d(r.expect_date),
        "reason": r.reason or "",
        "remark": r.remark or "",
        "status": r.status,
        "statusText": STATUS_CN.get(r.status, r.status),
        "flowInstanceId": r.flow_instance_id,
        "items": [
            {
                "id": i.id,
                "itemName": i.item_name,
                "spec": i.spec,
                "unit": i.unit,
                "quantity": float(i.quantity),
                "estimatePrice": float(i.estimate_price) if i.estimate_price is not None else None,
                "remark": i.remark,
            }
            for i in (r.items or [])
            if not i.deleted
        ],
        "version": r.version,
        "createTime": _t(r.create_time),
        "updateTime": _t(r.update_time),
    }


def _request_apply(r: PurchaseRequest, body: S.PurchaseRequestIn, db: Session) -> None:
    r.title = body.title
    if body.task_id:
        r.task_no, r.task_name = svc.load_task(db, body.task_id)
        r.task_id = body.task_id
    else:
        r.task_id = None
        r.task_no = ""
        r.task_name = ""
    r.purchase_method = body.purchase_method
    r.budget_amount = body.budget_amount
    r.expect_date = body.expect_date
    r.reason = body.reason
    r.remark = body.remark
    r.items = [
        PurchaseRequestItem(
            item_name=i.item_name,
            spec=i.spec,
            unit=i.unit,
            quantity=i.quantity,
            estimate_price=i.estimate_price,
            remark=i.remark,
        )
        for i in body.items
    ]


def _request_filtered(db: Session, request: Request, page: PageParams):
    stmt = select(PurchaseRequest)
    return apply_list_filters(
        stmt,
        PurchaseRequest,
        request.query_params,
        db,
        page,
        search_cols=["title", "request_no", "task_no", "task_name"],
        filter_cols={"status", "task_id", "purchase_method"},
        range_cols={"expect_date", "create_time"},
        sort_cols={
            "update_time", "create_time", "id", "request_no", "title",
            "budget_amount", "expect_date", "status", "purchase_method",
        },
    )


@router.get("/price-reference")
def price_reference(
    itemName: str = Query("", max_length=255),
    price: float | None = Query(None, ge=0),
    current: User = Depends(require_perm("procurement:request:list")),
    db: Session = Depends(get_db),
):
    """采购价格参考：同品名历史均价/区间/最近价（纯计算）+ AI 偏离点评（功能关闭时仅无点评）。"""
    from app.modules.procurement import ai_price_ref

    return ai_price_ref.price_reference(db, current, itemName, price)


@router.get("/requests")
def list_requests(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("procurement:request:list")),
    db: Session = Depends(get_db),
):
    stmt, total = _request_filtered(db, request, PageParams(page=page, size=size))
    rows = db.scalars(stmt).all()
    return {"items": [_request_out(r) for r in rows], "total": total, "page": page, "size": size}


@router.get("/requests/counts")
def request_counts(
    user: User = Depends(require_perm("procurement:request:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(PurchaseRequest.status, func.count())
        .where(PurchaseRequest.deleted == 0, *scope_extra_where(PurchaseRequest, db))
        .group_by(PurchaseRequest.status)
    ).all()
    data = {s: 0 for s in ("draft", "approving", "approved", "rejected", "voided")}
    data.update({s: n for s, n in rows if s in data})
    data["all"] = sum(data.values())
    return data


@router.get("/requests/{rid}")
def get_request(
    rid: int,
    user: User = Depends(require_perm("procurement:request:list")),
    db: Session = Depends(get_db),
):
    r = db.get(PurchaseRequest, rid)
    if not r or r.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    data = _request_out(r)
    data["timeline"] = approval_svc.timeline(db, "purchase_request", rid)["records"]
    contract = db.scalar(
        select(PurchaseContract).where(PurchaseContract.request_id == rid, PurchaseContract.deleted == 0).limit(1)
    )
    data["contractId"] = contract.id if contract else None
    data["contractNo"] = (contract.contract_no or "") if contract else ""
    data["contractStatus"] = contract.status if contract else ""
    return data


@router.post("/requests", status_code=201)
def create_request(
    body: S.PurchaseRequestIn,
    current: User = Depends(require_perm("procurement:request:create")),
    db: Session = Depends(get_db),
):
    r = PurchaseRequest(request_no=None, create_by=current.id, status="draft")
    _request_apply(r, body, db)
    db.add(r)
    db.flush()
    audit(
        db, user_id=current.id, module="procurement", action="purchase_request_create",
        biz_type="purchase_request", biz_id=r.id,
    )
    db.commit()
    return _request_out(r)


@router.put("/requests/{rid}")
def update_request(
    rid: int,
    body: S.PurchaseRequestIn,
    current: User = Depends(require_perm("procurement:request:edit")),
    db: Session = Depends(get_db),
):
    r = db.get(PurchaseRequest, rid)
    if not r or r.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    svc.check_editable(r.status)
    _check_version(r, body.version)
    _request_apply(r, body, db)
    r.version += 1
    r.update_by = current.id
    r.update_time = datetime.now()
    audit(
        db, user_id=current.id, module="procurement", action="purchase_request_update",
        biz_type="purchase_request", biz_id=rid,
    )
    db.commit()
    return _request_out(r)


@router.delete("/requests/{rid}")
def delete_request(
    rid: int,
    current: User = Depends(require_perm("procurement:request:delete")),
    db: Session = Depends(get_db),
):
    r = db.get(PurchaseRequest, rid)
    if not r or r.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if r.status != "draft":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "仅草稿申请可删除")
    recycle.soft_delete(db, PurchaseRequest, r, user=current, module="procurement", resource="PurchaseRequest")
    r.update_time = datetime.now()
    audit(
        db, user_id=current.id, module="procurement", action="purchase_request_delete",
        biz_type="purchase_request", biz_id=rid,
    )
    db.commit()
    return None


@router.post("/requests/{rid}/submit")
def submit_request(
    rid: int,
    body: S.SubmitIn | None = None,
    current: User = Depends(require_perm("procurement:request:submit")),
    db: Session = Depends(get_db),
):
    r = db.get(PurchaseRequest, rid, with_for_update=True)  # 锁行：并发提交审批只放行一个
    if not r or r.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if r.status not in ("draft", "rejected"):
        raise BizException(R.PROCUREMENT_INVALID_STATE, "仅草稿/已驳回申请可提交审批")
    if not [i for i in (r.items or []) if not i.deleted]:
        raise BizException(R.GENERIC_PARAM, "采购明细不能为空，不能提交审批")
    if not r.request_no:
        # 提交即发放正式编号；驳回/撤回后重提沿用
        r.request_no = next_no(db, "purchase_request")
        db.flush()
    # 先置审批中再开实例（P0-2 同口径）：同步完成的实例不会丢回写、申请单不会卡 approving。
    r.status = "approving"
    r.version += 1
    r.update_time = datetime.now()
    db.flush()
    inst = approval_svc.start(
        db,
        biz_type="purchase_request",
        biz_id=r.id,
        definition_code="purchase_request_approve",
        title=f"{r.request_no} {r.title}",
        initiator=current,
        form_snapshot=svc.form_snapshot(r),
        variables={
            "budget_amount": float(r.budget_amount) if r.budget_amount is not None else 0,
            "purchase_method": r.purchase_method,
            "task_no": r.task_no,
        },
    )
    r.flow_instance_id = inst.id  # 同步完成时回写处理器已写过（同值），此处兜底
    db.flush()
    audit(
        db,
        user_id=current.id,
        module="procurement",
        action="purchase_request_submit",
        biz_type="purchase_request",
        biz_id=rid,
        detail={"instanceId": inst.id, "comment": body.comment if body else ""},
    )
    db.commit()
    return _request_out(r)


@router.post("/requests/{rid}/urge")
def urge_request(
    rid: int,
    current: User = Depends(require_perm("procurement:request:list")),
    db: Session = Depends(get_db),
):
    """催办（FB202612150017 #17④）：给当前全部待办审批人各写一条站内通知，不改变流程状态。

    谁可以催：**发起人本人**，或持有 `procurement:request:edit` / `oa:admin:handle` / 超管
    （与 OA 管理侧催办同权）。此前催办只有 OA 单据有、且仅管理侧 —— 采购发起人必须
    切到审批中心才能催，业务页没有入口。
    """
    from app.common import notify as notify_svc  # noqa: PLC0415
    from app.modules.approval.models import ApprovalInstance, ApprovalTask  # noqa: PLC0415

    r = db.get(PurchaseRequest, rid)
    if not r or r.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    perms = set(getattr(current, "perm_codes", None) or [])
    roles = set(getattr(current, "role_codes", None) or [])
    if not (
        r.create_by == current.id
        or "procurement:request:edit" in perms
        or "oa:admin:handle" in perms
        or "super" in roles
    ):
        raise BizException(R.AUTH_FORBIDDEN, "仅发起人或管理人员可催办", http_status=403)
    if r.status != "approving" or not r.flow_instance_id:
        raise BizException(R.PROCUREMENT_INVALID_STATE, "仅审批中的申请可催办")
    flow = db.get(ApprovalInstance, r.flow_instance_id)
    if not flow or flow.deleted or flow.status != "running":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "审批流程不在处理中")
    tasks = db.scalars(
        select(ApprovalTask).where(
            ApprovalTask.instance_id == flow.id,
            ApprovalTask.status == "pending",
            ApprovalTask.deleted == 0,
        )
    ).all()
    if not tasks:
        raise BizException(R.APPROVAL_NO_TODO, "当前无待办审批人")
    no = r.request_no or f"#{r.id}"
    urged = notify_svc.notify(
        db,
        [t.assignee_id for t in tasks],
        f"催办：{no} {r.title}",
        f"采购申请已滞留，请尽快处理（当前节点：{tasks[0].node_name or '审批'}）。",
        biz_type="purchase_request",
        biz_id=r.id,
        link="/procurement/requests",
    )
    audit(
        db,
        user_id=current.id,
        module="procurement",
        action="purchase_request_urge",
        biz_type="purchase_request",
        biz_id=rid,
        detail={"requestNo": no, "urged": urged},
    )
    db.commit()
    return {"requestId": r.id, "urged": urged}


@router.post("/requests/{rid}/void")
def void_request(
    rid: int,
    current: User = Depends(require_perm("procurement:request:edit")),
    db: Session = Depends(get_db),
):
    r = db.get(PurchaseRequest, rid)
    if not r or r.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if r.status == "approving":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "审批中申请不能作废，请先撤回")
    if r.status == "voided":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "申请已作废")
    # P1-48①：旧实现只拦 approving / voided —— 已批准的申请可被直接作废，
    # 下游已生成的采购合同 / 招标项目随之悬空。作废前必须校验下游单据。
    if db.scalar(
        select(PurchaseContract.id)
        .where(PurchaseContract.request_id == rid, PurchaseContract.deleted == 0)
        .limit(1)
    ):
        raise BizException(R.PROCUREMENT_INVALID_STATE, "该申请已生成采购合同，不能作废（请先作废合同）")
    if db.scalar(
        select(TenderProject.id).where(TenderProject.request_id == rid, TenderProject.deleted == 0).limit(1)
    ):
        raise BizException(R.PROCUREMENT_INVALID_STATE, "该申请已关联招标项目，不能作废")
    r.status = "voided"
    r.version += 1
    r.update_time = datetime.now()
    audit(
        db, user_id=current.id, module="procurement", action="purchase_request_void",
        biz_type="purchase_request", biz_id=rid,
    )
    db.commit()
    return _request_out(r)


@router.post("/requests/{rid}/generate-contract", status_code=201)
def generate_contract(
    rid: int,
    body: S.GenerateContractIn,
    current: User = Depends(require_perm("procurement:contract:create")),
    db: Session = Depends(get_db),
):
    """已批准申请 → 采购合同草稿（幂等：一申请一合同，已生成则返回现有合同）。"""
    r = db.get(PurchaseRequest, rid)
    if not r or r.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if r.status != "approved":
        raise BizException(R.PROCUREMENT_REQUEST_NOT_APPROVED)
    existing = db.scalar(
        select(PurchaseContract).where(PurchaseContract.request_id == rid, PurchaseContract.deleted == 0).limit(1)
    )
    if existing:
        return _contract_out(existing)
    supplier_name = svc.load_supplier_name(db, body.supplier_id)
    c = PurchaseContract(
        contract_no=None,
        name=body.name or f"{r.title}采购合同",
        request_id=r.id,
        request_no=r.request_no or "",
        supplier_id=body.supplier_id,
        supplier_name=supplier_name,
        amount=body.amount if body.amount is not None else r.budget_amount,
        pay_cycle=body.pay_cycle,
        delivery=body.delivery,
        handler_id=current.id,
        handler_name=current.name or current.username,
        remark=body.remark,
        status="draft",
        create_by=current.id,
    )
    db.add(c)
    db.flush()
    audit(
        db,
        user_id=current.id,
        module="procurement",
        action="purchase_contract_generate",
        biz_type="purchase_contract",
        biz_id=c.id,
        detail={"requestId": rid},
    )
    db.commit()
    return _contract_out(c)


@router.post("/requests/export")
def export_requests(
    request: Request,
    current: User = Depends(require_perm("procurement:request:list:export")),
    db: Session = Depends(get_db),
):
    stmt, _ = _request_filtered(db, request, SimpleNamespace(page=1, size=100_000))
    rows = []
    for r in db.scalars(stmt).all():
        item = _request_out(r)
        item["status"] = STATUS_CN.get(r.status, r.status)
        rows.append(item)
    payload = export_xlsx_styled(rows, REQUEST_EXPORT_COLS, "purchase_requests")
    audit(
        db,
        user_id=current.id,
        module="procurement",
        action="purchase_request_export",
        detail={"count": len(rows)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('purchase_requests')}"},
    )


# ---------------- 采购合同 ----------------


def _contract_out(c: PurchaseContract) -> dict:
    return {
        "id": c.id,
        "contractNo": c.contract_no or "",
        "name": c.name,
        "requestId": c.request_id,
        "requestNo": c.request_no,
        "supplierId": c.supplier_id,
        "supplierName": c.supplier_name,
        "amount": float(c.amount) if c.amount is not None else None,
        "signDate": _d(c.sign_date),
        "startDate": _d(c.start_date),
        "endDate": _d(c.end_date),
        "payCycle": c.pay_cycle,
        "delivery": c.delivery,
        "handlerId": c.handler_id,
        "handlerName": c.handler_name,
        "remark": c.remark or "",
        "status": c.status,
        "statusText": STATUS_CN.get(c.status, c.status),
        "flowInstanceId": c.flow_instance_id,
        "version": c.version,
        "createTime": _t(c.create_time),
        "updateTime": _t(c.update_time),
    }


def _contract_apply(c: PurchaseContract, body: S.PurchaseContractIn, supplier_name: str, db: Session) -> None:
    c.name = body.name
    if body.request_id:
        r = db.get(PurchaseRequest, body.request_id)
        if not r or r.deleted:
            raise BizException(R.GENERIC_NOT_FOUND, "来源采购申请不存在")
        c.request_id = r.id
        c.request_no = r.request_no or ""
    else:
        c.request_id = None
        c.request_no = ""
    c.supplier_id = body.supplier_id
    c.supplier_name = supplier_name
    c.amount = body.amount
    c.sign_date = body.sign_date
    c.start_date = body.start_date
    c.end_date = body.end_date
    c.pay_cycle = body.pay_cycle
    c.delivery = body.delivery
    c.handler_id = body.handler_id
    c.handler_name = body.handler_name
    c.remark = body.remark


def _contract_filtered(db: Session, request: Request, page: PageParams):
    stmt = select(PurchaseContract)
    return apply_list_filters(
        stmt,
        PurchaseContract,
        request.query_params,
        db,
        page,
        search_cols=["name", "contract_no", "supplier_name", "request_no"],
        filter_cols={"status", "supplier_id", "request_id"},
        range_cols={"sign_date", "create_time"},
        sort_cols={
            "update_time", "create_time", "id", "contract_no", "name",
            "supplier_name", "amount", "sign_date", "status",
        },
    )


@router.get("/contracts")
def list_contracts(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("procurement:contract:list")),
    db: Session = Depends(get_db),
):
    stmt, total = _contract_filtered(db, request, PageParams(page=page, size=size))
    rows = db.scalars(stmt).all()
    return {"items": [_contract_out(c) for c in rows], "total": total, "page": page, "size": size}


@router.get("/contracts/counts")
def contract_counts(
    user: User = Depends(require_perm("procurement:contract:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(PurchaseContract.status, func.count())
        .where(PurchaseContract.deleted == 0, *scope_extra_where(PurchaseContract, db))
        .group_by(PurchaseContract.status)
    ).all()
    data = {s: 0 for s in ("draft", "approving", "approved", "rejected", "voided")}
    data.update({s: n for s, n in rows if s in data})
    data["all"] = sum(data.values())
    return data


@router.get("/contracts/{cid}")
def get_contract(
    cid: int,
    user: User = Depends(require_perm("procurement:contract:list")),
    db: Session = Depends(get_db),
):
    c = db.get(PurchaseContract, cid)
    if not c or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    data = _contract_out(c)
    data["timeline"] = approval_svc.timeline(db, "purchase_contract", cid)["records"]
    orders = db.scalars(
        select(StockOrder)
        .where(StockOrder.contract_id == cid, StockOrder.deleted == 0)
        .order_by(StockOrder.id.desc())
    ).all()
    data["stockOrders"] = [
        {"id": o.id, "orderNo": o.order_no, "orderType": o.order_type, "status": o.status} for o in orders
    ]
    return data


@router.post("/contracts", status_code=201)
def create_contract(
    body: S.PurchaseContractIn,
    current: User = Depends(require_perm("procurement:contract:create")),
    db: Session = Depends(get_db),
):
    supplier_name = svc.load_supplier_name(db, body.supplier_id)
    c = PurchaseContract(contract_no=None, create_by=current.id, status="draft")
    _contract_apply(c, body, supplier_name, db)
    if not c.handler_id:
        c.handler_id = current.id
        c.handler_name = c.handler_name or current.name or current.username
    db.add(c)
    db.flush()
    audit(
        db, user_id=current.id, module="procurement", action="purchase_contract_create",
        biz_type="purchase_contract", biz_id=c.id,
    )
    db.commit()
    return _contract_out(c)


@router.put("/contracts/{cid}")
def update_contract(
    cid: int,
    body: S.PurchaseContractIn,
    current: User = Depends(require_perm("procurement:contract:edit")),
    db: Session = Depends(get_db),
):
    c = db.get(PurchaseContract, cid)
    if not c or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    svc.check_editable(c.status)
    _check_version(c, body.version)
    supplier_name = svc.load_supplier_name(db, body.supplier_id)
    _contract_apply(c, body, supplier_name, db)
    c.version += 1
    c.update_by = current.id
    c.update_time = datetime.now()
    audit(
        db, user_id=current.id, module="procurement", action="purchase_contract_update",
        biz_type="purchase_contract", biz_id=cid,
    )
    db.commit()
    return _contract_out(c)


@router.delete("/contracts/{cid}")
def delete_contract(
    cid: int,
    current: User = Depends(require_perm("procurement:contract:delete")),
    db: Session = Depends(get_db),
):
    c = db.get(PurchaseContract, cid)
    if not c or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if c.status != "draft":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "仅草稿合同可删除")
    recycle.soft_delete(db, PurchaseContract, c, user=current, module="procurement", resource="PurchaseContract")
    c.update_time = datetime.now()
    audit(
        db, user_id=current.id, module="procurement", action="purchase_contract_delete",
        biz_type="purchase_contract", biz_id=cid,
    )
    db.commit()
    return None


@router.post("/contracts/{cid}/submit")
def submit_contract(
    cid: int,
    body: S.SubmitIn | None = None,
    current: User = Depends(require_perm("procurement:contract:submit")),
    db: Session = Depends(get_db),
):
    c = db.get(PurchaseContract, cid, with_for_update=True)
    if not c or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if c.status not in ("draft", "rejected"):
        raise BizException(R.PROCUREMENT_INVALID_STATE, "仅草稿/已驳回合同可提交审批")
    if not c.amount:
        raise BizException(R.GENERIC_PARAM, "合同金额必填，不能提交审批")
    if not c.contract_no:
        c.contract_no = next_no(db, "purchase_contract")
        db.flush()
    # 先置审批中再开实例（P0-2 同口径）：同步完成的实例不会丢回写、合同不会卡 approving。
    c.status = "approving"
    c.version += 1
    c.update_time = datetime.now()
    db.flush()
    inst = approval_svc.start(
        db,
        biz_type="purchase_contract",
        biz_id=c.id,
        definition_code="purchase_contract_approve",
        title=f"{c.contract_no} {c.name}",
        initiator=current,
        form_snapshot=svc.form_snapshot(c),
        variables={
            "amount": float(c.amount),
            "supplier_name": c.supplier_name,
            "request_no": c.request_no,
        },
    )
    c.flow_instance_id = inst.id  # 同步完成时回写处理器已写过（同值），此处兜底
    db.flush()
    audit(
        db,
        user_id=current.id,
        module="procurement",
        action="purchase_contract_submit",
        biz_type="purchase_contract",
        biz_id=cid,
        detail={"instanceId": inst.id, "comment": body.comment if body else ""},
    )
    db.commit()
    return _contract_out(c)


@router.post("/contracts/{cid}/void")
def void_contract(
    cid: int,
    current: User = Depends(require_perm("procurement:contract:edit")),
    db: Session = Depends(get_db),
):
    c = db.get(PurchaseContract, cid)
    if not c or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if c.status == "approving":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "审批中合同不能作废，请先撤回")
    if c.status == "voided":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "合同已作废")
    # P1-48①：已批准的合同若已挂出入库单 / 已由定标生成，不允许直接作废
    if db.scalar(select(StockOrder.id).where(StockOrder.contract_id == cid, StockOrder.deleted == 0).limit(1)):
        raise BizException(R.PROCUREMENT_INVALID_STATE, "该合同已挂出入库单，不能作废")
    if db.scalar(
        select(TenderProject.id).where(TenderProject.contract_id == cid, TenderProject.deleted == 0).limit(1)
    ):
        raise BizException(R.PROCUREMENT_INVALID_STATE, "该合同由定标生成，不能作废")
    c.status = "voided"
    c.version += 1
    c.update_time = datetime.now()
    audit(
        db, user_id=current.id, module="procurement", action="purchase_contract_void",
        biz_type="purchase_contract", biz_id=cid,
    )
    db.commit()
    return _contract_out(c)


@router.post("/contracts/export")
def export_contracts(
    request: Request,
    current: User = Depends(require_perm("procurement:contract:list:export")),
    db: Session = Depends(get_db),
):
    stmt, _ = _contract_filtered(db, request, SimpleNamespace(page=1, size=100_000))
    rows = []
    for c in db.scalars(stmt).all():
        item = _contract_out(c)
        item["status"] = STATUS_CN.get(c.status, c.status)
        rows.append(item)
    payload = export_xlsx_styled(rows, CONTRACT_EXPORT_COLS, "purchase_contracts")
    audit(
        db,
        user_id=current.id,
        module="procurement",
        action="purchase_contract_export",
        detail={"count": len(rows)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('purchase_contracts')}"},
    )


# ---------------- 出入库 ----------------


def _stock_source_info(db: Session, orders: list[StockOrder]) -> dict[int, dict]:
    """order_id -> 样品来源信息（样品编号/名称/VIN + 所属任务）；仅 source_type=sample 的单据。"""
    ids = [o.source_id for o in orders if o.source_type == "sample" and o.source_id]
    if not ids:
        return {}
    from app.modules.task.models import Task, TaskSample

    rows = db.execute(
        select(TaskSample, Task).join(Task, Task.id == TaskSample.task_id).where(TaskSample.id.in_(ids))
    ).all()
    by_sample = {
        s.id: {
            "sampleNo": s.sample_no or "",
            "sampleName": s.name,
            "vin": s.vin or "",
            "taskId": t.id,
            "taskNo": t.task_no or "",
            "taskName": t.task_name,
        }
        for s, t in rows
    }
    return {o.id: by_sample.get(o.source_id, {}) for o in orders if o.source_type == "sample" and o.source_id}


def _stock_out(o: StockOrder, source: dict | None = None) -> dict:
    return {
        "id": o.id,
        "orderNo": o.order_no,
        "orderType": o.order_type,
        "orderTypeText": ORDER_TYPE_CN.get(o.order_type, o.order_type),
        "sourceType": o.source_type or "purchase",
        "sourceTypeText": SOURCE_TYPE_CN.get(o.source_type or "purchase", o.source_type),
        "sourceId": o.source_id,
        "contractId": o.contract_id,
        "contractNo": o.contract_no,
        "contractName": o.contract_name,
        "warehouse": o.warehouse,
        "warehouseId": o.warehouse_id,
        "warehouseName": o.warehouse_name or "",
        "handlerId": o.handler_id,
        "handlerName": o.handler_name,
        "orderDate": _d(o.order_date),
        "remark": o.remark or "",
        "status": o.status,
        "statusText": STOCK_STATUS_CN.get(o.status, o.status),
        "items": [
            {
                "id": i.id,
                "itemId": i.item_id,
                "itemCode": i.item_code or "",
                "itemName": i.item_name,
                "spec": i.spec,
                "unit": i.unit,
                "quantity": float(i.quantity),
                "price": float(i.price) if i.price is not None else None,
                "remark": i.remark,
            }
            for i in (o.items or [])
            if not i.deleted
        ],
        "version": o.version,
        "createTime": _t(o.create_time),
        "updateTime": _t(o.update_time),
        **(source or {}),
    }


def _assert_stock_in_within_contract(db: Session, o: StockOrder, body: S.StockOrderIn) -> None:
    """P1-48②：入库量不得超过采购量（按「品名 + 规格」软匹配累计）。

    `StockOrderItem` 与 `PurchaseRequestItem` 之间**没有外键**（只有品名 / 规格 / 单位文本），
    旧实现完全不校验入库数量，同一合同可无限次入库。这里按 (item_name, spec) 软匹配，
    累计同一合同下**全部入库单**的数量后与采购申请行比对。

    根治方案是给 `pur_stock_item` 加 `request_item_id` 外键 + 累计量校验（见报告「需要的迁移」）。
    已知边界：合同未挂采购申请（`request_id` 为空）时没有可比对的采购量，此处不拦。
    """
    if o.order_type != "in" or not body.contract_id:
        return
    c = db.get(PurchaseContract, body.contract_id)
    if c is None or c.deleted or not c.request_id:
        return
    req = db.get(PurchaseRequest, c.request_id)
    if req is None or req.deleted:
        return
    limits: dict[tuple[str, str], float] = {}
    for it in req.items or []:
        if it.deleted:
            continue
        key = ((it.item_name or "").strip(), (it.spec or "").strip())
        limits[key] = limits.get(key, 0.0) + float(it.quantity or 0)
    if not limits:
        return
    rows = db.execute(
        select(
            StockOrderItem.item_name,
            StockOrderItem.spec,
            func.coalesce(func.sum(StockOrderItem.quantity), 0),
        )
        .join(StockOrder, StockOrder.id == StockOrderItem.order_id)
        .where(
            StockOrder.contract_id == c.id,
            StockOrder.order_type == "in",
            StockOrder.deleted == 0,
            StockOrderItem.deleted == 0,
        )
        .group_by(StockOrderItem.item_name, StockOrderItem.spec)
    ).all()
    done: dict[tuple[str, str], float] = {
        ((n or "").strip(), (s or "").strip()): float(q or 0) for n, s, q in rows
    }
    # 跨入口防重复入库（0.101.0）：同一采购合同若同时走过资产线「到货验收」合格入库（ast_receipt），
    # 已合格入库数量同样占用采购量上限，避免「采购管理出入库」再入一次导致库存翻倍。
    from app.modules.asset.models import PurchaseOrder as AssetPurchaseOrder
    from app.modules.asset.models import Receipt, ReceiptItem

    receipt_rows = db.execute(
        select(
            ReceiptItem.item_name,
            ReceiptItem.spec,
            func.coalesce(func.sum(ReceiptItem.qualified_qty), 0),
        )
        .select_from(ReceiptItem)
        .join(Receipt, Receipt.id == ReceiptItem.receipt_id)
        .join(AssetPurchaseOrder, AssetPurchaseOrder.id == Receipt.order_id)
        .where(
            AssetPurchaseOrder.contract_id == c.id,
            AssetPurchaseOrder.deleted == 0,
            Receipt.deleted == 0,
            Receipt.status.in_(("accepted", "partial")),
            ReceiptItem.deleted == 0,
        )
        .group_by(ReceiptItem.item_name, ReceiptItem.spec)
    ).all()
    for n, spec_txt, qty in receipt_rows:
        key = ((n or "").strip(), (spec_txt or "").strip())
        if key in limits:
            done[key] = done.get(key, 0.0) + float(qty or 0.0)
    if o.id:
        # 编辑场景：本单旧明细此刻还在库里，先减掉再叠加新值
        for it in o.items or []:
            if it.deleted:
                continue
            key = ((it.item_name or "").strip(), (it.spec or "").strip())
            done[key] = done.get(key, 0.0) - float(it.quantity or 0)
    for it in body.items:
        key = ((it.item_name or "").strip(), (it.spec or "").strip())
        if key not in limits:
            continue
        done[key] = done.get(key, 0.0) + float(it.quantity or 0)
    for key, limit in limits.items():
        total = round(done.get(key, 0.0), 2)
        if total > round(limit, 2) + 0.0001:
            label = key[0] + (f" / {key[1]}" if key[1] else "")
            raise BizException(
                R.PROCUREMENT_INVALID_STATE,
                f"累计入库量（含到货验收已入库）超过采购量（{label}：累计 {total} > 采购 {round(limit, 2)}）",
            )


def _stock_apply(o: StockOrder, body: S.StockOrderIn, db: Session) -> None:
    if body.contract_id:
        c = db.get(PurchaseContract, body.contract_id)
        if not c or c.deleted:
            raise BizException(R.GENERIC_NOT_FOUND, "关联采购合同不存在")
        if c.status != "approved":
            raise BizException(R.PROCUREMENT_INVALID_STATE, "仅已通过的采购合同可登记出入库")
        o.contract_id = c.id
        o.contract_no = c.contract_no or ""
        o.contract_name = c.name
    else:
        o.contract_id = None
        o.contract_no = ""
        o.contract_name = ""
    o.warehouse = body.warehouse
    # 库存一本账（0.26.0）：解析台账仓库（显式 id 优先，其次按字典 code 匹配）
    o.warehouse_id, o.warehouse_name = svc.resolve_stock_warehouse(db, body.warehouse_id, body.warehouse)
    o.handler_id = body.handler_id
    o.handler_name = body.handler_name
    o.order_date = body.order_date
    o.remark = body.remark
    # P1-48②：必须在替换明细**之前**校验（编辑时旧明细还要用来抵扣累计量）
    _assert_stock_in_within_contract(db, o, body)
    o.items = []
    for i in body.items:
        it = svc.resolve_stock_item(db, item_id=i.item_id, item_name=i.item_name, spec=i.spec)
        o.items.append(
            StockOrderItem(
                item_id=it.id if it else None,
                item_code=it.code if it else "",
                item_name=i.item_name,
                spec=i.spec,
                unit=i.unit or (it.unit if it else ""),
                quantity=i.quantity,
                price=i.price,
                remark=i.remark,
            )
        )


def _stock_filtered(db: Session, request: Request, page: PageParams):
    stmt = select(StockOrder)
    # 来源筛选：purchase 含历史空值；sample 等其余取值精确匹配（样品单挂在任务样品上）
    src = (request.query_params.get("filters[source_type]") or "").strip()
    extra_where = []
    if src == "purchase":
        extra_where.append(StockOrder.source_type.in_(["", "purchase"]))
    elif src:
        extra_where.append(StockOrder.source_type == src)
    return apply_list_filters(
        stmt,
        StockOrder,
        request.query_params,
        db,
        page,
        search_cols=["order_no", "contract_no", "contract_name"],
        filter_cols={"status", "order_type", "contract_id", "warehouse"},
        range_cols={"order_date", "create_time"},
        sort_cols={"update_time", "create_time", "id", "order_no", "order_date", "status", "order_type"},
        extra_where=extra_where,
    )


@router.get("/stock-item-options")
def stock_item_options(
    q: str = Query("", max_length=64),
    user: User = Depends(require_any_perm("procurement:stock:list", "procurement:stock:create")),
    db: Session = Depends(get_db),
):
    """出入库明细可选的存货台账（`ast_item`）—— 采购侧选货用，不额外要求资产域权限。

    库存一本账（0.26.0）：出入库明细必须落到存货台账，确认时才写得进 `ast_ledger`。
    """
    from app.modules.asset.models import Item

    stmt = select(Item).where(Item.deleted == 0)
    kw = (q or "").strip()
    if kw:
        like = f"%{kw}%"
        stmt = stmt.where(or_(Item.code.like(like), Item.name.like(like), Item.spec.like(like)))
    rows = db.scalars(stmt.order_by(Item.code).limit(50)).all()
    return [
        {
            "id": i.id,
            "code": i.code,
            "name": i.name,
            "spec": i.spec or "",
            "unit": i.unit or "",
            "unitPrice": float(i.unit_price) if i.unit_price is not None else None,
        }
        for i in rows
    ]


@router.get("/stock-orders")
def list_stock_orders(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("procurement:stock:list")),
    db: Session = Depends(get_db),
):
    stmt, total = _stock_filtered(db, request, PageParams(page=page, size=size))
    rows = db.scalars(stmt).all()
    info = _stock_source_info(db, rows)
    return {"items": [_stock_out(o, info.get(o.id)) for o in rows], "total": total, "page": page, "size": size}


@router.get("/stock-orders/counts")
def stock_counts(
    user: User = Depends(require_perm("procurement:stock:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(StockOrder.status, func.count()).where(StockOrder.deleted == 0).group_by(StockOrder.status)
    ).all()
    data = {s: 0 for s in ("registered", "confirmed")}
    data.update({s: n for s, n in rows if s in data})
    data["all"] = sum(data.values())
    return data


@router.get("/stock-orders/{oid}")
def get_stock_order(
    oid: int,
    user: User = Depends(require_perm("procurement:stock:list")),
    db: Session = Depends(get_db),
):
    o = db.get(StockOrder, oid)
    if not o or o.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    return _stock_out(o, _stock_source_info(db, [o]).get(o.id))


@router.post("/stock-orders", status_code=201)
def create_stock_order(
    body: S.StockOrderIn,
    current: User = Depends(require_perm("procurement:stock:create")),
    db: Session = Depends(get_db),
):
    o = StockOrder(
        order_no=next_no(db, "stock_in" if body.order_type == "in" else "stock_out"),
        order_type=body.order_type,
        status="registered",
        create_by=current.id,
    )
    _stock_apply(o, body, db)
    if not o.handler_id:
        o.handler_id = current.id
        o.handler_name = o.handler_name or current.name or current.username
    db.add(o)
    db.flush()
    audit(
        db, user_id=current.id, module="procurement", action="stock_order_create",
        biz_type="stock_order", biz_id=o.id, detail={"orderType": o.order_type},
    )
    db.commit()
    return _stock_out(o)


@router.put("/stock-orders/{oid}")
def update_stock_order(
    oid: int,
    body: S.StockOrderIn,
    current: User = Depends(require_perm("procurement:stock:edit")),
    db: Session = Depends(get_db),
):
    o = db.get(StockOrder, oid)
    if not o or o.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if o.status != "registered":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "已确认单据只读，不能编辑")
    _check_version(o, body.version)
    if body.order_type != o.order_type:
        raise BizException(R.GENERIC_PARAM, "出入库类型不可修改")
    _stock_apply(o, body, db)
    o.version += 1
    o.update_by = current.id
    o.update_time = datetime.now()
    audit(
        db, user_id=current.id, module="procurement", action="stock_order_update",
        biz_type="stock_order", biz_id=oid,
    )
    db.commit()
    return _stock_out(o)


@router.post("/stock-orders/{oid}/confirm")
def confirm_stock_order(
    oid: int,
    current: User = Depends(require_perm("procurement:stock:confirm")),
    db: Session = Depends(get_db),
):
    o = db.get(StockOrder, oid, with_for_update=True)
    if not o or o.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if o.status != "registered":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "仅已登记单据可确认")
    if o.source_type == svc.SOURCE_SAMPLE and o.source_id:
        # 样品出入库单：确认时回写样品 in_stock 并补写样品流水（同事务，失败整体回滚）
        svc.confirm_sample_stock(db, o, current)
        ledger_rows = 0
    else:
        # 采购出入库单：确认即写库存流水 ast_ledger（库存一本账，0.26.0）
        ledger_rows = svc.write_stock_ledger(db, o, current)
        # G-04 / G-05 闭环：回写来源申领单已发数量与核销预留（同事务，超发/不在申领明细内抛错整体回滚），
        # 入库确认则触发对应物料缺料事项自动复核。
        from app.modules.asset import material_service as mat_svc

        if o.order_type == "out":
            mat_svc.on_stock_out_confirmed(db, o)
        elif o.order_type == "in":
            mat_svc.on_stock_in_confirmed(db, o)
    o.status = "confirmed"
    o.version += 1
    o.update_by = current.id
    o.update_time = datetime.now()
    audit(
        db, user_id=current.id, module="procurement", action="stock_order_confirm",
        biz_type="stock_order", biz_id=oid, detail={"orderNo": o.order_no, "ledgerRows": ledger_rows},
    )
    db.commit()
    return _stock_out(o, _stock_source_info(db, [o]).get(o.id))


@router.delete("/stock-orders/{oid}")
def delete_stock_order(
    oid: int,
    current: User = Depends(require_perm("procurement:stock:delete")),
    db: Session = Depends(get_db),
):
    o = db.get(StockOrder, oid)
    if not o or o.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if o.status != "registered":
        raise BizException(R.PROCUREMENT_INVALID_STATE, "仅已登记单据可删除")
    recycle.soft_delete(db, StockOrder, o, user=current, module="procurement", resource="StockOrder")
    o.update_time = datetime.now()
    audit(
        db, user_id=current.id, module="procurement", action="stock_order_delete",
        biz_type="stock_order", biz_id=oid,
    )
    db.commit()
    return None


@router.post("/stock-orders/export")
def export_stock_orders(
    request: Request,
    current: User = Depends(require_perm("procurement:stock:list:export")),
    db: Session = Depends(get_db),
):
    stmt, _ = _stock_filtered(db, request, SimpleNamespace(page=1, size=100_000))
    rows = db.scalars(stmt).all()
    info = _stock_source_info(db, rows)
    payload_rows = []
    for o in rows:
        item = _stock_out(o, info.get(o.id))
        item["status"] = STOCK_STATUS_CN.get(o.status, o.status)
        item["orderType"] = ORDER_TYPE_CN.get(o.order_type, o.order_type)
        item["sourceType"] = SOURCE_TYPE_CN.get(o.source_type or "purchase", o.source_type)
        src = info.get(o.id) or {}
        item["sourceRef"] = (
            f"{src.get('sampleNo', '')} {src.get('sampleName', '')}".strip() if o.source_type == "sample" else ""
        )
        payload_rows.append(item)
    payload = export_xlsx_styled(payload_rows, STOCK_EXPORT_COLS, "stock_orders")
    audit(
        db,
        user_id=current.id,
        module="procurement",
        action="stock_order_export",
        detail={"count": len(rows)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('stock_orders')}"},
    )
