"""项目发运路由（模型中心 0.38.0）。

与 `project/router.py` **同前缀分文件**（prefix `/project`，都在 `main.py` 挂 `/api/v1`）。
发运单的九件套由 `modelcenter/ledger.py::register_routes` 装配 —— 状态机
（`project/flows.py::SHIPMENT_FLOW`）不走审批引擎，人工流转即可（发运 → 客户签收）。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.core import response as R
from app.core.route import EnvelopeRoute
from app.modules.modelcenter.ledger import Ledger, register_routes
from app.modules.project import shipment_ext as s_ext
from app.modules.project import shipment_service as svc
from app.modules.project.flows import SHIPMENT_FLOW
from app.modules.project.models import ProjectShipment

router = APIRouter(prefix="/project", tags=["项目发运"], route_class=EnvelopeRoute)

_SHIPMENT_LEDGER = Ledger(
    model=ProjectShipment,
    flow=SHIPMENT_FLOW,
    path="/shipments",
    perm_prefix="project:shipment",
    module="project",
    audit_prefix="project_shipment",
    not_found=R.PROJECT_SHIPMENT_NOT_FOUND,
    invalid_state=R.PROJECT_SHIPMENT_INVALID_STATE,
    out=svc.shipment_out,
    enrich=s_ext.enrich_shipments,
    fields=svc.SHIPMENT_FIELDS,
    create=svc.create_shipment,
    update=svc.update_shipment,
    # 已签收 / 已作废的单据不可改也不可删（签收是对客户的交付凭证）
    locked_states=("signed", "void"),
    search_cols=("shipment_no", "project_no", "customer_name", "carrier", "tracking_no", "signer"),
    filter_cols=frozenset({"project_id", "project_no", "wbs_code", "customer_id", "carrier"}),
    range_cols=frozenset({"plan_date", "ship_date", "sign_date", "create_time"}),
    export_cols=(
        {"key": "shipmentNo", "label": "发运单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "customerName", "label": "客户", "width": 20},
        {"key": "planDate", "label": "计划发运", "width": 14},
        {"key": "shipDate", "label": "实际发运", "width": 14},
        {"key": "carrier", "label": "承运商", "width": 14},
        {"key": "trackingNo", "label": "运单号", "width": 18},
        {"key": "qty", "label": "数量", "width": 10},
        {"key": "weight", "label": "重量(kg)", "width": 12},
        {"key": "signDate", "label": "签收日期", "width": 14},
        {"key": "signer", "label": "签收人", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="项目发运",
)

register_routes(router, _SHIPMENT_LEDGER)
