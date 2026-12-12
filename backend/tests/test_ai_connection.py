"""AI 模型连接并入 AI 中心（0.22.0）：`GET/PUT /admin/ai/connection` 读写、权限与审计。

要点：
- 与 `GET/PUT /admin/settings` 的 `ai` 块**同一份数据**（`sys_config`），只是权限口径不同；
- 出参**永不回 API Key 明文**（只回 `apiKeySet`）；
- 审计 `ai_connection_update` **不落明文 Key**；
- 留空 `apiKey` = 不修改；`baseUrlAllowlist` 传 `[]` = 清空。
"""

import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.admin.models import AuditLog

CONNECTION = "/api/v1/admin/ai/connection"


def _payload(base: str, **over) -> dict:
    body = {
        "enabled": True,
        "baseUrl": base,
        "model": "m-conn",
        "visionModel": "v-conn",
        "timeout": 45,
        "baseUrlAllowlist": ["ai.example.com"],
    }
    body.update(over)
    return body


def test_ai_connection_read_write(client, admin_headers):
    base = f"https://ai-{uuid.uuid4().hex[:8]}.example.com/v1"
    secret = f"sk-secret-{uuid.uuid4().hex[:8]}"

    r = client.put(CONNECTION, headers=admin_headers, json=_payload(base, apiKey=secret)).json()
    assert r["code"] == 0, r
    data = r["data"]
    assert data["enabled"] is True
    assert data["baseUrl"] == base
    assert data["apiKeySet"] is True
    assert "apiKey" not in data, "出参不得回 API Key 明文"
    assert data["model"] == "m-conn"
    assert data["visionModel"] == "v-conn"
    assert data["timeout"] == 45
    assert data["baseUrlAllowlist"] == ["ai.example.com"]

    # 读回一致
    got = client.get(CONNECTION, headers=admin_headers).json()["data"]
    assert got == data

    # 与「系统设置」的 ai 块是同一份数据（只是入口与权限口径不同）
    sys_ai = client.get("/api/v1/admin/settings", headers=admin_headers).json()["data"]["ai"]
    assert sys_ai["baseUrl"] == base
    assert sys_ai["apiKeySet"] is True

    # 审计留痕，且**不落明文 Key**
    db = SessionLocal()
    try:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "ai_connection_update")).all()
        assert rows, "更新模型连接未写审计"
        assert all(secret not in (row.detail or "") for row in rows), "审计不得落 API Key 明文"
    finally:
        db.close()

    # 留空 apiKey = 不修改（仍为已配置）
    r2 = client.put(CONNECTION, headers=admin_headers, json=_payload(base, model="m-conn2")).json()
    assert r2["code"] == 0, r2
    assert r2["data"]["apiKeySet"] is True
    assert r2["data"]["model"] == "m-conn2"

    # [] = 清空白名单（回落「只允许公网地址」）
    r3 = client.put(CONNECTION, headers=admin_headers, json=_payload(base, baseUrlAllowlist=[])).json()
    assert r3["code"] == 0, r3
    assert r3["data"]["baseUrlAllowlist"] == []

    # 收尾：关掉总开关，避免影响同库其它用例
    off = client.put(CONNECTION, headers=admin_headers, json=_payload(base, enabled=False)).json()
    assert off["code"] == 0 and off["data"]["enabled"] is False


def test_ai_connection_perm_guard(client, manager_headers):
    """模型连接走 `admin:ai:settings`，不给「系统设置」权限也能管。"""
    r = client.get(CONNECTION, headers=manager_headers).json()
    assert r["code"] == 20002, r
    r = client.put(CONNECTION, headers=manager_headers, json=_payload("https://ai.example.com/v1")).json()
    assert r["code"] == 20002, r
