"""全面审查整改第三批回归：生产初始密码、会话时区一致、ORM 乐观锁。"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import func, select


def test_prod_initial_admin_password_never_default(monkeypatch):
    from app.core.config import settings
    from app.seeds.init_data import _admin_initial_password

    monkeypatch.setattr(settings, "env", "prod")
    monkeypatch.setattr(settings, "admin_initial_password", "")
    p1 = _admin_initial_password()
    p2 = _admin_initial_password()
    assert p1 != "Admin@123456" and len(p1) >= 20 and p1 != p2

    monkeypatch.setattr(settings, "admin_initial_password", "Admin@123456")
    assert _admin_initial_password() != "Admin@123456"

    monkeypatch.setattr(settings, "admin_initial_password", "StrongProdAdmin#2026")
    assert _admin_initial_password() == "StrongProdAdmin#2026"

    monkeypatch.setattr(settings, "env", "dev")
    monkeypatch.setattr(settings, "admin_initial_password", "")
    assert _admin_initial_password() == "Admin@123456"


def test_mysql_session_timezone_matches_python_clock(db):
    db_now = db.scalar(select(func.now()))
    py_now = datetime.now()
    diff = abs((db_now - py_now).total_seconds())
    assert diff < 5, f"MySQL 会话时钟与 Python 时钟相差 {diff:.1f}s"


def test_customer_stale_version_update_rejected(client, admin_headers):
    """编辑携带 version 时，陈旧表单第二次提交必须报 10003 乐观锁冲突且保留新值。"""
    sfx = uuid4().hex[:6]
    r0 = client.post("/api/v1/crm/customers", json={"name": f"乐观锁客户_{sfx}"}, headers=admin_headers).json()
    assert r0["code"] == 0, r0
    cid = r0["data"]["id"]
    detail = client.get(f"/api/v1/crm/customers/{cid}", headers=admin_headers).json()["data"]
    v0 = detail["version"]

    r1 = client.put(
        f"/api/v1/crm/customers/{cid}",
        json={
            **{k: detail.get(k) for k in ("name", "status", "partnerType") if k in detail},
            "name": f"新客户名_{sfx}",
            "version": v0,
        },
        headers=admin_headers,
    ).json()
    assert r1["code"] == 0, r1

    stale = client.put(
        f"/api/v1/crm/customers/{cid}",
        json={"name": "并发覆盖名_不应生效", "version": v0},
        headers=admin_headers,
    ).json()
    assert stale["code"] == 10003, stale
    after = client.get(f"/api/v1/crm/customers/{cid}", headers=admin_headers).json()["data"]
    assert after["name"] == f"新客户名_{sfx}"
