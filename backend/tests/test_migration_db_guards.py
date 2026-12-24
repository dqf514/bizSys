"""真实 alembic 迁移库守卫测试：只在 BIZSYS_TEST_ALEMBIC=1 下运行（create_all 测试库不跑）。

验证迁移独有的数据库级防线：alembic 版本表、6 组只追加触发器、审计表防篡改、
NDA 证据防篡改但允许纯撤销（0.94.4 生产库 revoke 报错回归）。
"""

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.core.db import engine

pytestmark = pytest.mark.skipif(
    os.environ.get("BIZSYS_TEST_ALEMBIC") != "1",
    reason="requires BIZSYS_TEST_ALEMBIC=1 against alembic-migrated database",
)

EXPECTED_TRIGGERS = {
    "trg_sys_audit_log_no_update",
    "trg_sys_audit_log_no_delete",
    "trg_vis_nda_no_update",
    "trg_vis_nda_no_delete",
    "trg_vis_access_log_no_update",
    "trg_vis_access_log_no_delete",
    "trg_hr_authorization_event_no_update",
    "trg_hr_authorization_event_no_delete",
    "trg_kb_link_log_no_update",
    "trg_kb_link_log_no_delete",
    "trg_sys_audit_failure_no_update",
    "trg_sys_audit_failure_no_delete",
}


def test_alembic_version_and_expected_triggers_present():
    with engine.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert version, "alembic_version must be populated by migrations"
        rows = conn.execute(
            text("SELECT TRIGGER_NAME FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA = DATABASE()")
        ).all()
    present = {r[0] for r in rows}
    missing = EXPECTED_TRIGGERS - present
    assert not missing, f"missing database triggers from migrations: {sorted(missing)}"


def test_sys_audit_log_update_and_delete_blocked_by_trigger(client, admin_headers):
    with engine.connect() as conn:
        row_id = conn.execute(text("SELECT id FROM sys_audit_log ORDER BY id DESC LIMIT 1")).scalar()
    assert row_id is not None, "audit log should contain login records"

    with pytest.raises(OperationalError):
        with engine.begin() as conn:
            conn.execute(text("UPDATE sys_audit_log SET action = action WHERE id = :i"), {"i": row_id})
    with pytest.raises(OperationalError):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM sys_audit_log WHERE id = :i"), {"i": row_id})


def test_nda_tamper_blocked_but_pure_revoke_allowed_without_manual_install(client, admin_headers):
    created = client.post(
        "/api/v1/visitor/nda",
        json={
            "title": f"NDA_mig_guard_{uuid.uuid4().hex[:8]}",
            "visitor_name": "迁移守卫测试",
            "signature_data": "sig-mig-guard",
        },
        headers=admin_headers,
    ).json()
    assert created["code"] == 0, created
    nid = created["data"]["id"]

    with pytest.raises(OperationalError):
        with engine.begin() as conn:
            conn.execute(text("UPDATE vis_nda SET signature_data = 'evil' WHERE id = :i"), {"i": nid})
    with pytest.raises(OperationalError):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM vis_nda WHERE id = :i"), {"i": nid})

    revoked = client.post(f"/api/v1/visitor/nda/{nid}/revoke", headers=admin_headers).json()
    assert revoked["code"] == 0 and revoked["data"]["status"] == "revoked", revoked
