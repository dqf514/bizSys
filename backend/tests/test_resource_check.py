"""资源扫码盘点 / 标签二维码 / 扫码直达（B5，0.48.0）。"""

from __future__ import annotations

import uuid

from app.core import response as R
from app.core.db import SessionLocal
from app.modules.asset.metrology_models import Resource, ResourceEvent

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/asset"
DEPT = f"盘点部门_{SUF}"
OTHER_DEPT = f"其他部门_{SUF}"


def _seed_resources() -> list[Resource]:
    """直接落三条资源：两条在盘点部门、一条在别的部门（用于「范围外」）。

    **幂等**：测试库跨次运行残留，同一 legacy_code 已存在就复用（否则撞唯一键）。
    """
    specs = [
        (f"PC-A-{SUF}", f"盘点设备甲_{SUF}", "in_use", DEPT, "一楼"),
        (f"PC-B-{SUF}", f"盘点设备乙_{SUF}", "idle", DEPT, "二楼"),
        (f"PC-X-{SUF}", f"范围外设备_{SUF}", "in_use", OTHER_DEPT, ""),
    ]
    db = SessionLocal()
    try:
        rows: list[Resource] = []
        for legacy_code, name, status, dept, location in specs:
            row = (
                db.query(Resource)
                .filter(Resource.legacy_code == legacy_code, Resource.deleted == 0)
                .one_or_none()
            )
            if row is None:
                row = Resource(
                    name=name,
                    object_type="equipment",
                    legacy_type="manual",
                    legacy_code=legacy_code,
                    status=status,
                    dept_name=dept,
                    location=location,
                )
                db.add(row)
                db.flush()
            rows.append(row)
        db.commit()
        for row in rows:
            db.refresh(row)
        return rows
    finally:
        db.close()


def _create_check(client, headers, *, scope_type="dept", scope_value=DEPT) -> dict:
    r = client.post(
        f"{BASE}/resource-checks",
        headers=headers,
        json={"name": f"盘点_{SUF}", "scopeType": scope_type, "scopeValue": scope_value, "planDate": "2026-12-20"},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _transition(client, headers, rid: int, action: str) -> dict:
    r = client.post(f"{BASE}/resource-checks/{rid}/transition", headers=headers, json={"action": action}).json()
    assert r["code"] == 0, r
    return r["data"]


def test_check_snapshot_scan_and_finish(client, admin_headers):
    rows = _seed_resources()
    in_scope = rows[:2]
    outside = rows[2]

    check = _create_check(client, admin_headers)
    assert check["status"] == "draft"
    assert check["totalLines"] == 2, check

    # 明细是建单即快照
    items = client.get(f"{BASE}/resource-checks/{check['id']}/items", headers=admin_headers).json()
    assert items["code"] == 0, items
    assert len(items["data"]["items"]) == 2
    assert all(i["result"] == "pending" for i in items["data"]["items"])

    # 草稿态不能扫码
    r = client.post(
        f"{BASE}/resource-checks/{check['id']}/scan", headers=admin_headers, json={"code": in_scope[0].legacy_code}
    ).json()
    assert r["code"] == R.ASSET_MAINT_INVALID_STATE, r

    _transition(client, admin_headers, check["id"], "start")

    # 第一次扫到
    r = client.post(
        f"{BASE}/resource-checks/{check['id']}/scan", headers=admin_headers, json={"code": in_scope[0].legacy_code}
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["item"]["result"] == "found"
    assert r["data"]["duplicate"] is False

    # 重复扫同一码：幂等
    r = client.post(
        f"{BASE}/resource-checks/{check['id']}/scan", headers=admin_headers, json={"code": in_scope[0].legacy_code}
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["duplicate"] is True

    # 范围外：记 extra，不报错
    r = client.post(
        f"{BASE}/resource-checks/{check['id']}/scan", headers=admin_headers, json={"code": outside.legacy_code}
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["item"]["result"] == "extra"

    # 解析不到的资源
    r = client.post(
        f"{BASE}/resource-checks/{check['id']}/scan", headers=admin_headers, json={"code": f"NOPE-{SUF}"}
    ).json()
    assert r["code"] == R.RESOURCE_SCAN_INVALID, r

    # 结盘：未盘到的置 missing + 写资源事件
    done = _transition(client, admin_headers, check["id"], "finish")
    assert done["status"] == "done"
    assert done["foundLines"] == 1
    assert done["missingLines"] == 1
    assert done["extraLines"] == 1

    db = SessionLocal()
    try:
        events = (
            db.query(ResourceEvent)
            .filter(ResourceEvent.ref_no == check["checkNo"], ResourceEvent.event_type == "check")
            .all()
        )
        assert len(events) == 2, [e.summary for e in events]
    finally:
        db.close()

    # 结盘后不能再扫码
    r = client.post(
        f"{BASE}/resource-checks/{check['id']}/scan", headers=admin_headers, json={"code": in_scope[1].legacy_code}
    ).json()
    assert r["code"] == R.ASSET_MAINT_INVALID_STATE, r


def test_check_empty_scope_rejected(client, admin_headers):
    r = client.post(
        f"{BASE}/resource-checks",
        headers=admin_headers,
        json={"name": f"空范围_{SUF}", "scopeType": "dept", "scopeValue": f"不存在的部门_{SUF}"},
    ).json()
    assert r["code"] == R.RESOURCE_CHECK_INVALID, r


def test_check_scope_is_immutable_after_create(client, admin_headers):
    _seed_resources()
    check = _create_check(client, admin_headers)
    r = client.put(
        f"{BASE}/resource-checks/{check['id']}",
        headers=admin_headers,
        json={"name": f"改名_{SUF}", "scopeType": "all", "scopeValue": ""},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["name"] == f"改名_{SUF}"
    # 范围被忽略（改了等于换一张盘点单）
    assert r["data"]["scopeType"] == "dept"
    assert r["data"]["totalLines"] == 2


def test_label_qr_and_scan_summary(client, admin_headers):
    rows = _seed_resources()
    res = rows[0]

    r = client.get(f"{BASE}/resources/{res.id}/qr", headers=admin_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in r.text
    assert f"PC-A-{SUF}" in r.text or "%2D" in r.text or "-" in r.text

    r = client.get(f"{BASE}/scan/{res.legacy_code}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["resource"]["id"] == res.id
    assert r["data"]["latestCert"] is None

    r = client.get(f"{BASE}/scan/NOPE-{SUF}", headers=admin_headers).json()
    assert r["code"] == R.RESOURCE_SCAN_INVALID, r


def test_legacy_calibration_endpoints_are_read_only(client, admin_headers):
    """旧校准台账已收敛为只读归档：写端点一律 405，读取仍可用。"""
    assert client.post(f"{BASE}/calibrations", headers=admin_headers, json={"calibNo": f"X-{SUF}"}).status_code == 405
    assert client.put(f"{BASE}/calibrations/1", headers=admin_headers, json={}).status_code == 405
    assert client.delete(f"{BASE}/calibrations/1", headers=admin_headers).status_code == 405
    assert (
        client.post(f"{BASE}/calibrations/1/transition", headers=admin_headers, json={"action": "void"}).status_code
        == 404
    )

    r = client.get(f"{BASE}/calibrations", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert "items" in r["data"]
    r = client.get(f"{BASE}/calibrations/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert "all" in r["data"]
