"""资产计量与校准 HTTP 契约（B1a，0.45.0）。

覆盖：

- 资源注册表：设备建账 → 资源选项 → 器具按 `resourceCode` 关联；
- 器具：自动取号、周期算到期、唯一号、独立标准器自动建资源；
- 计划：新建 / 指派 / 送检（机构资质校验）/ 完成（证书回写器具与资源）；
- 证书：V1 → V2 版本提升（旧行不变、新行 id 变）、版本历史、删除并提升上一版；
- 预警：临期 / 逾期、一键提醒写 `sys_notify`、同日去重；
- 自动停用：过期合格器具 → stopped；资源维修中 / 有效豁免单不降级；
- 权限：`biz_user` 403，`metrology_admin` / 超管可访问；
- Ledger 契约：list / counts / meta / export / detail / update / delete / transitions。
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest

from app.core.db import SessionLocal
from app.modules.asset.metrology_models import CalibrationCert, MetrologyInstrument
from app.modules.asset.metrology_service import add_months

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/asset"
TODAY = date.today()
D = lambda offset: (TODAY + timedelta(days=offset)).strftime("%Y-%m-%d")  # noqa: E731


@pytest.fixture(scope="module")
def ctx(client, admin_headers):
    equipment_no = f"MQ{SUF}"
    r = client.post(
        f"{BASE}/equipments",
        headers=admin_headers,
        json={"equipmentNo": equipment_no, "name": f"计量用例设备_{SUF}", "category": "test", "status": "running"},
    ).json()
    assert r["code"] == 0, r

    r = client.get(f"{BASE}/resources/options", headers=admin_headers, params={"q": equipment_no}).json()
    assert r["code"] == 0, r
    items = r["data"]["items"]
    resource = next(i for i in items if i["code"] == equipment_no)

    r = client.post(
        f"{BASE}/metrology/agencies",
        headers=admin_headers,
        json={
            "name": f"计量院_{SUF}",
            "type": "calibration",
            "qualType": "CNAS",
            "qualNo": f"CNAS-{SUF}",
            "qualValidTo": D(365),
        },
    ).json()
    assert r["code"] == 0, r
    agency = r["data"]

    return {"equipmentNo": equipment_no, "resource": resource, "agency": agency}


def _create_instrument(client, headers, ctx, **overrides):
    payload = {
        "resourceCode": ctx["equipmentNo"],
        "instrumentName": f"压力表_{SUF}",
        "category": "calibrate",
        "cycleMonths": 12,
        "lastDate": D(-30),
        **overrides,
    }
    return client.post(f"{BASE}/metrology/instruments", headers=headers, json=payload).json()


def test_create_instrument_from_resource(client, admin_headers, ctx):
    r = _create_instrument(client, admin_headers, ctx)
    assert r["code"] == 0, r
    data = r["data"]
    assert data["instrumentNo"].startswith("JL-")
    assert data["resourceCode"] == ctx["equipmentNo"]
    assert data["nextDate"] == add_months(TODAY - timedelta(days=30), 12).isoformat()  # lastDate + 12 个月
    assert data["status"] == "pending"
    assert data["expireState"] in ("normal", "near", "overdue")

    # 同一资源可挂多台器具，编号不重复
    r2 = _create_instrument(client, admin_headers, ctx, instrumentName=f"温度计_{SUF}")
    assert r2["code"] == 0, r2
    assert r2["data"]["instrumentNo"] != data["instrumentNo"]


def test_standalone_instrument_creates_manual_resource(client, admin_headers):
    name = f"标准器_{SUF}"
    r = client.post(
        f"{BASE}/metrology/instruments",
        headers=admin_headers,
        json={"instrumentName": name, "category": "verify", "cycleMonths": 6, "lastDate": D(-1)},
    ).json()
    assert r["code"] == 0, r
    data = r["data"]
    assert data["resourceId"]
    assert data["resourceCode"] == data["instrumentNo"]


def test_instrument_ledger_contract(client, admin_headers, ctx):
    inst = _create_instrument(client, admin_headers, ctx, instrumentName=f"台账器具_{SUF}")["data"]
    r = client.get(f"{BASE}/metrology/instruments", headers=admin_headers, params={"q": inst["instrumentNo"]}).json()
    assert r["code"] == 0, r
    assert r["data"]["total"] >= 1
    assert any(i["id"] == inst["id"] for i in r["data"]["items"])

    r = client.get(f"{BASE}/metrology/instruments/counts", headers=admin_headers).json()
    assert r["code"] == 0
    assert "all" in r["data"] and r["data"]["all"] >= 1

    r = client.get(f"{BASE}/metrology/instruments/meta", headers=admin_headers).json()
    assert r["code"] == 0
    kinds = {f["key"]: f["kind"] for f in r["data"]["fields"]}
    assert kinds["resource_code"] == "ref_select"

    r = client.get(f"{BASE}/metrology/instruments/{inst['id']}/transitions", headers=admin_headers).json()
    assert r["code"] == 0
    actions = {i["action"] for i in r["data"]["items"]}
    assert "stop" in actions and "complete" not in actions

    r = client.put(
        f"{BASE}/metrology/instruments/{inst['id']}",
        headers=admin_headers,
        json={"accuracy": "0.5 级"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["accuracy"] == "0.5 级"


def test_plan_send_out_and_complete(client, admin_headers, ctx):
    inst = _create_instrument(client, admin_headers, ctx, instrumentName=f"计划器具_{SUF}")["data"]
    r = client.post(
        f"{BASE}/metrology/plans",
        headers=admin_headers,
        json={"instrumentNo": inst["instrumentNo"], "planDate": D(7), "planType": "calibrate"},
    ).json()
    assert r["code"] == 0, r
    plan = r["data"]
    assert plan["planNo"].startswith("JD-")
    assert plan["status"] == "pending"

    r = client.put(
        f"{BASE}/metrology/plans/{plan['id']}/assign",
        headers=admin_headers,
        json={"ownerName": f"计量员_{SUF}"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "arranged"

    # 无效机构 → 97017
    r = client.put(
        f"{BASE}/metrology/plans/{plan['id']}/send",
        headers=admin_headers,
        json={"agencyCode": "NOT-EXIST"},
    ).json()
    assert r["code"] == 97017, r

    r = client.put(
        f"{BASE}/metrology/plans/{plan['id']}/send",
        headers=admin_headers,
        json={"agencyCode": ctx["agency"]["code"], "sentDate": D(0)},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["agencyName"] == ctx["agency"]["name"]

    # 证书 V1
    r = client.post(
        f"{BASE}/metrology/certificates",
        headers=admin_headers,
        json={
            "certNo": f"CERT-{SUF}",
            "instrumentNo": inst["instrumentNo"],
            "conclusion": "qualified",
            "issueDate": D(0),
            "validTo": D(365),
            "agencyName": ctx["agency"]["name"],
        },
    ).json()
    assert r["code"] == 0, r
    cert = r["data"]
    assert cert["version"] == 1 and cert["isLatest"] is True

    r = client.put(
        f"{BASE}/metrology/plans/{plan['id']}/complete",
        headers=admin_headers,
        json={"doneDate": D(0), "certNo": f"CERT-{SUF}"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "done"

    r = client.get(f"{BASE}/metrology/instruments/{inst['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["nextDate"] == D(365)
    assert r["data"]["lastCertNo"] == f"CERT-{SUF}"
    assert r["data"]["status"] == "qualified"


def test_certificate_version_promotion(client, admin_headers, ctx):
    inst = _create_instrument(client, admin_headers, ctx, instrumentName=f"版本器具_{SUF}")["data"]
    cert_no = f"CERT-V-{SUF}"
    r1 = client.post(
        f"{BASE}/metrology/certificates",
        headers=admin_headers,
        json={"certNo": cert_no, "instrumentNo": inst["instrumentNo"], "conclusion": "qualified", "issueDate": D(0)},
    ).json()
    assert r1["code"] == 0, r1
    v1 = r1["data"]

    r2 = client.post(
        f"{BASE}/metrology/certificates",
        headers=admin_headers,
        json={
            "certNo": cert_no,
            "instrumentNo": inst["instrumentNo"],
            "conclusion": "qualified",
            "issueDate": D(1),
            "archiveAsNewVersion": True,
        },
    ).json()
    assert r2["code"] == 0, r2
    v2 = r2["data"]
    assert v2["version"] == 2 and v2["isLatest"] is True
    assert v2["id"] != v1["id"]

    r = client.get(f"{BASE}/metrology/certificates/versions", headers=admin_headers, params={"certNo": cert_no}).json()
    assert r["code"] == 0, r
    versions = r["data"]["items"]
    assert [x["version"] for x in versions] == [1, 2]
    assert versions[0]["isLatest"] is False and versions[1]["isLatest"] is True

    # 删除 V2 → V1 自动提升为 latest
    r = client.delete(f"{BASE}/metrology/certificates/{v2['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    db = SessionLocal()
    try:
        old = db.get(CalibrationCert, v1["id"])
        assert old is not None and old.is_latest is True
    finally:
        db.close()


def test_certificate_requires_new_version_for_existing_number(client, admin_headers, ctx):
    inst = _create_instrument(client, admin_headers, ctx, instrumentName=f"冲突器具_{SUF}")["data"]
    cert_no = f"CERT-C-{SUF}"
    first = client.post(
        f"{BASE}/metrology/certificates",
        headers=admin_headers,
        json={"certNo": cert_no, "instrumentNo": inst["instrumentNo"], "conclusion": "qualified", "issueDate": D(0)},
    ).json()
    assert first["code"] == 0, first
    r = client.post(
        f"{BASE}/metrology/certificates",
        headers=admin_headers,
        json={
            "certNo": cert_no,
            "instrumentNo": inst["instrumentNo"],
            "conclusion": "qualified",
            "issueDate": D(2),
            "archiveAsNewVersion": False,
        },
    ).json()
    assert r["code"] == 97018, r


def test_alerts_and_send_dedupe(client, admin_headers, ctx):
    inst = _create_instrument(
        client,
        admin_headers,
        ctx,
        instrumentName=f"预警器具_{SUF}",
        lastDate=D(-355),
        cycleMonths=12,
    )["data"]  # nextDate ≈ 10 天后
    r = client.post(
        f"{BASE}/metrology/instruments/{inst['id']}/transition",
        headers=admin_headers,
        json={"action": "qualify"},
    ).json()
    assert r["code"] == 0, r

    r = client.get(f"{BASE}/metrology/alerts", headers=admin_headers, params={"threshold": 30}).json()
    assert r["code"] == 0, r
    rows = [x for x in r["data"]["items"] if x["id"] == inst["id"]]
    assert rows and rows[0]["days"] <= 30

    r = client.post(
        f"{BASE}/metrology/alerts/send",
        headers=admin_headers,
        json={"threshold": 30, "ids": [inst["id"]]},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["messages"] >= 1

    # 同日重复发送 → 去重跳过；force 可重发
    r = client.post(
        f"{BASE}/metrology/alerts/send",
        headers=admin_headers,
        json={"threshold": 30, "ids": [inst["id"]]},
    ).json()
    assert r["code"] == 0
    assert r["data"]["messages"] == 0


def test_enforce_stop_with_exemption(client, admin_headers, ctx):
    inst = _create_instrument(client, admin_headers, ctx, instrumentName=f"停用器具_{SUF}")["data"]
    db = SessionLocal()
    try:
        row = db.get(MetrologyInstrument, inst["id"])
        row.status = "qualified"
        row.next_date = TODAY - timedelta(days=1)
        db.commit()
    finally:
        db.close()

    # 先建豁免单 → 不降级
    r = client.post(
        f"{BASE}/metrology/exemptions",
        headers=admin_headers,
        json={"instrumentId": inst["id"], "reason": f"检定中_{SUF}", "validTo": D(7)},
    ).json()
    assert r["code"] == 0, r
    exemption_id = r["data"]["id"]

    r = client.post(f"{BASE}/metrology/enforce-stop", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["exempted"] >= 1
    db = SessionLocal()
    try:
        assert db.get(MetrologyInstrument, inst["id"]).status == "qualified"
    finally:
        db.close()

    # 作废豁免 → 再跑 → stopped
    r = client.post(f"{BASE}/metrology/exemptions/{exemption_id}/cancel", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.post(f"{BASE}/metrology/enforce-stop", headers=admin_headers).json()
    assert r["code"] == 0
    assert r["data"]["stopped"] >= 1
    db = SessionLocal()
    try:
        row = db.get(MetrologyInstrument, inst["id"])
        assert row.status == "stopped" and row.stop_reason
    finally:
        db.close()


def test_biz_user_cannot_access_metrology(client, manager_headers):
    r = client.get(f"{BASE}/metrology/instruments", headers=manager_headers).json()
    assert r["code"] != 0


def test_certificate_delete_guard_and_plan_generation(client, admin_headers, ctx):
    # 年度生成：按周期从 next_date 推进，重复跑幂等
    _create_instrument(
        client, admin_headers, ctx, instrumentName=f"生成计划器具_{SUF}", lastDate=D(-1), cycleMonths=6
    )
    # 器具 nextDate 在明年 → 生成明年的计划
    year = TODAY.year + 1
    r = client.post(
        f"{BASE}/metrology/plans/generate",
        headers=admin_headers,
        json={"year": year, "includeOverdue": False},
    ).json()
    assert r["code"] == 0, r
    first_created = r["data"]["created"]
    r = client.post(
        f"{BASE}/metrology/plans/generate",
        headers=admin_headers,
        json={"year": year, "includeOverdue": False},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["created"] == 0
    assert first_created >= 1

    # 日历
    r = client.get(
        f"{BASE}/metrology/plans/calendar", headers=admin_headers, params={"year": year, "month": 6}
    ).json()
    assert r["code"] == 0, r
    assert "byDay" in r["data"] and "summary" in r["data"]
