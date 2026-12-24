"""公开品牌接口返回桌面客户端下载地址（默认线上 GitHub Release，可用 sys_config 覆盖）。"""

from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.modules.settings.models import SysConfig
from app.modules.settings.service import KEY_CLIENT_DOWNLOAD_URL, set_value

DEFAULT_URL = "https://github.com/dqf514/bizSys/releases/download/desktop-latest/bizSys-Client-Setup.exe"


def test_branding_exposes_default_client_download_url(client):
    r = client.get("/api/v1/public/branding").json()
    assert r["code"] == 0
    assert r["data"]["clientDownloadUrl"] == DEFAULT_URL


def test_branding_client_download_url_overridable_and_restorable(client, admin_headers, db):
    db.commit()
    s = SessionLocal()
    try:
        set_value(s, KEY_CLIENT_DOWNLOAD_URL, "http://intranet.local/pkg/bizSys-Client-Setup.exe", 1, "客户端下载地址")
        s.commit()
        r = client.get("/api/v1/public/branding").json()
        assert r["data"]["clientDownloadUrl"] == "http://intranet.local/pkg/bizSys-Client-Setup.exe"
    finally:
        s.rollback()
        s.execute(delete(SysConfig).where(SysConfig.key == KEY_CLIENT_DOWNLOAD_URL))
        s.commit()
        s.close()
    r2 = client.get("/api/v1/public/branding").json()
    assert r2["data"]["clientDownloadUrl"] == DEFAULT_URL



def test_branding_email_domains_follow_allowed_config(client):
    from app.modules.settings.email_login import KEY_DOMAINS, KEY_ENABLED

    keys = [KEY_ENABLED, KEY_DOMAINS]
    s = SessionLocal()
    try:
        rows = s.scalars(select(SysConfig).where(SysConfig.key.in_(keys))).all()
        old_rows = {r.key: (r.value, r.remark) for r in rows}
        set_value(s, KEY_ENABLED, "1", None, "邮箱登录开关")
        set_value(s, KEY_DOMAINS, "hmvic.cn, sub.hmvic.com", None, "邮箱白名单")
        s.commit()

        r = client.get("/api/v1/public/branding").json()["data"]
        assert r["emailLoginEnabled"] is True
        assert r["emailDomains"] == ["hmvic.cn", "sub.hmvic.com"]

        s.rollback()
        s.execute(delete(SysConfig).where(SysConfig.key.in_(keys)))
        s.commit()
        for k, (val, remark) in old_rows.items():
            s.add(SysConfig(key=k, value=val, remark=remark))
        s.commit()
    finally:
        s.close()

    r2 = client.get("/api/v1/public/branding").json()["data"]
    assert isinstance(r2["emailDomains"], list)
