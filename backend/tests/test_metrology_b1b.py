"""资产计量 B1b HTTP 契约（0.45.0）：期间核查 / 不确定度 / 标准物质 / 溯源链。"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from app.core.db import SessionLocal
from app.modules.asset.metrology_models import CrmBatch, CrmIssue

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/asset"
TODAY = date.today()
D = lambda offset: (TODAY + timedelta(days=offset)).strftime("%Y-%m-%d")  # noqa: E731


def _instrument(client, headers, name: str | None = None) -> dict:
    r = client.post(
        f"{BASE}/metrology/instruments",
        headers=headers,
        json={
            "instrumentName": name or f"B1B器具_{SUF}",
            "category": "calibrate",
            "cycleMonths": 12,
            "lastDate": D(-10),
        },
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _template(client, headers) -> dict:
    r = client.post(
        f"{BASE}/metrology/check-templates",
        headers=headers,
        json={"name": f"核查模板_{SUF}", "instrumentType": "general", "cycleMonths": 6, "sdr": 0.5},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def test_check_record_auto_judge_and_close(client, admin_headers):
    inst = _instrument(client, admin_headers)
    tpl = _template(client, admin_headers)
    assert tpl["templateNo"].startswith("MB-")

    r = client.post(
        f"{BASE}/metrology/check-records",
        headers=admin_headers,
        json={
            "instrumentNo": inst["instrumentNo"],
            "templateNo": tpl["templateNo"],
            "checkDate": D(0),
            "measuredValue": 10.0,
            "referenceValue": 10.1,
            "sdr": 0.5,
            "judgeMode": "auto",
        },
    ).json()
    assert r["code"] == 0, r
    rec = r["data"]
    assert rec["result"] == "pass"
    assert round(float(rec["deviationRatio"]), 4) == 0.2
    assert rec["status"] == "pending"

    # 偏离 → processing + deviation open，关闭必须填处置
    r = client.post(
        f"{BASE}/metrology/check-records",
        headers=admin_headers,
        json={
            "instrumentNo": inst["instrumentNo"],
            "checkDate": D(0),
            "measuredValue": 10.45,
            "referenceValue": 10.0,
            "sdr": 0.5,
            "judgeMode": "auto",
        },
    ).json()
    assert r["code"] == 0, r
    dev = r["data"]
    assert dev["result"] == "deviate"
    assert dev["status"] == "processing"
    assert dev["deviationStatus"] == "open"

    r = client.put(f"{BASE}/metrology/check-records/{dev['id']}/close", headers=admin_headers, json={}).json()
    assert r["code"] == 97021, r
    r = client.put(
        f"{BASE}/metrology/check-records/{dev['id']}/close",
        headers=admin_headers,
        json={"action": f"复测合格_{SUF}", "handler": f"计量员_{SUF}"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "closed"
    assert r["data"]["deviationStatus"] == "closed"


def test_uncertainty_calc_and_transition(client, admin_headers):
    inst = _instrument(client, admin_headers)
    payload = {
        "instrumentNo": inst["instrumentNo"],
        "parameter": f"压力_{SUF}",
        "measuredValue": "10",
        "unit": "MPa",
        "coverageFactor": 2,
        "components": [
            {"name": "重复性", "type": "A", "compValue": 0.1, "divisor": 1, "sensitivity": 1},
            {"name": "标准器", "type": "B", "compValue": 0.2, "divisor": 2, "sensitivity": 1},
        ],
    }
    r = client.post(f"{BASE}/metrology/uncertainties", headers=admin_headers, json=payload).json()
    assert r["code"] == 0, r
    rec = r["data"]
    assert rec["recordNo"].startswith("BD-")
    assert round(float(rec["uc"]), 4) == 0.1414
    assert round(float(rec["expandedU"]), 4) == 0.2828
    assert round(float(rec["relativeU"]), 2) == 2.83
    assert len(rec["components"]) == 2

    r = client.post(
        f"{BASE}/metrology/uncertainties/{rec['id']}/transition",
        headers=admin_headers,
        json={"action": "submit"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "reviewing"
    r = client.post(
        f"{BASE}/metrology/uncertainties/{rec['id']}/transition",
        headers=admin_headers,
        json={"action": "approve"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "effective"

    r = client.get(f"{BASE}/metrology/uncertainties/summary", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["effective"] >= 1


def test_crm_batch_issue_two_person_review(client, admin_headers):
    batch_no = f"CRM-{SUF}"
    r = client.post(
        f"{BASE}/metrology/crm-batches",
        headers=admin_headers,
        json={
            "batchNo": batch_no,
            "materialName": f"标准物质_{SUF}",
            "expiryDate": D(200),
            "stockQty": 10,
            "minStock": 2,
            "unit": "支",
        },
    ).json()
    assert r["code"] == 0, r
    batch = r["data"]
    assert batch["expiryLevel"] == "normal"

    # 领用 3 支 → 待复核，库存不动
    r = client.post(
        f"{BASE}/metrology/crm-issues",
        headers=admin_headers,
        json={"batchNo": batch_no, "qty": 3, "usedBy": f"user_{SUF}", "purpose": "校准"},
    ).json()
    assert r["code"] == 0, r
    issue = r["data"]
    assert issue["status"] == "pending"
    db = SessionLocal()
    try:
        assert float(db.get(CrmBatch, batch["id"]).stock_qty) == 10
    finally:
        db.close()

    r = client.post(
        f"{BASE}/metrology/crm-issues/{issue['id']}/review",
        headers=admin_headers,
        json={"approve": True, "remark": "同意"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approved"
    assert float(r["data"]["stockAfter"]) == 7
    db = SessionLocal()
    try:
        assert float(db.get(CrmBatch, batch["id"]).stock_qty) == 7
        assert db.get(CrmIssue, issue["id"]).status == "approved"
    finally:
        db.close()

    # 复核人 = 领用人 → 拒绝
    r = client.post(
        f"{BASE}/metrology/crm-issues",
        headers=admin_headers,
        json={"batchNo": batch_no, "qty": 1, "usedBy": "系统管理员", "purpose": "校准"},
    ).json()
    assert r["code"] == 0, r
    r = client.post(
        f"{BASE}/metrology/crm-issues/{r['data']['id']}/review",
        headers=admin_headers,
        json={"approve": True},
    ).json()
    assert r["code"] == 97022, r


def test_trace_chain_levels_and_integrity(client, admin_headers):
    inst = _instrument(client, admin_headers)
    r = client.post(
        f"{BASE}/metrology/trace/nodes",
        headers=admin_headers,
        json={"nodeType": "instrument", "instrumentNo": inst["instrumentNo"], "name": f"器具节点_{SUF}"},
    ).json()
    assert r["code"] == 0, r
    instrument_node = r["data"]

    def node(node_type: str, name: str) -> dict:
        r = client.post(
            f"{BASE}/metrology/trace/nodes",
            headers=admin_headers,
            json={"nodeType": node_type, "name": name, "cnasNo": f"CNAS-{SUF}"},
        ).json()
        assert r["code"] == 0, r
        return r["data"]

    org = node("org", f"机构_{SUF}")
    std = node("std", f"公用标准_{SUF}")
    national = node("national", f"国家基准_{SUF}")

    # 越级（器具 → 标准）应拒绝
    r = client.post(
        f"{BASE}/metrology/trace/edges",
        headers=admin_headers,
        json={"fromNodeId": instrument_node["id"], "toNodeId": std["id"]},
    ).json()
    assert r["code"] == 97023, r

    for src, dst in ((instrument_node, org), (org, std), (std, national)):
        r = client.post(
            f"{BASE}/metrology/trace/edges",
            headers=admin_headers,
            json={"fromNodeId": src["id"], "toNodeId": dst["id"], "certNo": f"CERT-{SUF}"},
        ).json()
        assert r["code"] == 0, r

    r = client.get(f"{BASE}/metrology/trace/chain/{instrument_node['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["complete"] is True
    assert len(r["data"]["steps"]) == 4

    r = client.get(f"{BASE}/metrology/trace/integrity", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["total"] >= 1


def test_strong_standard_ledger(client, admin_headers):
    r = client.get(
        f"{BASE}/metrology/strong-standards",
        headers=admin_headers,
        params={"q": "SP_PRESSURE"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["total"] >= 1
    assert r["data"]["items"][0]["categoryCode"] == "SP_PRESSURE"


def test_scan_picks_crm_and_check(client, admin_headers):
    batch_no = f"CRM-SCAN-{SUF}"
    client.post(
        f"{BASE}/metrology/crm-batches",
        headers=admin_headers,
        json={"batchNo": batch_no, "materialName": f"临期物质_{SUF}", "expiryDate": D(10), "stockQty": 1},
    )
    inst = _instrument(client, admin_headers)
    client.post(
        f"{BASE}/metrology/check-records",
        headers=admin_headers,
        json={"instrumentNo": inst["instrumentNo"], "checkDate": D(0), "nextDate": D(10)},
    )
    r = client.post(
        "/api/v1/modelcenter/qc/scan",
        headers=admin_headers,
        json={"kinds": ["crm_expiry", "check_overdue"]},
    ).json()
    assert r["code"] == 0, r
    refs = {i["refNo"] for i in r["data"]["items"]}
    assert batch_no in refs or any(i["refTable"] == "ast_crm_batch" for i in r["data"]["items"])
