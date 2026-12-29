"""资产运维台账路由（模型中心 0.37.0）—— asset 域第 5 个同前缀 router。

五类台账的九件套由 `modelcenter/ledger.py::register_routes` 装配；本文件只做 HTTP 装配，
业务规则在 `asset/maint_service.py`，状态机在 `asset/flows.py`，守卫在 `asset/guards.py`。

0.48.0 起旧校准台账 `ast_calibration` 收敛为**只读归档**（只有 list / counts / detail 三个端点），
计量数据以器具 / 证书为准。

**不新建组织 / 公司 / 权限表**（沿用 asset 域惯例）：人员取 `sys_user`、设备取
`ast_equipment`，引用存在性由 `modelcenter/refs.py` 在写入时校验。
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PageParams, page_result
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.asset import maint_service as svc
from app.modules.asset.flows import (
    FIXTURE_FLOW,
    MAINT_ORDER_FLOW,
    PLATE_LOG_FLOW,
    SOFTWARE_LICENSE_FLOW,
    TURNTABLE_JOB_FLOW,
)
from app.modules.asset.maint_models import Calibration, Fixture, MaintOrder, PlateLog, SoftwareLicense, TurntableJob
from app.modules.auth.models import User
from app.modules.modelcenter.ledger import Ledger, register_routes

maint_router = APIRouter(prefix="/asset", tags=["资产运维"], route_class=EnvelopeRoute)

_MAINT_ORDER_LEDGER = Ledger(
    model=MaintOrder,
    flow=MAINT_ORDER_FLOW,
    path="/maint-orders",
    perm_prefix="asset:maintOrder",
    module="asset",
    audit_prefix="asset_maint_order",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.maint_order_out,
    fields=svc.MAINT_ORDER_FIELDS,
    create=svc.create_maint_order,
    update=svc.update_maint_order,
    locked_states=("done",),
    search_cols=("order_no", "equipment_no", "maintainer", "content"),
    filter_cols=frozenset({"equipment_no", "order_type", "maintainer"}),
    range_cols=frozenset({"plan_date", "start_date", "end_date", "create_time"}),
    export_cols=(
        {"key": "orderNo", "label": "保养单号", "width": 18},
        {"key": "equipmentNo", "label": "设备编号", "width": 16},
        {"key": "orderType", "label": "工单类型", "width": 12},
        {"key": "planDate", "label": "计划日期", "width": 14},
        {"key": "startDate", "label": "开始日期", "width": 14},
        {"key": "endDate", "label": "完成日期", "width": 14},
        {"key": "maintainer", "label": "保养人", "width": 14},
        {"key": "cost", "label": "费用(元)", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="保养工单",
)

_FIXTURE_LEDGER = Ledger(
    model=Fixture,
    flow=FIXTURE_FLOW,
    path="/fixtures",
    perm_prefix="asset:fixture",
    module="asset",
    audit_prefix="asset_fixture",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.fixture_out,
    fields=svc.FIXTURE_FIELDS,
    create=svc.create_fixture,
    update=svc.update_fixture,
    guard_delete=svc.guard_fixture_delete,
    locked_states=("scrapped",),
    search_cols=("fixture_no", "fixture_name", "part_no", "workshop", "location"),
    filter_cols=frozenset({"fixture_type", "part_no", "workshop"}),
    range_cols=frozenset({"next_verify_date", "create_time"}),
    export_cols=(
        {"key": "fixtureNo", "label": "工装编号", "width": 18},
        {"key": "fixtureName", "label": "工装名称", "width": 22},
        {"key": "fixtureType", "label": "工装类型", "width": 12},
        {"key": "partNo", "label": "适用零件号", "width": 16},
        {"key": "workshop", "label": "所属车间", "width": 14},
        {"key": "lifeUses", "label": "额定次数", "width": 10},
        {"key": "usedCount", "label": "已用次数", "width": 10},
        {"key": "lifeHint", "label": "寿命状态", "width": 12},
        {"key": "nextVerifyDate", "label": "下次验证", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="工装夹具",
)

_SOFTWARE_LICENSE_LEDGER = Ledger(
    model=SoftwareLicense,
    flow=SOFTWARE_LICENSE_FLOW,
    path="/software-licenses",
    perm_prefix="asset:softwareLicense",
    module="asset",
    audit_prefix="asset_software_license",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.software_license_out,
    fields=svc.SOFTWARE_LICENSE_FIELDS,
    create=svc.create_software_license,
    update=svc.update_software_license,
    locked_states=("void",),
    search_cols=("license_no", "software_name", "vendor", "owner"),
    filter_cols=frozenset({"license_type", "vendor", "owner", "equipment_no"}),
    range_cols=frozenset({"purchase_date", "expire_date", "create_time"}),
    export_cols=(
        {"key": "licenseNo", "label": "许可编号", "width": 18},
        {"key": "softwareName", "label": "软件名称", "width": 22},
        {"key": "swVersion", "label": "版本号", "width": 12},
        {"key": "vendor", "label": "供应商", "width": 18},
        {"key": "licenseType", "label": "许可类型", "width": 12},
        {"key": "seats", "label": "席位数", "width": 10},
        {"key": "expireDate", "label": "到期日期", "width": 14},
        {"key": "statusHint", "label": "到期状态", "width": 14},
        {"key": "statusText", "label": "台账状态", "width": 12},
    ),
    export_name="软件许可",
)

_PLATE_LOG_LEDGER = Ledger(
    model=PlateLog,
    flow=PLATE_LOG_FLOW,
    path="/plate-logs",
    perm_prefix="asset:plateLog",
    module="asset",
    audit_prefix="asset_plate_log",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.plate_log_out,
    fields=svc.PLATE_LOG_FIELDS,
    create=svc.create_plate_log,
    update=svc.update_plate_log,
    guard_delete=svc.guard_plate_log_delete,
    locked_states=("disabled",),
    search_cols=("plate_no", "plate_name", "workshop", "location"),
    filter_cols=frozenset({"workshop", "precision_grade"}),
    range_cols=frozenset({"verify_date", "next_verify_date", "create_time"}),
    export_cols=(
        {"key": "plateNo", "label": "平台编号", "width": 18},
        {"key": "plateName", "label": "平台名称", "width": 22},
        {"key": "spec", "label": "规格尺寸", "width": 20},
        {"key": "workshop", "label": "所属车间", "width": 14},
        {"key": "precisionGrade", "label": "精度等级", "width": 12},
        {"key": "verifyDate", "label": "上次检定", "width": 14},
        {"key": "nextVerifyDate", "label": "下次检定", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="铸铁平台",
)

_TURNTABLE_JOB_LEDGER = Ledger(
    model=TurntableJob,
    flow=TURNTABLE_JOB_FLOW,
    path="/turntable-jobs",
    perm_prefix="asset:turntableJob",
    module="asset",
    audit_prefix="asset_turntable_job",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.turntable_job_out,
    fields=svc.TURNTABLE_JOB_FIELDS,
    create=svc.create_turntable_job,
    update=svc.update_turntable_job,
    locked_states=("done",),
    search_cols=("job_no", "project_no", "part_no", "work_order_no", "plate_no", "operator"),
    filter_cols=frozenset({"project_no", "part_no", "work_order_no", "plate_no", "operator"}),
    range_cols=frozenset({"job_date", "create_time"}),
    export_cols=(
        {"key": "jobNo", "label": "作业单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "partNo", "label": "零件号", "width": 16},
        {"key": "workOrderNo", "label": "关联工单", "width": 18},
        {"key": "plateNo", "label": "所用平台", "width": 16},
        {"key": "jobDate", "label": "作业日期", "width": 14},
        {"key": "angle", "label": "转角(度)", "width": 12},
        {"key": "durationHours", "label": "占用工时", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="转台作业",
)

register_routes(maint_router, _MAINT_ORDER_LEDGER)
register_routes(maint_router, _FIXTURE_LEDGER)
register_routes(maint_router, _SOFTWARE_LICENSE_LEDGER)
register_routes(maint_router, _PLATE_LOG_LEDGER)
register_routes(maint_router, _TURNTABLE_JOB_LEDGER)


# ---------------- 旧校准台账：只读归档（0.48.0） ----------------
#
# `ast_calibration` 已由 0.45.0 迁移回填成器具 / 证书，**不再接受写入**：
# 建 / 改 / 删 / 流转 / 导出端点全部下线，只留三个只读端点供历史数据核对
# （未回填的存量行——软删行、`asset_no` 为空的行——仍然查得到，不会凭空消失）。
# 新数据一律走 `/asset/metrology/instruments` 与 `/asset/metrology/certificates`。


@maint_router.get("/calibrations")
def list_calibrations(
    request: Request,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("asset:calibration:list")),
    db: Session = Depends(get_db),
):
    params = PageParams(page=page, size=size)
    stmt, total = apply_list_filters(
        select(Calibration),
        Calibration,
        request.query_params,
        db,
        params,
        search_cols=["calib_no", "asset_no", "asset_name", "agency"],
        filter_cols={"asset_no", "calib_type", "agency", "result", "status"},
        range_cols={"calib_date", "valid_until", "create_time"},
        sort_cols={"calib_no", "valid_until", "create_time", "id"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    return page_result([svc.calibration_out(r) for r in rows], total, page, size)


@maint_router.get("/calibrations/counts")
def calibration_counts(
    current: User = Depends(require_perm("asset:calibration:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(Calibration.status, func.count()).where(Calibration.deleted == 0).group_by(Calibration.status)
    ).all()
    counts = {status: int(cnt or 0) for status, cnt in rows}
    return {"all": sum(counts.values()), **counts}


@maint_router.get("/calibrations/{rid}")
def get_calibration(
    rid: int,
    current: User = Depends(require_perm("asset:calibration:list")),
    db: Session = Depends(get_db),
):
    row = db.get(Calibration, rid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND)
    return svc.calibration_out(row)


@maint_router.post("/maint-orders/auto-plan")
def maint_order_auto_plan(
    current: User = Depends(require_perm("asset:maintOrder:create")),
    db: Session = Depends(get_db),
):
    """按设备保养周期与下次保养日预生成保养工单（幂等跳过已有未关闭保养单）。"""
    from app.modules.asset.maint_jobs import auto_generate_maint_plans

    res = auto_generate_maint_plans(db)
    db.commit()
    return res


@maint_router.get("/maint-orders/{mid}/spare-reqs")
def maint_order_spare_reqs(
    mid: int,
    current: User = Depends(require_perm("asset:maintOrder:list")),
    db: Session = Depends(get_db),
):
    """维保备件领用：直接复用 G-04 物料申领单（`source_type='maintenance'`, `source_id=维保工单 id`）。

    不另建 `ast_maint_part` 平行备件明细表 —— 计划数 `req_qty` 与已发数 `issued_qty` 唯一真相在
    `ast_material_req_item`，库房出库确认后自动写 `ast_ledger` 并回写已发数。
    """
    from app.modules.asset.models import MaterialReq, MaterialReqItem

    row = db.get(MaintOrder, mid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "维保工单不存在")
    reqs = list(
        db.scalars(
            select(MaterialReq)
            .where(MaterialReq.source_type == "maintenance", MaterialReq.source_id == mid, MaterialReq.deleted == 0)
            .order_by(MaterialReq.id.desc())
        ).all()
    )
    items_out = []
    req_nos = [r.req_no for r in reqs]
    for r in reqs:
        its = list(
            db.scalars(
                select(MaterialReqItem).where(MaterialReqItem.req_id == r.id, MaterialReqItem.deleted == 0)
            ).all()
        )
        items_out.extend(
            {
                "reqId": r.id,
                "reqNo": r.req_no,
                "reqStatus": r.status,
                "itemId": it.item_id,
                "itemCode": it.item_code or "",
                "itemName": it.item_name or "",
                "reqQty": float(it.req_qty or 0),
                "issuedQty": float(it.issued_qty or 0),
            }
            for it in its
        )
    # 关联已确认的出库单列表（供库房/财务追溯与跳转）
    from app.modules.procurement.models import StockOrder

    out_orders = []
    if req_nos:
        for so in db.scalars(
            select(StockOrder)
            .where(
                StockOrder.source_type == "material_req",
                StockOrder.source_id.in_([r.id for r in reqs]),
                StockOrder.order_type == "out",
                StockOrder.deleted == 0,
            )
            .order_by(StockOrder.id.desc())
        ).all():
            out_orders.append({"id": so.id, "orderNo": so.order_no, "status": so.status, "reqId": so.source_id})
    return {
        "reqs": [{"id": r.id, "reqNo": r.req_no, "status": r.status} for r in reqs],
        "items": items_out,
        "outOrders": out_orders,
    }


@maint_router.post("/maint-orders/{mid}/spare-reqs")
def maint_order_create_spare_req(
    mid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("asset:maintOrder:edit")),
    db: Session = Depends(get_db),
):
    """从维保工单生成备件申领草稿（走本域 edit 权限，不要求跨域权限），审批出库走原 G-04。"""
    from app.modules.asset import material_service as msvc
    from app.modules.asset.schemas import MaterialReqIn, MaterialReqItemIn

    row = db.get(MaintOrder, mid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "维保工单不存在")
    raw_items = payload.get("items") or []
    if not isinstance(raw_items, list) or not raw_items:
        raise BizException(R.GENERIC_PARAM, "请选择至少一行备件物料与申领数量")
    req_items: list[MaterialReqItemIn] = []
    for it in raw_items:
        iid = int(it.get("itemId") or 0)
        qty = float(it.get("reqQty") or 0)
        if iid <= 0 or qty <= 0:
            raise BizException(R.GENERIC_PARAM, "备件物料与申领数量必须为正数")
        req_items.append(
            MaterialReqItemIn(
                item_id=iid, req_qty=qty, purpose=str(it.get("purpose") or f"维保工单 {row.order_no} 备件")[:255]
            )
        )
    body = MaterialReqIn(
        warehouse_id=int(payload["warehouseId"]) if payload.get("warehouseId") else None,
        source_type="maintenance",
        source_id=row.id,
        remark=f"维保工单 {row.order_no} 备件申领（自动生成草稿，需审批与库房出库确认后扣库存）",
        items=req_items,
    )
    r = msvc.create_material_req(db, body, current)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="maint_spare_req_create",
        biz_type="maint_order",
        biz_id=row.id,
        detail={"reqNo": r.req_no, "itemCount": len(req_items)},
    )
    db.commit()
    return msvc.req_out(db, r)


@maint_router.post("/maint-orders/{mid}/recalc-cost")
def maint_order_recalc_cost(
    mid: int,
    current: User = Depends(require_perm("asset:maintOrder:edit")),
    db: Session = Depends(get_db),
):
    """按已出库备件真实库存流水金额汇总材料成本写入 `MaintOrder.cost`（幂等重算非累加，不编造单价）。"""
    from app.modules.asset.models import MaterialReq, StockLedger
    from app.modules.procurement.models import StockOrder

    row = db.get(MaintOrder, mid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "维保工单不存在")
    reqs = list(
        db.scalars(
            select(MaterialReq.id).where(
                MaterialReq.source_type == "maintenance", MaterialReq.source_id == mid, MaterialReq.deleted == 0
            )
        ).all()
    )
    order_ids = []
    if reqs:
        order_ids = list(
            db.scalars(
                select(StockOrder.id).where(
                    StockOrder.source_type == "material_req",
                    StockOrder.source_id.in_(reqs),
                    StockOrder.order_type == "out",
                    StockOrder.status == "confirmed",
                    StockOrder.deleted == 0,
                )
            ).all()
        )
    total_cost = 0.0
    line_count = 0
    if order_ids:
        for amt, qty, price in db.execute(
            select(StockLedger.amount, StockLedger.quantity, StockLedger.unit_price).where(
                StockLedger.deleted == 0,
                StockLedger.direction == "out",
                StockLedger.biz_type == "stock_order",
                StockLedger.biz_id.in_(order_ids),
            )
        ).all():
            val = float(amt) if amt is not None else float(qty or 0) * float(price or 0)
            total_cost += val
            line_count += 1
    old_cost = float(row.cost or 0)
    new_cost = round(total_cost, 2)
    row.cost = new_cost
    row.update_by = current.id
    db.flush()
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="maint_spare_cost_recalc",
        biz_type="maint_order",
        biz_id=row.id,
        field_name="cost",
        old_value=str(old_cost),
        new_value=str(new_cost),
        detail={"ledgerLines": line_count, "outOrderCount": len(order_ids)},
    )
    db.commit()
    return {"cost": new_cost, "previousCost": old_cost, "ledgerLines": line_count}
