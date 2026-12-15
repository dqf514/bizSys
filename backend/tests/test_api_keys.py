"""后台 API Key 管理（0.54.0）：发放 / 权限范围 / 频率限制 / 调用历史 / 轮换停用。"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from app.core import response as R
from app.core.db import SessionLocal
from app.modules.admin.models import ApiKey

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/admin/api-keys"
PROJECTS = "/api/v1/project/projects"


def _create(client, headers, **extra) -> dict:
    body = {
        "name": f"接口Key_{SUF}",
        "permissions": ["project:list"],
        "rateLimitPerMinute": 60,
        "rateLimitPerDay": 0,
    }
    body.update(extra)
    r = client.post(BASE, headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _get(client, path, key: str):
    return client.get(path, headers={"X-API-Key": key}).json()


def test_create_list_and_use_key(client, admin_headers):
    data = _create(client, admin_headers)
    item, raw = data["item"], data["key"]
    assert raw.startswith("bsk_")
    assert item["keyPrefix"] == raw[:12]
    assert item["permissions"] == ["project:list"]
    assert "key" not in item and "keyHash" not in item

    # 列表不回明文也不回哈希
    lst = client.get(BASE, headers=admin_headers, params={"q": item["name"]}).json()
    assert lst["code"] == 0, lst
    assert lst["data"]["items"][0]["keyPrefix"] == raw[:12]
    assert "key" not in lst["data"]["items"][0]
    assert "keyHash" not in lst["data"]["items"][0]

    # 有权限的接口可用 API Key 访问
    ok = _get(client, PROJECTS, raw)
    assert ok["code"] == 0, ok

    # 未授权的接口被拒（403）
    denied = _get(client, "/api/v1/admin/users", raw)
    assert denied["code"] == R.AUTH_FORBIDDEN, denied


def test_wildcard_scope_and_permissions_catalog(client, admin_headers):
    cat = client.get(f"{BASE}/permissions", headers=admin_headers).json()
    assert cat["code"] == 0 and cat["data"]["wildcardAllowed"] is True
    codes = {x["code"] for x in cat["data"]["items"]}
    assert "project:list" in codes and "admin:user:list" in codes

    data = _create(client, admin_headers, name=f"通配Key_{SUF}", permissions=["project:*"])
    raw = data["key"]
    assert _get(client, PROJECTS, raw)["code"] == 0
    # project:* 覆盖 project:list 但不覆盖 admin:user:list
    assert _get(client, "/api/v1/admin/users", raw)["code"] == R.AUTH_FORBIDDEN

    full = _create(client, admin_headers, name=f"全部Key_{SUF}", permissions=["*"])
    assert _get(client, "/api/v1/admin/users", full["key"])["code"] == 0


def test_invalid_config_rejected(client, admin_headers):
    r = client.post(
        BASE, headers=admin_headers, json={"name": f"坏权限_{SUF}", "permissions": ["nope:perm"]}
    ).json()
    assert r["code"] == R.ADMIN_API_KEY_INVALID, r
    r = client.post(
        BASE, headers=admin_headers, json={"name": f"坏频率_{SUF}", "permissions": [], "rateLimitPerMinute": -1}
    ).json()
    assert r["code"] == R.ADMIN_API_KEY_INVALID, r
    r = client.post(
        BASE, headers=admin_headers, json={"name": f"过期_{SUF}", "permissions": [], "expiresAt": "2020-01-01"}
    ).json()
    assert r["code"] == R.ADMIN_API_KEY_INVALID, r


def test_disable_expire_and_rotate(client, admin_headers, db):
    data = _create(client, admin_headers, name=f"状态Key_{SUF}", permissions=["project:list"])
    kid, raw = data["item"]["id"], data["key"]

    # 停用
    r = client.put(f"{BASE}/{kid}", headers=admin_headers, json={"status": "disabled"}).json()
    assert r["code"] == 0 and r["data"]["status"] == "disabled", r
    assert _get(client, PROJECTS, raw)["code"] == R.API_KEY_INVALID

    # 重新启用 + 轮换：旧 Key 失效，新 Key 可用
    client.put(f"{BASE}/{kid}", headers=admin_headers, json={"status": "enabled"})
    rot = client.post(f"{BASE}/{kid}/rotate", headers=admin_headers).json()
    assert rot["code"] == 0, rot
    new_raw = rot["data"]["key"]
    assert new_raw != raw
    assert _get(client, PROJECTS, raw)["code"] == R.API_KEY_INVALID
    assert _get(client, PROJECTS, new_raw)["code"] == 0

    # 过期：直接改库模拟到期
    row = db.get(ApiKey, kid)
    row.expires_at = datetime.now() - timedelta(minutes=1)
    db.commit()
    assert _get(client, PROJECTS, new_raw)["code"] == R.API_KEY_INVALID


def test_rate_limit_and_call_history(client, admin_headers):
    data = _create(
        client, admin_headers, name=f"限流Key_{SUF}", permissions=["project:list"], rateLimitPerMinute=2
    )
    kid, raw = data["item"]["id"], data["key"]

    assert _get(client, PROJECTS, raw)["code"] == 0
    assert _get(client, PROJECTS, raw)["code"] == 0
    over = _get(client, PROJECTS, raw)
    assert over["code"] == R.API_KEY_RATE_LIMITED, over

    logs = client.get(f"{BASE}/{kid}/logs", headers=admin_headers).json()
    assert logs["code"] == 0, logs
    items = logs["data"]["items"]
    # 至少记录 3 次调用（含被限流的 429）
    assert len(items) >= 3, items
    assert items[0]["path"] == PROJECTS
    assert any(i["statusCode"] == 429 for i in items)
    assert all(i["method"] == "GET" for i in items)

    row = SessionLocal()
    try:
        key_row = row.get(ApiKey, kid)
        assert key_row.last_used_at is not None
        assert key_row.last_used_ip
    finally:
        row.close()


def test_delete_key_blocks_access_and_recycles(client, admin_headers):
    data = _create(client, admin_headers, name=f"删除Key_{SUF}", permissions=["project:list"])
    kid, raw = data["item"]["id"], data["key"]
    r = client.delete(f"{BASE}/{kid}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert _get(client, PROJECTS, raw)["code"] == R.API_KEY_INVALID
    detail = client.get(f"{BASE}/{kid}", headers=admin_headers).json()
    assert detail["code"] == R.ADMIN_API_KEY_NOT_FOUND, detail
    rec = client.get(
        "/api/v1/admin/recycle", headers=admin_headers, params={"module": "admin", "size": 200}
    ).json()
    assert rec["code"] == 0
    assert any(i["resourceId"] == kid for i in rec["data"]["items"])
