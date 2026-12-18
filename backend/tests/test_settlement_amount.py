"""结算金额口径（0.28.0）：由合同可开票余额推导 + 调整留痕 + 合同报价双向链。

覆盖：
- 不传 ``amount`` → 纯推导（base = 合同金额 − 同合同其它未驳回结算单），留痕 action=derive；
- 传 ``amount`` → 差额进 ``adjust_amount``，留痕 action=manual；
- 余额为 0 且不传金额 → 80004；调整后总额 ≤ 0 → 80005；
- ``POST /settlements/{sid}/adjust``：待开票/已驳回可调，开票审批中拒绝（80001）；
- 报价转合同回填 ``ctr_contract.quotation_id``（双向链）。
"""

import uuid

import pytest
from conftest import uscc_no
from sqlalchemy import text
from test_finance_flow import _approved_contract, _confirm_settlement

_FLOW_KEYS = ("flow.task.enabled", "flow.settlement.enabled")



@pytest.fixture(autouse=True)
def _manual_flows():
    """临时关掉任务 / 结算的流程总开关，让本文件专注验金额口径（与流程无关）。

    开关关闭时结算创建走**人工直通**（FB202612170001 P0-1 后的口径：即使种子已带
    settlement_approve 定义，开关关 = 恢复直通，不发起审批也不报 70006）。
    用完即还原，不影响其它用例。
    """
    from app.core.db import SessionLocal
    from app.modules.settings import service as settings_svc

    db = SessionLocal()
    saved: dict[str, str | None] = {}
    keys_touched: list[str] = []
    try:
        for key in _FLOW_KEYS:
            row = db.execute(text("SELECT value FROM sys_config WHERE `key` = :k"), {"k": key}).first()
            saved[key] = row[0] if row else None
            if row:
                db.execute(text("UPDATE sys_config SET value = '0' WHERE `key` = :k"), {"k": key})
            else:
                db.execute(
                    text(
                        "INSERT INTO sys_config (`key`, value, remark, version, deleted) "
                        "VALUES (:k, '0', 'test', 0, 0)"
                    ),
                    {"k": key},
                )
            # 开关值有 Redis 共享缓存（settings._raw_value）——直接写库必须失效缓存，
            # 否则 flag() 仍读到旧值（种子带定义后开关才真正参与结算分支决策）。
            keys_touched.append(key)
        db.commit()
        for key in keys_touched:
            settings_svc.invalidate_switch(key)
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                db.execute(text("DELETE FROM sys_config WHERE `key` = :k"), {"k": key})
            else:
                db.execute(text("UPDATE sys_config SET value = :v WHERE `key` = :k"), {"k": key, "v": value})
            settings_svc.invalidate_switch(key)
        db.commit()
        db.close()


def _task_for(client, headers, cid: int) -> int:
    suf = uuid.uuid4().hex[:8]
    r = client.post(
        "/api/v1/task/tasks", headers=headers, json={"task_name": f"结算任务_{suf}", "contract_id": cid}
    ).json()
    assert r["code"] == 0, r
    tid = r["data"]["id"]
    for action, expect in (("submit", "in_progress"), ("finish", "finished")):
        r = client.post(f"/api/v1/task/tasks/{tid}/{action}", headers=headers).json()
        assert r["code"] == 0 and r["data"]["status"] == expect, (action, r)
    return tid


def test_settlement_amount_derived(client, admin_headers):
    """不传金额 → 结算金额 = 合同可开票余额；留痕一条 derive。"""
    headers = admin_headers
    cid = _approved_contract(client, headers, amount=20000)
    tid = _task_for(client, headers, cid)

    opts = client.get("/api/v1/finance/settlements/task-options", headers=headers).json()["data"]
    opt = next(o for o in opts if o["value"] == tid)
    assert opt["suggestedAmount"] == 20000.0

    r = client.post("/api/v1/finance/settlements", headers=headers, json={"task_id": tid}).json()
    assert r["code"] == 0, r
    sid = r["data"]["id"]
    assert r["data"]["amount"] == 20000.0
    assert r["data"]["baseAmount"] == 20000.0
    assert r["data"]["adjustAmount"] == 0.0
    assert r["data"]["invoiceableAmount"] == 20000.0

    d = client.get(f"/api/v1/finance/settlements/{sid}", headers=headers).json()["data"]
    assert d["contractBalance"] == 20000.0
    assert [x["action"] for x in d["adjustRecords"]] == ["derive"]
    assert d["adjustRecords"][0]["afterAmount"] == 20000.0
    assert d["adjustRecords"][0]["baseAmount"] == 20000.0


def test_settlement_amount_manual_trail(client, admin_headers):
    """传金额 → 差额进人工调整；调整端点写第二条留痕。"""
    headers = admin_headers
    cid = _approved_contract(client, headers, amount=20000)
    tid = _task_for(client, headers, cid)

    r = client.post(
        "/api/v1/finance/settlements",
        headers=headers,
        json={"task_id": tid, "amount": 15000, "adjust_reason": "扣减已收预付款"},
    ).json()
    assert r["code"] == 0, r
    sid = r["data"]["id"]
    assert r["data"]["amount"] == 15000.0
    assert r["data"]["baseAmount"] == 20000.0
    assert r["data"]["adjustAmount"] == -5000.0

    d = client.get(f"/api/v1/finance/settlements/{sid}", headers=headers).json()["data"]
    assert d["adjustRecords"][0]["action"] == "manual"
    assert d["adjustRecords"][0]["reason"] == "扣减已收预付款"
    assert d["adjustRecords"][0]["delta"] == 15000.0

    # 增量调整：15000 → 12000（基数按「排除自身」重算，仍是 20000）
    r = client.post(
        f"/api/v1/finance/settlements/{sid}/adjust",
        headers=headers,
        json={"delta": -3000, "reason": "客户要求再让 3000"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["amount"] == 12000.0
    assert r["data"]["baseAmount"] == 20000.0
    assert r["data"]["adjustAmount"] == -8000.0

    d = client.get(f"/api/v1/finance/settlements/{sid}", headers=headers).json()["data"]
    assert [x["action"] for x in d["adjustRecords"]] == ["manual", "manual"]
    assert d["adjustRecords"][1]["beforeAmount"] == 15000.0
    assert d["adjustRecords"][1]["afterAmount"] == 12000.0
    assert d["adjustRecords"][1]["delta"] == -3000.0
    assert d["adjustRecords"][1]["reason"] == "客户要求再让 3000"

    # 调整后总额 ≤ 0 → 80005
    r = client.post(
        f"/api/v1/finance/settlements/{sid}/adjust",
        headers=headers,
        json={"delta": -999999, "reason": "非法"},
    ).json()
    assert r["code"] == 80005, r

    # 开票审批中不允许再调（80001）
    _confirm_settlement(client, headers, sid)
    r = client.post(f"/api/v1/finance/settlements/{sid}/apply-invoice", headers=headers, json={}).json()
    assert r["code"] == 0 and r["data"]["status"] == "invoicing", r
    r = client.post(
        f"/api/v1/finance/settlements/{sid}/adjust",
        headers=headers,
        json={"amount": 100, "reason": "开票中不应可调"},
    ).json()
    assert r["code"] == 80001, r


def test_settlement_amount_required_when_balance_exhausted(client, admin_headers):
    """同合同余额被前一张结算单占满 → 不传金额时报 80004。"""
    headers = admin_headers
    cid = _approved_contract(client, headers, amount=5000)

    tid1 = _task_for(client, headers, cid)
    r = client.post("/api/v1/finance/settlements", headers=headers, json={"task_id": tid1}).json()
    assert r["code"] == 0 and r["data"]["amount"] == 5000.0, r

    tid2 = _task_for(client, headers, cid)
    r = client.post("/api/v1/finance/settlements", headers=headers, json={"task_id": tid2}).json()
    assert r["code"] == 80004, r

    # 手工录入仍然放行（人工口径），差额进留痕
    r = client.post("/api/v1/finance/settlements", headers=headers, json={"task_id": tid2, "amount": 3000}).json()
    assert r["code"] == 0, r
    assert r["data"]["baseAmount"] == 0.0
    assert r["data"]["adjustAmount"] == 3000.0


def test_contract_quotation_link(client, admin_headers, db):
    """合同 ↔ 报价单双向链：入参校验（不存在 → 10002）+ 报价转合同回填 quotation_id。"""
    headers = admin_headers
    suf = uuid.uuid4().hex[:8]
    cust = client.post(
        "/api/v1/crm/customers",
        headers=headers,
        json={"name": f"报价客户_{suf}", "tax_no": uscc_no(suf), "status": "enabled"},
    ).json()
    assert cust["code"] == 0, cust

    # 合同入参给不存在的报价单 → 10002
    r = client.post(
        "/api/v1/contract/contracts",
        headers=headers,
        json={"name": f"报价合同_{suf}", "customer_id": cust["data"]["id"], "quotation_id": 99999999},
    ).json()
    assert r["code"] == 10002, r

    # 新建合同不带报价单 → quotationId 为空
    r = client.post(
        "/api/v1/contract/contracts",
        headers=headers,
        json={"name": f"报价合同_{suf}", "customer_id": cust["data"]["id"], "amount": 1000},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["quotationId"] is None

    # 报价转合同 → 双向可查
    from sqlalchemy import select

    from app.modules.auth.models import User
    from app.modules.contract.models import Contract
    from app.modules.sales import service as sales_svc
    from app.modules.sales.models import SalesQuotation

    admin = db.scalar(select(User).where(User.username == "admin"))
    q = SalesQuotation(
        quote_no=f"BJ-{suf}",
        title=f"报价_{suf}",
        customer_id=cust["data"]["id"],
        customer_name=f"报价客户_{suf}",
        total_amount=1000,
        status="accepted",
    )
    db.add(q)
    db.flush()
    out = sales_svc.to_contract(db, admin, q.id)
    assert out["duplicated"] is False
    c = db.get(Contract, out["contractId"])
    assert c.quotation_id == q.id
    assert q.contract_id == c.id
    db.rollback()
