"""B14：邮箱验证码登录 + 域名白名单自动注册 + 清空测试数据的邮箱确认码。

覆盖点：
- 未启用总开关 → 20016；非白名单域名 → 20017；60 秒冷却 → 20013；
- 未登记邮箱 + 自动注册 → 建「待开通」账号（无部门 / 无权限 / 只挂 `pending` 角色）+ 通知超管；
- 自动注册关闭时未登记邮箱 → 20020（**不建号**）；
- 一个邮箱关联多个账号 → 20019；验证码一次性 + 错 5 次作废；
- 清空测试数据：未登记邮箱 → 30012；确认码错误 → 30011 且**数据一行不删**；密码错不烧确认码。

**本文件不做真实清空** —— 破坏性清空只在 `tests/test_zz_purge.py`（字母序最后）里跑。
"""

import uuid

import pytest
from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.core.redis import get_redis
from app.modules.admin.models import Notify
from app.modules.auth import email_login as el
from app.modules.auth.models import User
from app.modules.crm.models import Customer

UUID = uuid.uuid4().hex[:8]
DOMAIN = "hmvic.cn"
API = "/api/v1"


def _clear_redis() -> None:
    """清掉限流 / 冷却 / 验证码键 —— 用例之间互不干扰（共用同一个 Redis 实例）。"""
    r = get_redis()
    for pattern in ("rl:auth_email*", "email_login_*", "purge_code*", "rl:maintenance_purge_code*"):
        keys = list(r.scan_iter(pattern))
        if keys:
            r.delete(*keys)


def _configure(client, admin_headers, **body):
    return client.put(f"{API}/admin/email-login", headers=admin_headers, json=body).json()


def _send(client, email: str) -> dict:
    return client.post(f"{API}/auth/email-code", json={"email": email}).json()


def _code_of(email: str) -> str:
    """直接从 Redis 读验证码（与 `captcha_fields` 同一手法，不依赖 dev 回显）。"""
    return get_redis().get(el._key(el._KEY_CODE, email.lower()))


@pytest.fixture(autouse=True)
def _isolated_state(client, admin_headers):
    _clear_redis()
    # 每个用例从「关闭」起步，结束后恢复关闭 —— 登录页默认不显示邮箱页签
    _configure(client, admin_headers, enabled=False, autoRegister=False, domains=[])
    yield
    _clear_redis()
    _configure(client, admin_headers, enabled=False, autoRegister=False, domains=[])


# ---------------- 配置面 ----------------


def test_disabled_by_default_and_branding_hides_tab(client):
    r = client.get(f"{API}/public/branding").json()
    assert r["code"] == 0
    assert r["data"]["emailLoginEnabled"] is False

    r = _send(client, f"someone@{DOMAIN}")
    assert r["code"] == 20016


def test_enable_requires_domain(client, admin_headers):
    """启用但没有任何域名后缀 → 拒绝（否则白名单形同虚设）。"""
    r = _configure(client, admin_headers, enabled=True, domains=[])
    assert r["code"] == 10001

    r = _configure(client, admin_headers, enabled=True, domains=[f"  @{DOMAIN.upper()}.  ", "other.cn"])
    assert r["code"] == 0, r
    data = r["data"]
    assert data["enabled"] is True
    assert data["domains"] == [DOMAIN, "other.cn"]  # 归一化：去 @ / 去空白 / 小写

    r = client.get(f"{API}/admin/email-login", headers=admin_headers).json()
    assert r["code"] == 0
    assert r["data"]["domains"] == [DOMAIN, "other.cn"]

    r = client.get(f"{API}/public/branding").json()
    assert r["data"]["emailLoginEnabled"] is True


def test_invalid_domain_rejected(client, admin_headers):
    r = _configure(client, admin_headers, domains=["not a domain", "ok.cn"])
    assert r["code"] == 10001


def test_config_requires_permission(client, manager_headers):
    """业务角色不能改登录策略。"""
    r = client.put(f"{API}/admin/email-login", headers=manager_headers, json={"enabled": True}).json()
    assert r["code"] == 20002


# ---------------- 发送验证码 ----------------


def test_send_code_rejects_foreign_domain(client, admin_headers):
    _configure(client, admin_headers, enabled=True, domains=[DOMAIN])
    r = _send(client, "outsider@gmail.com")
    assert r["code"] == 20017


def test_send_code_cooldown(client, admin_headers):
    _configure(client, admin_headers, enabled=True, domains=[DOMAIN])
    email = f"cooldown-{UUID}@{DOMAIN}"
    r = _send(client, email)
    assert r["code"] == 0, r
    assert r["data"]["sent"] is True
    assert r["data"]["target"].endswith(f"@{DOMAIN}") and "***" in r["data"]["target"]
    assert r["data"]["debugCode"]  # 非生产环境回显
    assert _code_of(email) == r["data"]["debugCode"]

    r = _send(client, email)
    assert r["code"] == 20013  # 60 秒冷却


def test_subdomain_matches_whitelist(client, admin_headers):
    """`a.hmvic.cn` 也算 `hmvic.cn`（按完整后缀匹配）。"""
    _configure(client, admin_headers, enabled=True, domains=[DOMAIN])
    email = f"sub-{UUID}@mail.{DOMAIN}"
    assert _send(client, email)["code"] == 0


# ---------------- 登录 / 自动注册 ----------------


def test_auto_register_creates_pending_account(client, admin_headers):
    _configure(client, admin_headers, enabled=True, autoRegister=True, domains=[DOMAIN])
    email = f"new-{UUID}@{DOMAIN}"
    assert _send(client, email)["code"] == 0

    r = client.post(f"{API}/auth/email-login", json={"email": email, "code": _code_of(email)}).json()
    assert r["code"] == 0, r
    user = r["data"]["user"]
    assert user["email"] == email
    assert user["pendingActivation"] is True
    assert user["perms"] == []
    assert user["roles"] == ["pending"]
    assert user["dept_id"] is None

    token = r["data"]["access_token"]
    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["code"] == 0
    assert me["data"]["pendingActivation"] is True
    assert me["data"]["menus"] == []  # 待开通账号看不到任何菜单

    db = SessionLocal()
    try:
        row = db.scalar(select(User).where(User.email == email, User.deleted == 0))
        assert row is not None
        assert row.dept_id is None
        assert row.status == "enabled"
        admin = db.scalar(select(User).where(User.username == "admin", User.deleted == 0))
        notify = db.scalar(select(Notify).where(Notify.biz_type == "sys_user", Notify.biz_id == row.id))
        assert notify is not None and notify.user_id == admin.id  # 超管收到待开通通知
    finally:
        db.close()

    # 验证码一次性：同一个码不能再用
    r = client.post(f"{API}/auth/email-login", json={"email": email, "code": _code_of(email) or "000000"}).json()
    assert r["code"] == 20018


def test_no_auto_register_when_switch_off(client, admin_headers):
    _configure(client, admin_headers, enabled=True, autoRegister=False, domains=[DOMAIN])
    email = f"nobody-{UUID}@{DOMAIN}"
    assert _send(client, email)["code"] == 0  # 发送不区分是否已登记（防枚举）

    r = client.post(f"{API}/auth/email-login", json={"email": email, "code": _code_of(email)}).json()
    assert r["code"] == 20020

    db = SessionLocal()
    try:
        assert db.scalar(select(User).where(User.email == email)) is None  # 没建号
    finally:
        db.close()


def test_registered_user_logs_in_by_code(client, admin_headers):
    _configure(client, admin_headers, enabled=True, domains=[DOMAIN])
    email = f"manager1-{UUID}@{DOMAIN}"
    db = SessionLocal()
    try:
        u = db.scalar(select(User).where(User.username == "manager1", User.deleted == 0))
        u.email = email
        db.commit()
    finally:
        db.close()

    assert _send(client, email)["code"] == 0
    r = client.post(f"{API}/auth/email-login", json={"email": email, "code": _code_of(email)}).json()
    assert r["code"] == 0, r
    assert r["data"]["user"]["username"] == "manager1"
    assert r["data"]["user"]["pendingActivation"] is False
    assert r["data"]["user"]["perms"]  # 已有角色 → 有权限点


def test_ambiguous_email_blocked(client, admin_headers):
    """`sys_user.email` 无唯一约束 —— 一个邮箱关联多个账号时拒绝自动挑选。"""
    _configure(client, admin_headers, enabled=True, autoRegister=True, domains=[DOMAIN])
    email = f"dup-{UUID}@{DOMAIN}"
    db = SessionLocal()
    try:
        for i in range(2):
            db.add(
                User(
                    username=f"dup-{UUID}-{i}",
                    password_hash="x",
                    name=f"重复邮箱{i}",
                    email=email,
                    status="enabled",
                )
            )
        db.commit()
    finally:
        db.close()

    assert _send(client, email)["code"] == 0
    r = client.post(f"{API}/auth/email-login", json={"email": email, "code": _code_of(email)}).json()
    assert r["code"] == 20019


def test_wrong_code_five_times_invalidates(client, admin_headers):
    _configure(client, admin_headers, enabled=True, autoRegister=True, domains=[DOMAIN])
    email = f"brute-{UUID}@{DOMAIN}"
    assert _send(client, email)["code"] == 0
    real = _code_of(email)

    for _ in range(4):
        r = client.post(f"{API}/auth/email-login", json={"email": email, "code": "000000"}).json()
        assert r["code"] == 20018
    r = client.post(f"{API}/auth/email-login", json={"email": email, "code": "000000"}).json()
    assert r["code"] == 20018
    assert "重新获取" in r["message"]

    # 验证码已作废：即使拿对码也不放行
    r = client.post(f"{API}/auth/email-login", json={"email": email, "code": real}).json()
    assert r["code"] == 20018


def test_disabled_account_cannot_login_by_code(client, admin_headers):
    _configure(client, admin_headers, enabled=True, domains=[DOMAIN])
    email = f"disabled-{UUID}@{DOMAIN}"
    db = SessionLocal()
    try:
        db.add(User(username=f"dis-{UUID}", password_hash="x", name="停用账号", email=email, status="disabled"))
        db.commit()
    finally:
        db.close()

    assert _send(client, email)["code"] == 0
    r = client.post(f"{API}/auth/email-login", json={"email": email, "code": _code_of(email)}).json()
    assert r["code"] == 20002  # AUTH_FORBIDDEN（与密码登录口径一致）


# ---------------- 清空测试数据：邮箱确认码 ----------------


def _set_admin_email(email: str) -> None:
    db = SessionLocal()
    try:
        admin = db.scalar(select(User).where(User.username == "admin", User.deleted == 0))
        admin.email = email
        db.commit()
    finally:
        db.close()


def test_purge_send_code_requires_admin_email(client, admin_headers):
    _set_admin_email("")
    r = client.post(f"{API}/admin/maintenance/purge/send-code", headers=admin_headers).json()
    assert r["code"] == 30012


def test_purge_code_required_and_wrong_code_deletes_nothing(client, admin_headers, tmp_path):
    _set_admin_email(f"admin-{UUID}@{DOMAIN}")
    # 备份产物落临时目录，不污染开发库的 backups
    client.put(
        f"{API}/admin/maintenance/settings",
        headers=admin_headers,
        json={"backup": {"dir": str(tmp_path)}},
    )
    try:
        r = client.post(f"{API}/admin/maintenance/purge/send-code", headers=admin_headers).json()
        assert r["code"] == 0, r
        code = r["data"]["debugCode"]
        assert get_redis().get(f"purge_code:{_admin_id()}") == code

        r = client.post(f"{API}/admin/maintenance/purge/send-code", headers=admin_headers).json()
        assert r["code"] == 20013  # 60 秒冷却

        before = _count(Customer)
        r = client.post(
            f"{API}/admin/maintenance/purge",
            headers=admin_headers,
            json={
                "password": "Admin@123456",
                "confirm": "CLEAR",
                "emailCode": "000000",
                "forceBackupSkip": True,  # 不依赖本机 mysqldump
            },
        ).json()
        assert r["code"] == 30011
        assert _count(Customer) == before  # 确认码不对 → 一行都不删

        # 密码错在前：确认码**不被消费**（管理员改对密码后还能用同一个码）
        r = client.post(
            f"{API}/admin/maintenance/purge",
            headers=admin_headers,
            json={
                "password": "wrong-password",
                "confirm": "CLEAR",
                "emailCode": code,
                "forceBackupSkip": True,
            },
        ).json()
        assert r["code"] == 20004
        assert get_redis().get(f"purge_code:{_admin_id()}") == code
    finally:
        client.put(f"{API}/admin/maintenance/settings", headers=admin_headers, json={"backup": {"dir": ""}})


def _admin_id() -> int:
    db = SessionLocal()
    try:
        return db.scalar(select(User.id).where(User.username == "admin", User.deleted == 0))
    finally:
        db.close()


def _count(model) -> int:
    db = SessionLocal()
    try:
        return db.scalar(select(func.count()).select_from(model)) or 0
    finally:
        db.close()
