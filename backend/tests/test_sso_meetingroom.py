"""SSO 联合认证（bizSys → MeetingRoom，单向票据 SSO）。

覆盖：功能开关 / 票据签发与服务间验签 / 一次性消费 / 权限点隔离 / 撤销联动 /
配置读写校验。设计见 docs/sso-meetingroom-design.md。
"""

from __future__ import annotations

import json
import uuid

from app.core import response as R
from app.core.redis import get_redis
from app.modules.auth.models import User

SUF = uuid.uuid4().hex[:8]
AUTH = "/api/v1/auth"
SSO_ADMIN = "/api/v1/admin/sso"
KEY_BASE = "/api/v1/admin/api-keys"


def _set_sso(client, headers, enabled: bool = True, base_url: str = "https://vc.example.com", ttl: int = 60) -> dict:
    r = client.put(
        SSO_ADMIN,
        headers=headers,
        json={"enabled": enabled, "baseUrl": base_url, "ticketTtl": ttl},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _sso_key(client, admin_headers, permissions: list[str]) -> str:
    r = client.post(
        KEY_BASE,
        headers=admin_headers,
        json={
            "name": f"sso_{SUF}_{uuid.uuid4().hex[:4]}",
            "permissions": permissions,
            "rateLimitPerMinute": 0,
            "rateLimitPerDay": 0,
        },
    ).json()
    assert r["code"] == 0, r
    return r["data"]["key"]


def _issue(client, headers) -> dict:
    r = client.post(f"{AUTH}/sso/ticket", headers=headers).json()
    assert r["code"] == 0, r
    return r["data"]


def _verify(client, key: str | None, ticket: str) -> dict:
    headers = {"X-API-Key": key} if key else {}
    return client.post(f"{AUTH}/sso/verify", headers=headers, json={"ticket": ticket}).json()


def test_sso_disabled_by_default(client, admin_headers):
    _set_sso(client, admin_headers, enabled=False, base_url="")
    r = client.post(f"{AUTH}/sso/ticket", headers=admin_headers).json()
    assert r["code"] == R.SSO_MEETINGROOM_DISABLED


def test_ticket_and_verify_roundtrip(client, admin_headers):
    _set_sso(client, admin_headers)
    key = _sso_key(client, admin_headers, ["auth:sso:verify"])
    data = _issue(client, admin_headers)
    assert data["ssoUrl"].startswith("https://vc.example.com/sso/enter?ticket=")
    assert data["ssoUrl"].endswith(data["ticket"])

    ok = _verify(client, key, data["ticket"])
    assert ok["code"] == 0, ok
    assert ok["data"]["username"]
    # 白名单出参：不外泄内部字段
    assert set(ok["data"]) == {"userId", "username", "name", "email", "deptName"}

    # 一次性消费：第二次验签统一 20024（不拆分「已用 / 过期」枚举）
    again = _verify(client, key, data["ticket"])
    assert again["code"] == R.SSO_TICKET_INVALID


def test_verify_requires_sso_permission(client, admin_headers):
    _set_sso(client, admin_headers)
    key = _sso_key(client, admin_headers, ["project:list"])
    data = _issue(client, admin_headers)
    denied = _verify(client, key, data["ticket"])
    assert denied["code"] == R.SSO_VERIFY_UNAUTHORIZED


def test_verify_requires_api_key(client, admin_headers):
    _set_sso(client, admin_headers)
    data = _issue(client, admin_headers)
    denied = _verify(client, None, data["ticket"])
    # 本端点上 Key 类失败（缺失/无效/停用/过期/归属账号不可用）统一 20025，
    # 不与 API Key 管理自身的 20021 混用（relying party 据此提示检查 SSO 配置）
    assert denied["code"] == R.SSO_VERIFY_UNAUTHORIZED


def test_verify_rejects_disabled_user(client, admin_headers, manager_headers, db):
    _set_sso(client, admin_headers)
    key = _sso_key(client, admin_headers, ["auth:sso:verify"])
    # 票据用 manager 签发：Key 归属账号（admin）保持启用，才能隔离出「身份源侧停用」这一路径
    data = _issue(client, manager_headers)
    # 从 Redis 取票据 uid（验签会消费票据，故先读）
    payload = json.loads(get_redis().get(f"sso:mr:{data['ticket']}"))
    user = db.get(User, int(payload["uid"]))
    user.status = "disabled"
    db.commit()
    try:
        denied = _verify(client, key, data["ticket"])
        assert denied["code"] == R.SSO_ACCOUNT_DISABLED
    finally:
        user.status = "enabled"
        db.commit()


def test_admin_sso_settings_validation(client, admin_headers):
    # 共享测试库可能被前序用例改过状态：先复位再断言缺省语义
    _set_sso(client, admin_headers, enabled=False, base_url="")
    got = client.get(SSO_ADMIN, headers=admin_headers).json()
    assert got["code"] == 0 and got["data"]["enabled"] is False

    bad = client.put(
        SSO_ADMIN,
        headers=admin_headers,
        json={"enabled": True, "baseUrl": "vc.example.com", "ticketTtl": 60},
    ).json()
    assert bad["code"] == R.GENERIC_PARAM

    ok = _set_sso(client, admin_headers, enabled=True, base_url="https://vc.example.com/", ttl=30)
    assert ok["baseUrl"] == "https://vc.example.com" and ok["ticketTtl"] == 30

    # 复位，避免污染共享测试库的其他用例
    _set_sso(client, admin_headers, enabled=False, base_url="")