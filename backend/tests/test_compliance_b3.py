"""资产合规 B3（0.47.0）：检测登记拦截 / 影响追溯 / 证据包 / 安装验证 / 改装。"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.asset.compliance_models import DetectionTask
from app.modules.asset.compliance_service import assert_report_usable
from app.modules.asset.metrology_models import MetrologyInstrument, Resource

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/asset"
TODAY = date.today()
D = lambda offset: (TODAY + timedelta(days=offset)).strftime("%Y-%m-%d")  # noqa: E731


def _qualified_resource(client, headers) -> tuple[str, int]:
    tag = uuid.uuid4().hex[:8]
    r = client.post(
        f"{BASE}/metrology/instruments",
        headers=headers,
        json={"instrumentName": f"合规器具_{tag}", "category": "calibrate", "cycleMonths": 12, "lastDate": D(-1)},
    ).json()
    assert r["code"] == 0, r
    inst = r["data"]
    r = client.post(
        f"{BASE}/metrology/certificates",
        headers=headers,
        json={
            "certNo": f"CERT-COMP-{tag}",
            "instrumentNo": inst["instrumentNo"],
            "conclusion": "qualified",
            "issueDate": D(0),
            "validTo": D(365),
        },
    ).json()
    assert r["code"] == 0, r
    return inst["instrumentNo"], inst["resourceId"]


def test_detection_create_register_and_block(client, admin_headers):
    code, rid = _qualified_resource(client, admin_headers)

    r = client.get(f"{BASE}/usable-resources", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert any(x["resourceId"] == rid for x in r["data"]["items"]), r["data"]

    r = client.post(
        f"{BASE}/detection-tasks",
        headers=admin_headers,
        json={"resourceCode": code, "project": f"项目_{SUF}", "paramScope": "", "startedAt": D(0)},
    ).json()
    assert r["code"] == 0, r
    task = r["data"]
    assert task["status"] == "open"
    assert task["taskNo"].startswith("DT-")

    r = client.post(
        f"{BASE}/detection-tasks/{task['id']}/report",
        headers=admin_headers,
        json={"reportNo": f"BG-COMP-{SUF}"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "closed"

    # 设备停用 → 再登记被拦截，但 blocked 行落库
    db = SessionLocal()
    try:
        inst = db.scalar(select(MetrologyInstrument).where(MetrologyInstrument.resource_code == code))
        inst.status = "stopped"
        res = db.get(Resource, rid)
        res.metrology_status = "stopped"
        db.commit()
    finally:
        db.close()

    r = client.post(
        f"{BASE}/detection-tasks",
        headers=admin_headers,
        json={"resourceCode": code, "project": f"拦截项目_{SUF}"},
    ).json()
    assert r["code"] == 97025, r

    r = client.get(
        f"{BASE}/detection-tasks",
        headers=admin_headers,
        params={"filters[status]": "blocked", "q": code},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["total"] >= 1

    db = SessionLocal()
    try:
        blocked = db.scalar(
            select(DetectionTask).where(
                DetectionTask.resource_code == code,
                DetectionTask.status == "blocked",
                DetectionTask.deleted == 0,
            )
        )
        assert blocked is not None and blocked.block_reason
    finally:
        db.close()

    # 报告签章闸门（服务层）：已登记报告的设备停用 → 97025
    from app.core.exceptions import BizException

    db = SessionLocal()
    try:
        try:
            assert_report_usable(db, f"BG-COMP-{SUF}")
        except BizException as exc:
            assert exc.code == 97025, exc.code
        else:  # pragma: no cover
            raise AssertionError("expected 97025")
    finally:
        db.close()


def test_impact_trace_and_evidence(client, admin_headers):
    code, rid = _qualified_resource(client, admin_headers)
    r = client.post(
        f"{BASE}/impact-traces",
        headers=admin_headers,
        json={
            "resourceCode": code,
            "sourceType": "fault",
            "sourceRef": f"F-{SUF}",
            "windowFrom": D(-30),
            "windowTo": D(0),
            "owner": f"负责人_{SUF}",
        },
    ).json()
    assert r["code"] == 0, r
    trace = r["data"]
    assert trace["traceNo"].startswith("YX-")

    r = client.post(
        f"{BASE}/impact-traces/{trace['id']}/close",
        headers=admin_headers,
        json={"conclusion": "no_impact", "affectedReports": "", "remark": "复测无影响"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "closed"
    assert r["data"]["conclusion"] == "no_impact"

    r = client.get(f"{BASE}/evidence/{rid}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["resource"]["id"] == rid
    assert "certificates" in r["data"] and "counts" in r["data"]


def test_install_and_modification_ledgers(client, admin_headers):
    code, _ = _qualified_resource(client, admin_headers)
    r = client.post(
        f"{BASE}/install-records",
        headers=admin_headers,
        json={"resourceCode": code, "stage": "IQ", "conclusion": "pending", "planDate": D(7)},
    ).json()
    assert r["code"] == 0, r
    install = r["data"]
    assert install["installNo"].startswith("AZ-")
    assert install["status"] == "pending"

    r = client.post(
        f"{BASE}/install-records/{install['id']}/transition",
        headers=admin_headers,
        json={"action": "pass", "values": {}},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "pass"

    r = client.post(
        f"{BASE}/modification-orders",
        headers=admin_headers,
        json={"resourceCode": code, "reason": f"改装_{SUF}", "planDate": D(7)},
    ).json()
    assert r["code"] == 0, r
    mod = r["data"]
    assert mod["modNo"].startswith("GG-")
    assert mod["status"] == "draft"

    r = client.post(
        f"{BASE}/modification-orders/{mod['id']}/transition",
        headers=admin_headers,
        json={"action": "approve", "values": {}},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approved"
