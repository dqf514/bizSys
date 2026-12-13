"""营收分析看板路由 /api/v1/sales/revenue（B7 · CSV 第 3 项）。

0.29.0：**指标服务下沉到 finance 域** —— 取数、状态白名单、归期规则与三口径汇总
全部在 :mod:`app.modules.finance.metrics`；本文件只保留 HTTP 适配
（参数解析 / 鉴权 / 导出 / 审计），**不再自己读 finance / contract / task 表**。

URL（``/api/v1/sales/revenue/*``）、权限码（``sales:revenue:view``）与出参**全部保持不变**，
前端 ``src/modules/sales/pages/RevenueBoard.vue`` 无需改动；口径说明仍由服务端下发。
"""

from datetime import date

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.finance import metrics
from app.services.excel import export_xlsx_styled, now_filename

router = APIRouter(prefix="/sales", tags=["sales"], route_class=EnvelopeRoute)

PERM = "sales:revenue:view"

EXPORT_COLS = [
    {"key": "customerName", "label": "客户", "width": 28},
    {"key": "contractAmount", "label": "合同额(元)", "width": 16},
    {"key": "settledAmount", "label": "结算额(元)", "width": 16},
    {"key": "receivedAmount", "label": "回款额(元)", "width": 16},
    {"key": "unsettledAmount", "label": "已签未结算(元)", "width": 16},
    {"key": "unreceivedAmount", "label": "已结算未回款(元)", "width": 18},
    {"key": "contractCount", "label": "合同数", "width": 10},
    {"key": "bizBlocks", "label": "业务线", "width": 24},
    {"key": "collectionRate", "label": "结算率(%)", "width": 12},
    {"key": "receivableRate", "label": "回款率(%)", "width": 12},
]


@router.get("/revenue/board")
def revenue_board(
    date_from: date | None = Query(None, alias="from", description="起始日期（含）"),
    date_to: date | None = Query(None, alias="to", description="截止日期（含）"),
    biz_block: str | None = Query(None, max_length=32, description="业务线 biz_block"),
    customer_id: int | None = Query(None, description="客户 crm_customer.id"),
    _: User = Depends(require_perm(PERM)),
    db: Session = Depends(get_db),
):
    """营收分析看板：业务线 / 客户 / 合同 / 期间 四个维度。"""
    from_date, to_date = metrics.resolve_range(date_from, date_to)
    return metrics.build_board(db, from_date, to_date, biz_block or None, customer_id)


@router.get("/revenue/caliber")
def revenue_caliber(
    _: User = Depends(require_perm(PERM)),
):
    """口径说明（与 board 的 caliber 一致），供前端单独展示。"""
    return {"caliber": dict(metrics.CALIBER), "caliberEn": dict(metrics.CALIBER_EN)}


@router.get("/revenue/export")
def export_revenue(
    request: Request,
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    biz_block: str | None = Query(None, max_length=32),
    customer_id: int | None = Query(None),
    current: User = Depends(require_perm(PERM)),
    db: Session = Depends(get_db),
):
    """导出「按客户」明细（xlsx）。"""
    from_date, to_date = metrics.resolve_range(date_from, date_to)
    board = metrics.build_board(db, from_date, to_date, biz_block or None, customer_id)
    rows = []
    for r in board["byCustomer"]:
        row = dict(r)
        row["bizBlocks"] = "、".join(r.get("bizBlocks") or [])
        rows.append(row)
    payload = export_xlsx_styled(rows, EXPORT_COLS, "sales_revenue")
    audit(
        db,
        user_id=current.id,
        module="sales",
        action="revenue_export",
        detail={"count": len(rows), "from": from_date.isoformat(), "to": to_date.isoformat()},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('sales_revenue')}"},
    )


__all__ = ["router", "EXPORT_COLS", "PERM"]
