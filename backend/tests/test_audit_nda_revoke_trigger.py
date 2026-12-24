"""迁移触发器与 NDA 撤销接口兼容回归（模拟 alembic 迁移库触发器环境）。"""

import importlib.util
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.core.db import engine
from app.modules.visitor.models import VisitorNda  # noqa: F401


def _trigger_sql() -> str:
    mig_path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "j12b3c4d5e6_vis_nda_revoke_trigger.py"
    spec = importlib.util.spec_from_file_location("nda_revoke_mig", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod._revoke_trigger_sql()


def _exec_ddl(sql: str) -> None:
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(sql))


def test_nda_revoke_allowed_but_evidence_tamper_blocked(client, admin_headers, db):
    nda1 = client.post(
        "/api/v1/visitor/nda",
        json={"title": f"NDA_trigger_{uuid.uuid4().hex[:8]}", "visitor_name": "签署人甲", "signature_data": "sig-1"},
        headers=admin_headers,
    ).json()
    assert nda1["code"] == 0, nda1
    nid1 = nda1["data"]["id"]

    db.commit()
    _exec_ddl("DROP TRIGGER IF EXISTS trg_vis_nda_no_update")
    _exec_ddl(_trigger_sql())
    try:
        # 1. 纯撤销状态流转放行
        rev = client.post(f"/api/v1/visitor/nda/{nid1}/revoke", headers=admin_headers).json()
        assert rev["code"] == 0 and rev["data"]["status"] == "revoked", rev

        # 2. 同一行已撤销后不可重复篡改、不可改证据列
        with pytest.raises(OperationalError), engine.begin() as conn:
            conn.execute(text("UPDATE vis_nda SET signature_data='tampered' WHERE id=:i"), {"i": nid1})
        with pytest.raises(OperationalError), engine.begin() as conn:
            conn.execute(text("UPDATE vis_nda SET title='tampered' WHERE id=:i"), {"i": nid1})

        # 3. 另一张单不能借撤销之名夹带修改证据列（混合 UPDATE）
        nda2 = client.post(
            "/api/v1/visitor/nda",
            json={
                "title": f"NDA_trigger_{uuid.uuid4().hex[:8]}",
                "visitor_name": "签署人乙",
                "signature_data": "sig-2",
            },
            headers=admin_headers,
        ).json()
        nid2 = nda2["data"]["id"]
        with pytest.raises(OperationalError), engine.begin() as conn:
            conn.execute(
                text("UPDATE vis_nda SET status='revoked', visitor_name='other' WHERE id=:i"), {"i": nid2}
            )
    finally:
        _exec_ddl("DROP TRIGGER IF EXISTS trg_vis_nda_no_update")
        if os.environ.get("BIZSYS_TEST_ALEMBIC") == "1":
            _exec_ddl(_trigger_sql())
