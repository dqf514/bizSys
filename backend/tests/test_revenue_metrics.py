"""营收指标服务下沉（0.29.0）：finance 域单一口径源 + 列表复用。

覆盖：
- 状态白名单与归期规则只在 `app/modules/finance/metrics.py` 定义一份（sales 域不再自带）；
- 合同 / 结算 / 回款列表的 `range[...]` 归期过滤与看板用同一套列常量；
- 「已确认回款」白名单在合同财务汇总与营收看板里是同一个口径（数值必须相等）。
"""

import importlib.util
import uuid
from datetime import date, datetime

from test_b7_revenue_http import _mk_contract, _mk_customer, _mk_payment, _mk_settlement, _mk_task

UUID = uuid.uuid4().hex[:8]
FROM = date(2031, 6, 1)
TO = date(2031, 6, 30)
MID = date(2031, 6, 15)


def _ok(resp):
    body = resp.json()
    assert body["code"] == 0, body
    return body["data"]


def test_metrics_is_single_source_of_caliber():
    from app.modules.finance import metrics

    assert metrics.SIGNED_CONTRACT_STATUSES == ("approved",)
    assert metrics.EFFECTIVE_SETTLEMENT_STATUSES == ("pending", "invoicing", "invoiced", "paid")
    assert metrics.CONFIRMED_SETTLEMENT_STATUSES == ("invoicing", "invoiced", "paid")
    assert metrics.CONFIRMED_PAYMENT_STATUSES == ("confirmed",)
    assert metrics.CONTRACT_PERIOD_COLS == ("start_date", "create_time")
    assert metrics.SETTLEMENT_PERIOD_COLS == ("create_time",)
    assert metrics.PAYMENT_PERIOD_COLS == ("paid_at",)
    # 归期表达式只有这一份
    assert metrics.contract_sign_date_expr() is not None
    assert metrics.settlement_date_expr() is not None
    assert metrics.payment_date_expr() is not None
    # sales 域不再自带看板实现
    assert importlib.util.find_spec("app.modules.sales.revenue_router") is None


def test_lists_reuse_period_columns(client, admin_headers, db):
    """合同 / 结算 / 回款列表的归期过滤列与看板常量一致（区间内命中、区间外为空）。"""
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=1000)
    t = _mk_task(db, c, "cfd")
    s = _mk_settlement(db, t, c, amount=600)
    p = _mk_payment(db, s, amount=400)
    in_range = f"{FROM.isoformat()}|{TO.isoformat()}"
    out_range = "2032-01-01|2032-01-31"

    contracts = _ok(
        client.get(
            "/api/v1/contract/contracts",
            headers=admin_headers,
            params={"q": c.contract_no, "range[start_date]": in_range},
        )
    )
    assert [x["id"] for x in contracts["items"]] == [c.id]
    assert (
        _ok(
            client.get(
                "/api/v1/contract/contracts",
                headers=admin_headers,
                params={"q": c.contract_no, "range[start_date]": out_range},
            )
        )["total"]
        == 0
    )

    settlements = _ok(
        client.get(
            "/api/v1/finance/settlements",
            headers=admin_headers,
            params={"q": s.settlement_no, "range[create_time]": in_range},
        )
    )
    assert [x["id"] for x in settlements["items"]] == [s.id]

    payments = _ok(
        client.get(
            "/api/v1/finance/payments",
            headers=admin_headers,
            params={"q": p.payment_no, "range[paid_at]": in_range},
        )
    )
    assert [x["id"] for x in payments["items"]] == [p.id]
    assert (
        _ok(
            client.get(
                "/api/v1/finance/payments",
                headers=admin_headers,
                params={"q": p.payment_no, "range[paid_at]": out_range},
            )
        )["total"]
        == 0
    )


def test_finance_summary_and_board_share_confirmed_payment_caliber(client, admin_headers, db):
    """合同财务汇总的 paidTotal 与看板 receivedAmount 必须同口径（已确认回款）。"""
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=1000)
    t = _mk_task(db, c, "cfd")
    s = _mk_settlement(db, t, c, amount=600)
    _mk_payment(db, s, amount=400, status="confirmed", paid_at=MID)
    _mk_payment(db, s, amount=9999, status="draft", paid_at=MID)  # 未复核不计入

    summary = _ok(client.get(f"/api/v1/contract/contracts/{c.id}/finance-summary", headers=admin_headers))
    board = _ok(
        client.get(
            "/api/v1/sales/revenue/board",
            headers=admin_headers,
            params={"from": FROM.isoformat(), "to": TO.isoformat(), "customer_id": cust.id},
        )
    )
    assert summary["paidTotal"] == 400.0
    assert board["summary"]["receivedAmount"] == 400.0
    assert summary["paidTotal"] == board["summary"]["receivedAmount"]


def test_settlement_detail_paid_amount_uses_same_caliber(client, admin_headers, db):
    """结算详情的 paidAmount 同样只认已确认回款。"""
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=1000)
    t = _mk_task(db, c, "cfd")
    s = _mk_settlement(db, t, c, amount=600, at=datetime.combine(MID, datetime.min.time()))
    _mk_payment(db, s, amount=400, status="confirmed")
    _mk_payment(db, s, amount=8888, status="approving")

    detail = _ok(client.get(f"/api/v1/finance/settlements/{s.id}", headers=admin_headers))
    assert float(detail["paidAmount"]) == 400.0
