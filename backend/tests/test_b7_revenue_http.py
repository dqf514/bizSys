"""B7 营收分析看板 HTTP 层测试 —— 3 个端点此前零覆盖。

覆盖 CLAUDE.md 明写的口径：
- **三口径不可相加**：合同额（`ctr_contract.status='approved'`，归期 `coalesce(start_date, date(create_time))`）/
  结算额（客户已确认，归期 `date(create_time)`）/ 回款额（`fin_payment.status='confirmed'`，归期 `paid_at`）；
- **业务线 `biz_block` 只存在于 `task_task`**：合同 → 其任务 `biz_block` 去重集合（多值=`multi`，无值=`unknown`），
  结算单沿合同或自身任务，回款沿结算单 —— **保证同一笔业务三个口径落同一个桶**；
- 字典真实取值是 `consulting_dept` / `model_center` / `windtunnel_dept` / `cfd`（**不是** `wind_tunnel` / `machining`）；
- `unsettledAmount` / `unreceivedAmount` 按**同一合同**累计、逐合同在 0 处截断（不跨期相减）；
- 口径说明由**服务端下发**（`caliber` / `caliberEn`），前端不写死。
"""

import uuid
from datetime import date, datetime

from app.modules.contract.models import Contract
from app.modules.crm.models import Customer
from app.modules.finance.models import Payment, Settlement
from app.modules.task.models import Task

UUID = uuid.uuid4().hex[:8]
BASE = "/api/v1/sales"
#: 远期窗口，避免与其它用例数据互相干扰
FROM = date(2031, 6, 1)
TO = date(2031, 6, 30)
MID = date(2031, 6, 15)


def _ok(resp):
    body = resp.json()
    assert body["code"] == 0, body
    return body["data"]


def _code(resp):
    return resp.json()["code"]


def _board(client, headers, **params):
    q = {"from": FROM.isoformat(), "to": TO.isoformat()}
    q.update(params)
    return _ok(client.get(f"{BASE}/revenue/board", headers=headers, params=q))


def _mk_customer(db, name=None):
    # 0.29.0：`Customer` 早已没有 `level` 列（评级是 `grade`），且 `customer_no` 非空 —— 补齐后用例才能跑
    c = Customer(
        customer_no=f"CC{UUID}{uuid.uuid4().hex[:6]}",
        name=name or f"营收客户_{UUID}_{uuid.uuid4().hex[:4]}",
        grade="A",
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def _mk_contract(db, customer, amount=1000, status="approved", start_date=MID, **over):
    c = Contract(
        contract_no=f"HT{UUID}{uuid.uuid4().hex[:6]}",
        name=f"营收合同_{UUID}",
        customer_id=customer.id,
        customer_name=customer.name,
        amount=amount,
        start_date=start_date,
        status=status,
    )
    for k, v in over.items():
        setattr(c, k, v)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def _mk_task(db, contract, biz_block="cfd"):
    t = Task(
        task_no=f"RW{UUID}{uuid.uuid4().hex[:6]}",
        task_name=f"营收任务_{UUID}",
        contract_id=contract.id if contract else None,
        customer_id=contract.customer_id if contract else None,
        customer_name=contract.customer_name if contract else "",
        biz_block=biz_block,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _mk_settlement(db, task, contract=None, amount=600, status="invoicing", confirm_status="confirmed", at=MID):
    s = Settlement(
        settlement_no=f"HK{UUID}{uuid.uuid4().hex[:6]}",
        task_id=task.id,
        task_no=task.task_no or "",
        contract_id=contract.id if contract else None,
        contract_no=(contract.contract_no or "") if contract else "",
        customer_id=contract.customer_id if contract else None,
        customer_name=contract.customer_name if contract else "",
        amount=amount,
        invoiceable_amount=amount,
        status=status,
        confirm_status=confirm_status,
        create_time=datetime.combine(at, datetime.min.time()),
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def _mk_payment(db, settlement, amount=400, status="confirmed", paid_at=MID):
    p = Payment(
        payment_no=f"DZ{UUID}{uuid.uuid4().hex[:6]}",
        settlement_id=settlement.id,
        payer_name=settlement.customer_name or "付款方",
        amount=amount,
        paid_at=paid_at,
        status=status,
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _block(board, code):
    for b in board["byBizBlock"]:
        if b["bizBlock"] == code:
            return b
    return None


# ---------------- 结构 / 口径 ----------------


def test_revenue_board_structure_and_caliber(client, admin_headers):
    board = _board(client, admin_headers)
    for key in ("range", "summary", "byBizBlock", "byCustomer", "byMonth", "byContract", "caliber", "caliberEn"):
        assert key in board, f"看板缺字段 {key}"
    for key in (
        "contractAmount",
        "settledAmount",
        "receivedAmount",
        "unsettledAmount",
        "unreceivedAmount",
    ):
        assert key in board["summary"], f"summary 缺 {key}"
        assert key in board["caliber"], f"caliber 缺 {key}（口径必须由服务端下发）"
        assert key in board["caliberEn"], f"caliberEn 缺 {key}"
    assert board["range"]["from"] == FROM.isoformat()
    assert board["range"]["to"] == TO.isoformat()


def test_revenue_caliber_endpoint_matches_board(client, admin_headers):
    board = _board(client, admin_headers)
    cal = _ok(client.get(f"{BASE}/revenue/caliber", headers=admin_headers))
    assert cal["caliber"] == board["caliber"]
    assert cal["caliberEn"] == board["caliberEn"]


def test_revenue_range_invalid(client, admin_headers):
    r = client.get(
        f"{BASE}/revenue/board",
        headers=admin_headers,
        params={"from": TO.isoformat(), "to": FROM.isoformat()},
    )
    assert _code(r) != 0, "起始晚于截止没有被拒"


# ---------------- 三口径 ----------------


def test_three_calibers_are_separate_and_bucketed_together(client, admin_headers, db):
    """同一笔业务：合同 1000 / 结算 600 / 回款 400 —— 三个口径必须落同一个 biz_block 桶。"""
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=1000)
    t = _mk_task(db, c, biz_block="cfd")
    s = _mk_settlement(db, t, c, amount=600)
    _mk_payment(db, s, amount=400)

    board = _board(client, admin_headers, customer_id=cust.id)
    b = _block(board, "cfd")
    assert b is not None, f"没有 cfd 桶：{[x['bizBlock'] for x in board['byBizBlock']]}"
    assert b["contractAmount"] == 1000.0
    assert b["settledAmount"] == 600.0
    assert b["receivedAmount"] == 400.0
    assert b["contractCount"] == 1
    assert b["collectionRate"] == 60.0
    assert b["receivableRate"] == round(400 / 600 * 100, 1)


def test_contract_status_filter(client, admin_headers, db):
    cust = _mk_customer(db)
    _mk_contract(db, cust, amount=1000, status="approved")
    _mk_contract(db, cust, amount=9999, status="draft")
    _mk_contract(db, cust, amount=8888, status="approving")
    _mk_contract(db, cust, amount=7777, status="rejected")

    board = _board(client, admin_headers, customer_id=cust.id)
    assert board["summary"]["contractAmount"] == 1000.0, "非 approved 合同被计入了合同额"


def test_contract_sign_date_falls_back_to_create_time(client, admin_headers, db):
    """合同表没有 sign_date 列 —— start_date 为空时回落 create_time 当日。"""
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=500, start_date=None)
    c.create_time = datetime.combine(MID, datetime.min.time())
    db.commit()

    board = _board(client, admin_headers, customer_id=cust.id)
    assert board["summary"]["contractAmount"] == 500.0


def test_settlement_confirmation_filter(client, admin_headers, db):
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=1000)
    t1 = _mk_task(db, c, "cfd")
    t2 = _mk_task(db, c, "cfd")
    t3 = _mk_task(db, c, "cfd")
    t4 = _mk_task(db, c, "cfd")
    # 计入：pending + 客户已确认
    _mk_settlement(db, t1, c, amount=100, status="pending", confirm_status="confirmed")
    # 计入：进入开票环节（必然已确认）
    _mk_settlement(db, t2, c, amount=200, status="invoicing", confirm_status="")
    # 不计入：pending 且客户未确认
    _mk_settlement(db, t3, c, amount=9999, status="pending", confirm_status="pending")
    # 不计入：审批中
    _mk_settlement(db, t4, c, amount=8888, status="approving", confirm_status="confirmed")

    board = _board(client, admin_headers, customer_id=cust.id)
    assert board["summary"]["settledAmount"] == 300.0


def test_payment_status_and_date_filter(client, admin_headers, db):
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=1000)
    t = _mk_task(db, c, "cfd")
    s = _mk_settlement(db, t, c, amount=600)
    _mk_payment(db, s, amount=400, status="confirmed", paid_at=MID)
    _mk_payment(db, s, amount=9999, status="draft", paid_at=MID)
    _mk_payment(db, s, amount=8888, status="confirmed", paid_at=date(2031, 12, 1))  # 区间外

    board = _board(client, admin_headers, customer_id=cust.id)
    assert board["summary"]["receivedAmount"] == 400.0


# ---------------- 业务线归类 ----------------


def test_biz_block_multi_and_unknown(client, admin_headers, db):
    cust = _mk_customer(db)
    # 一个合同下两个不同业务线 → multi
    multi = _mk_contract(db, cust, amount=100)
    _mk_task(db, multi, "cfd")
    _mk_task(db, multi, "model_center")
    # 没有任何任务 → unknown
    unknown = _mk_contract(db, cust, amount=200)

    board = _board(client, admin_headers, customer_id=cust.id)
    assert _block(board, "multi") is not None
    assert _block(board, "multi")["contractAmount"] == 100.0
    assert _block(board, "unknown") is not None
    assert _block(board, "unknown")["contractAmount"] == 200.0


def test_contract_block_falls_back_to_settlement_task(client, admin_headers, db):
    """合同下没有任务 → 回落其结算单所挂任务的 biz_block。"""
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=300)
    # 任务**不**挂合同（contract_id=None），但结算单同时挂合同与任务
    t = _mk_task(db, None, "windtunnel_dept")
    _mk_settlement(db, t, c, amount=50)

    board = _board(client, admin_headers, customer_id=cust.id)
    b = _block(board, "windtunnel_dept")
    assert b is not None, f"没有回落到结算单任务：{[x['bizBlock'] for x in board['byBizBlock']]}"
    assert b["contractAmount"] == 300.0
    assert b["settledAmount"] == 50.0


def test_payment_follows_settlement_block(client, admin_headers, db):
    """回款单沿其结算单归类 —— 三口径同桶的最后一步。"""
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=1000)
    t = _mk_task(db, c, "consulting_dept")
    s = _mk_settlement(db, t, c, amount=600)
    _mk_payment(db, s, amount=400)

    board = _board(client, admin_headers, customer_id=cust.id)
    b = _block(board, "consulting_dept")
    assert b is not None
    assert b["receivedAmount"] == 400.0
    # 三个口径都在同一个桶里
    assert b["contractAmount"] == 1000.0 and b["settledAmount"] == 600.0


def test_biz_block_dict_values_are_real(client, admin_headers, db):
    """字典真实取值是 consulting_dept / model_center / windtunnel_dept / cfd —— 不是 wind_tunnel / machining。"""
    cust = _mk_customer(db)
    for block in ("consulting_dept", "model_center", "windtunnel_dept", "cfd"):
        c = _mk_contract(db, cust, amount=10)
        _mk_task(db, c, block)
    board = _board(client, admin_headers, customer_id=cust.id)
    codes = {b["bizBlock"] for b in board["byBizBlock"]}
    assert codes >= {"consulting_dept", "model_center", "windtunnel_dept", "cfd"}
    assert "wind_tunnel" not in codes
    assert "machining" not in codes


# ---------------- unsettled / unreceived ----------------


def test_unsettled_unreceived_per_contract_clamped(client, admin_headers, db):
    """按同一合同累计、逐合同在 0 处截断 —— 不跨合同相减。"""
    cust = _mk_customer(db)
    # 合同 A：合同额 100，结算 0 → 已签未结算 100
    a = _mk_contract(db, cust, amount=100)
    _mk_task(db, a, "cfd")
    # 合同 B：合同额 0 结算 500 → 不能拿来抵 A 的未结算（逐合同截断）
    b = _mk_contract(db, cust, amount=0)
    tb = _mk_task(db, b, "cfd")
    _mk_settlement(db, tb, b, amount=500)

    board = _board(client, admin_headers, customer_id=cust.id)
    assert board["summary"]["unsettledAmount"] == 100.0, "跨合同相减了"


def test_unreceived_per_contract(client, admin_headers, db):
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=1000)
    t = _mk_task(db, c, "cfd")
    s = _mk_settlement(db, t, c, amount=600)
    _mk_payment(db, s, amount=400)

    board = _board(client, admin_headers, customer_id=cust.id)
    assert board["summary"]["unreceivedAmount"] == 200.0


# ---------------- 客户维度 / 导出 ----------------


def test_by_customer_and_by_contract(client, admin_headers, db):
    cust = _mk_customer(db)
    c = _mk_contract(db, cust, amount=1000)
    t = _mk_task(db, c, "cfd")
    s = _mk_settlement(db, t, c, amount=600)
    _mk_payment(db, s, amount=400)

    board = _board(client, admin_headers, customer_id=cust.id)
    assert len(board["byCustomer"]) == 1
    row = board["byCustomer"][0]
    assert row["customerId"] == cust.id
    assert row["contractAmount"] == 1000.0
    assert row["bizBlockCodes"] == ["cfd"]

    assert any(r["contractId"] == c.id for r in board["byContract"])
    cr = next(r for r in board["byContract"] if r["contractId"] == c.id)
    assert cr["settledAmount"] == 600.0
    assert cr["receivedAmount"] == 400.0
    assert cr["bizBlock"] == "cfd"


def test_revenue_export_returns_xlsx(client, admin_headers):
    resp = client.get(
        f"{BASE}/revenue/export",
        headers=admin_headers,
        params={"from": FROM.isoformat(), "to": TO.isoformat()},
    )
    assert resp.status_code == 200, resp.text
    assert "spreadsheetml" in resp.headers.get("content-type", "")
    assert "attachment" in resp.headers.get("content-disposition", "")
    # xlsx 是 zip 容器，魔数 PK
    assert resp.content[:2] == b"PK"


def test_revenue_requires_login(client):
    assert client.get(f"{BASE}/revenue/board").status_code == 401
