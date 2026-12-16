"""全站上传设置中心（0.58.0）回归测试。

覆盖：注册表天花板与各模块常量同步、解析回落链（分项 → 总设置 → 域内默认 → 环境变量）、
天花板交集、分项覆盖与清除、大小硬上限、权限、policy 端点、反馈 html 上传端到端、
知识中心旧键兼容。
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.common import upload_policy as up
from app.core import response as R
from app.core.config import settings
from app.core.db import SessionLocal
from app.modules.settings.models import SysConfig

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1"


@pytest.fixture
def clean_config():
    """用例结束后清掉写过的 upload.* / knowledge.upload.* 配置，避免污染后续用例。"""
    yield
    db = SessionLocal()
    try:
        rows = db.scalars(
            select(SysConfig).where(
                (SysConfig.key.like("upload.%")) | (SysConfig.key.like("knowledge.upload.%")),
                SysConfig.deleted == 0,
            )
        ).all()
        for r in rows:
            db.delete(r)
        db.commit()
    finally:
        db.close()


# ---------------- 注册表与模块常量同步（改一边必须改另一边） ----------------


def test_registry_ceilings_match_module_constants():
    from app.modules.asset import metrology_service
    from app.modules.auth import service as auth_service
    from app.modules.feedback import attachments as fb_att
    from app.modules.knowledge.service import DEFAULT_ALLOWED_EXT
    from app.modules.report.router import ALLOWED_EXT as REPORT_EXT

    assert up.MODULES["feedback"].ceiling == fb_att.ATTACHMENT_EXTS
    assert up.MODULES["report"].ceiling == frozenset(REPORT_EXT)
    assert up.MODULES["knowledge"].ceiling == frozenset(DEFAULT_ALLOWED_EXT)
    assert up.MODULES["metrology_cert"].ceiling == frozenset(metrology_service.CERT_ALLOWED_EXT)
    assert up.MODULES["avatar"].ceiling == frozenset(auth_service.AVATAR_ALLOWED_EXT)
    # 每个注册项的 label_key 指向 admin.uploadSettings.modules.<key>
    for key, spec in up.MODULES.items():
        assert spec.label_key == f"admin.uploadSettings.modules.{key}", key


# ---------------- 默认解析（零配置 = 与改造前行为一致） ----------------


def test_default_resolution_matches_legacy_behavior(clean_config):
    db = SessionLocal()
    try:
        env = settings.upload_ext_set
        # report：天花板 pdf/doc/docx ∩ env
        p = up.resolve(db, "report")
        assert p.allowed_ext == frozenset({"pdf", "doc", "docx"}) & env
        assert p.source == "env"
        # feedback：域内集合 ∩ env（env 默认无 html → 默认仍收不到 html）
        p = up.resolve(db, "feedback")
        assert p.allowed_ext == up.MODULES["feedback"].ceiling & env
        assert p.max_mb == min(settings.upload_max_mb, 20)  # 产品硬上限
        # knowledge：零配置 → 域内默认（不吃 env）
        p = up.resolve(db, "knowledge")
        assert p.allowed_ext == frozenset(up.MODULES["knowledge"].default_ext or ())
        assert p.source == "default"
        # digital_asset：回落数模专用环境变量
        p = up.resolve(db, "digital_asset")
        assert p.max_mb == settings.digital_asset_max_mb
        assert p.allowed_ext == frozenset(settings.digital_asset_ext_set)
    finally:
        db.close()


# ---------------- 总设置 + 天花板交集 ----------------


def test_global_config_applies_and_ceiling_intersects(client, admin_headers, clean_config):
    r = client.put(
        f"{BASE}/admin/upload-settings",
        headers=admin_headers,
        json={"allowedExt": ["pdf", "docx", "html", "xlsx", "exe"]},
    ).json()
    assert r["code"] == 0, r
    assert sorted(r["data"]["global"]["configuredExt"]) == ["docx", "exe", "html", "pdf", "xlsx"]

    db = SessionLocal()
    try:
        # feedback：总设置里的 html 生效（天花板含 html）；exe 被天花板滤掉
        p = up.resolve(db, "feedback")
        assert "html" in p.allowed_ext and "exe" not in p.allowed_ext
        assert p.source == "global"
        # report：天花板只有 pdf/doc/docx → 交集只剩 pdf/docx
        p = up.resolve(db, "report")
        assert p.allowed_ext == frozenset({"pdf", "docx"})
        # contract：无天花板 → 总设置全量生效（含 exe —— 下载制，安全边界由域各自把守）
        p = up.resolve(db, "contract")
        assert p.allowed_ext == frozenset({"pdf", "docx", "html", "xlsx", "exe"})
    finally:
        db.close()

    # 清除总设置 → 回落环境变量
    r = client.put(f"{BASE}/admin/upload-settings", headers=admin_headers, json={"allowedExt": []}).json()
    assert r["code"] == 0 and r["data"]["global"]["configuredExt"] is None


# ---------------- 分项覆盖 / 清除 / 校验 ----------------


def test_module_override_precedence_and_clear(client, admin_headers, clean_config):
    # 总设置 [pdf, docx, html]
    client.put(f"{BASE}/admin/upload-settings", headers=admin_headers,
               json={"allowedExt": ["pdf", "docx", "html"]})
    # feedback 分项覆盖 [pdf, txt]
    r = client.put(f"{BASE}/admin/upload-settings/modules/feedback", headers=admin_headers,
                   json={"allowedExt": ["pdf", "txt"]}).json()
    assert r["code"] == 0, r
    assert sorted(r["data"]["allowedExt"]) == ["pdf", "txt"]
    assert r["data"]["source"] == "module"

    db = SessionLocal()
    try:
        p = up.resolve(db, "feedback")
        assert p.allowed_ext == frozenset({"pdf", "txt"})
        # 其他模块不受 feedback 覆盖影响 → 仍走总设置
        p2 = up.resolve(db, "contract")
        assert p2.allowed_ext == frozenset({"pdf", "docx", "html"})
    finally:
        db.close()

    # 清除覆盖 → 继承总设置
    r = client.delete(f"{BASE}/admin/upload-settings/modules/feedback", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["cleared"] is True
    db = SessionLocal()
    try:
        p = up.resolve(db, "feedback")
        assert p.allowed_ext == frozenset({"pdf", "docx", "html"})
        assert p.source == "global"
    finally:
        db.close()


def test_override_outside_ceiling_and_size_cap_rejected(client, admin_headers, clean_config):
    # 超出 feedback 天花板 → 拒绝
    r = client.put(f"{BASE}/admin/upload-settings/modules/feedback", headers=admin_headers,
                   json={"allowedExt": ["exe"]}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    # 超出域内硬上限（feedback 20MB）→ 拒绝
    r = client.put(f"{BASE}/admin/upload-settings/modules/feedback", headers=admin_headers,
                   json={"maxMb": 100}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    # 未知模块 → 拒绝
    r = client.put(f"{BASE}/admin/upload-settings/modules/no_such_module", headers=admin_headers,
                   json={"allowedExt": ["pdf"]}).json()
    assert r["code"] == R.GENERIC_PARAM, r


def test_size_global_and_domain_caps(client, admin_headers, clean_config):
    client.put(f"{BASE}/admin/upload-settings", headers=admin_headers, json={"maxMb": 100})
    db = SessionLocal()
    try:
        # 无硬上限的模块 → 100；feedback（硬上限 20）→ 20；avatar（5）→ 5
        assert up.resolve(db, "contract").max_mb == 100
        assert up.resolve(db, "feedback").max_mb == 20
        assert up.resolve(db, "avatar").max_mb == 5
        assert up.resolve(db, "logo").max_mb == 2
    finally:
        db.close()
    # 0 = 清除 → 回落环境变量
    client.put(f"{BASE}/admin/upload-settings", headers=admin_headers, json={"maxMb": 0})
    db = SessionLocal()
    try:
        assert up.resolve(db, "contract").max_mb == settings.upload_max_mb
    finally:
        db.close()


# ---------------- 权限 ----------------


def test_upload_settings_permissions(client, admin_headers, manager_headers, clean_config):
    # manager1 无 admin:upload:* → 拒绝
    r = client.get(f"{BASE}/admin/upload-settings", headers=manager_headers)
    assert r.json()["code"] == R.AUTH_FORBIDDEN, r.text
    r = client.put(f"{BASE}/admin/upload-settings", headers=manager_headers, json={"maxMb": 60})
    assert r.json()["code"] == R.AUTH_FORBIDDEN, r.text
    # policy 端点仅登录 → manager1 可读（上传组件要用）
    r = client.get(f"{BASE}/admin/upload-settings/policy?module=feedback", headers=manager_headers)
    assert r.json()["code"] == 0, r.text
    assert "allowedExt" in r.json()["data"]
    # 未登录 → 401
    r = client.get(f"{BASE}/admin/upload-settings/policy?module=feedback")
    assert r.status_code == 401, r.text


# ---------------- 反馈 html 上传端到端（原始诉求） ----------------


def test_feedback_html_upload_e2e(client, admin_headers, clean_config):
    # 默认（零配置）：html 不在 env 白名单 → 拒收
    r = client.post(
        f"{BASE}/feedback/attachments",
        headers=admin_headers,
        files={"file": (f"probe_{SUF}.html", b"<html><body>hi</body></html>", "text/html")},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 总设置加入 html → 放行（feedback 天花板 0.58.0 起含 html/htm）
    client.put(f"{BASE}/admin/upload-settings", headers=admin_headers,
               json={"allowedExt": ["pdf", "html", "jpg", "png"]})
    r = client.post(
        f"{BASE}/feedback/attachments",
        headers=admin_headers,
        files={"file": (f"shot_{SUF}.html", b"<html><body>hi</body></html>", "text/html")},
    ).json()
    assert r["code"] == 0, r
    aid = r["data"]["id"]
    # 下载：html 不在 INLINE_TYPES → 强制 attachment（防内联 XSS）
    resp = client.get(f"{BASE}/feedback/attachments/{aid}", headers=admin_headers)
    assert resp.status_code == 200
    assert "attachment" in resp.headers.get("content-disposition", ""), resp.headers
    assert "nosniff" in resp.headers.get("x-content-type-options", "").lower()

    # 可执行文件即使进了总设置也进不了反馈（天花板拦截）
    r = client.post(
        f"{BASE}/feedback/attachments",
        headers=admin_headers,
        files={"file": (f"evil_{SUF}.exe", b"MZ\x00\x00", "application/octet-stream")},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # policy 端点与前端提示一致
    r = client.get(f"{BASE}/feedback/attachment-policy", headers=admin_headers).json()
    assert "html" in r["data"]["extensions"], r


# ---------------- 知识中心旧键兼容 ----------------


def test_knowledge_legacy_key_respected(client, admin_headers, clean_config):
    r = client.put(f"{BASE}/knowledge/settings", headers=admin_headers,
                   json={"allowedExt": ["pdf", "docx"], "maxMb": 50}).json()
    assert r["code"] == 0, r
    db = SessionLocal()
    try:
        p = up.resolve(db, "knowledge")
        assert p.allowed_ext == frozenset({"pdf", "docx"})  # 旧键生效
        assert p.max_mb == 50
        p2 = up.resolve(db, "contract")
        assert p2.max_mb == settings.upload_max_mb  # 其他模块不受知识中心设置影响
    finally:
        db.close()