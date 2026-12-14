"""资源总控（B2，0.47.0）：统一码 / 别名 / 分类 / 跨域同步。"""

from __future__ import annotations

import re
import uuid

from app.core.db import SessionLocal
from app.modules.asset.models import Item

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/asset"
_CODE_RE = re.compile(r"^[A-Z0-9]-[A-Z0-9]{2}-[A-Z0-9]{2}-[A-Z0-9]{2}-[A-Z0-9]{2}-\d{4}-\d{4}$")


def _resource_of_equipment(client, headers) -> dict:
    equipment_no = f"RC{SUF}"
    r = client.post(
        f"{BASE}/equipments",
        headers=headers,
        json={"equipmentNo": equipment_no, "name": f"资源用例设备_{SUF}", "category": "test", "status": "running"},
    ).json()
    assert r["code"] == 0, r
    resources = client.get(f"{BASE}/resources", headers=headers, params={"q": equipment_no}).json()
    assert resources["code"] == 0, resources
    assert resources["data"]["total"] >= 1
    return resources["data"]["items"][0]


def test_resource_list_detail_and_code(client, admin_headers):
    res = _resource_of_equipment(client, admin_headers)
    assert res["name"] == f"资源用例设备_{SUF}"
    assert res["legacyCode"].startswith("RC")

    r = client.get(f"{BASE}/resources/{res['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert "eventItems" in r["data"] and "instrumentItems" in r["data"]

    r = client.post(f"{BASE}/resources/{res['id']}/code", headers=admin_headers, json={}).json()
    assert r["code"] == 0, r
    code = r["data"]["code"]
    assert _CODE_RE.match(code), code

    # 旧业务码 → 统一码
    r = client.get(f"{BASE}/resources/aliases", headers=admin_headers, params={"q": res["legacyCode"]}).json()
    assert r["code"] == 0, r
    assert r["data"]["resourceCode"] == code

    r = client.put(
        f"{BASE}/resources/{res['id']}",
        headers=admin_headers,
        json={"categoryName": f"测试大类_{SUF}", "location": "北城 1 楼"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["categoryName"] == f"测试大类_{SUF}"


def test_resource_counts_and_categories(client, admin_headers):
    r = client.get(f"{BASE}/resources/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["all"] >= 1
    assert "byObjectType" in r["data"]

    r = client.get(f"{BASE}/resource-categories", headers=admin_headers, params={"q": "A01", "limit": 300}).json()
    assert r["code"] == 0, r
    assert r["data"]["items"], r
    assert len(r["data"]["items"]) >= 10


def test_sync_other_domains(client, admin_headers):
    code = f"RC-ITEM-{SUF}"
    db = SessionLocal()
    try:
        db.add(Item(code=code, name=f"同步物料_{SUF}", category="备件", unit="个", unit_price=10))
        db.commit()
    finally:
        db.close()

    r = client.post(f"{BASE}/resources/sync", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["item"] >= 1

    r = client.get(f"{BASE}/resources", headers=admin_headers, params={"q": code}).json()
    assert r["code"] == 0, r
    assert r["data"]["total"] >= 1
    item = r["data"]["items"][0]
    assert item["objectType"] == "material"
    assert item["legacyCode"] == code


def test_backfill_codes(client, admin_headers):
    r = client.post(f"{BASE}/resources/backfill-codes", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["scanned"] >= 1
