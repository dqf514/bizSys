"""资源扫码盘点路由（B5，0.48.0）—— asset 域第 9 个同前缀 router。

- 九件套（`modelcenter/ledger.py::register_routes`）：`/asset/resource-checks`；
- 定制端点（**声明在 `register_routes` 之前**）：
  `GET /asset/resource-checks/{rid}/items` · `POST /asset/resource-checks/{rid}/scan`。

扫码端点只认「盘点中」的单据；结盘副作用（写资源事件 + 通知）由
`modelcenter/wiring.py` 的 `DocumentStatusChanged` 订阅完成。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.asset import resource_check_service as svc
from app.modules.asset.resource_check_flows import RESOURCE_CHECK_FLOW
from app.modules.asset.resource_models import ResourceCheck
from app.modules.asset.resource_schemas import ResourceScanIn
from app.modules.auth.models import User
from app.modules.modelcenter.ledger import Ledger, register_routes

resource_check_router = APIRouter(prefix="/asset", tags=["资源盘点"], route_class=EnvelopeRoute)


def _load_check(db: Session, rid: int) -> ResourceCheck:
    row = db.get(ResourceCheck, rid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "盘点单不存在")
    return row


@resource_check_router.get("/resource-checks/{rid}/items")
def list_check_items(
    rid: int,
    result: str = Query("", max_length=16),
    q: str = Query("", max_length=64),
    limit: int = Query(500, ge=1, le=2000),
    current: User = Depends(require_perm("asset:resourceCheck:list")),
    db: Session = Depends(get_db),
):
    row = _load_check(db, rid)
    return {
        "items": svc.check_items(db, rid, result=result, q=q, limit=limit),
        "summary": svc.summary(db, row),
    }


@resource_check_router.post("/resource-checks/{rid}/scan")
def scan_check_item(
    rid: int,
    body: ResourceScanIn,
    current: User = Depends(require_perm("asset:resourceCheck:scan")),
    db: Session = Depends(get_db),
):
    row = _load_check(db, rid)
    result = svc.scan_resource(db, row, body.code, current)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_resource_check_scan",
        biz_type="resource_check",
        biz_id=rid,
        detail={
            "code": (body.code or "")[:64],
            "duplicate": result["duplicate"],
            "result": result["item"]["result"],
        },
    )
    db.commit()
    return result


_RESOURCE_CHECK_LEDGER = Ledger(
    model=ResourceCheck,
    flow=RESOURCE_CHECK_FLOW,
    path="/resource-checks",
    perm_prefix="asset:resourceCheck",
    module="asset",
    audit_prefix="asset_resource_check",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.resource_check_out,
    fields=svc.RESOURCE_CHECK_FIELDS,
    create=svc.create_resource_check,
    update=svc.update_resource_check,
    locked_states=("counting", "done"),
    search_cols=("check_no", "name", "owner_name", "scope_value"),
    filter_cols=frozenset({"scope_type", "status"}),
    range_cols=frozenset({"plan_date", "done_date", "create_time"}),
    sort_cols=frozenset({"check_no", "plan_date", "status", "update_time", "id"}),
    export_cols=(
        {"key": "checkNo", "label": "盘点单号", "width": 18},
        {"key": "name", "label": "盘点名称", "width": 24},
        {"key": "scopeType", "label": "范围类型", "width": 12},
        {"key": "scopeValue", "label": "范围取值", "width": 18},
        {"key": "planDate", "label": "计划盘点日", "width": 14},
        {"key": "totalLines", "label": "应盘", "width": 8},
        {"key": "foundLines", "label": "已盘到", "width": 8},
        {"key": "missingLines", "label": "未盘到", "width": 8},
        {"key": "extraLines", "label": "范围外", "width": 8},
        {"key": "ownerName", "label": "负责人", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="资源盘点",
)

register_routes(resource_check_router, _RESOURCE_CHECK_LEDGER)
