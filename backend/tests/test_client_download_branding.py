"""公开品牌接口返回桌面客户端下载地址（默认线上 GitHub Release，可用 sys_config 覆盖）。"""

from sqlalchemy import delete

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
