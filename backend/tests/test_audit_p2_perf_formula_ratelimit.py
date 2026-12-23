"""P2 回归：公式非有限值、敏感限流 fail-closed、流式导出与批量余额口径。"""

import io

from openpyxl import load_workbook

from app.core import ratelimit
from app.core.exceptions import BizException
from app.modules.oa.service import _eval_formula, _hours_of, _sum_of_column


def test_formula_non_finite_returns_none_and_round_parity_kept():
    assert _eval_formula("1e308*1e308", {}) is None
    assert _eval_formula("1e308", {}) == 1e308
    assert _sum_of_column({"t": [{"a": "1e308"}, {"a": "1e308"}]}, "t", "a") is None
    assert _hours_of(float("nan")) is None
    assert _hours_of(float("inf")) is None
    # 与前端 roundHalfEven 保持一致的既有半偶舍入口径（不改业务舍入约定）
    assert _eval_formula("ROUND(2.675, 2)", {}) == round(2.675, 2) == 2.67
    assert _eval_formula("ROUND(1.005, 2)", {}) == round(1.005, 2) == 1.0


def test_ratelimit_fail_closed_for_security_scopes(monkeypatch):
    def _boom():
        raise RuntimeError("redis down")

    monkeypatch.setattr(ratelimit, "get_redis", _boom)
    # 默认普通场景 fail-open
    assert ratelimit.hit("normal_q", "ip", "127.0.0.1", 5, 60) is True
    # fail_closed=True 拒绝（hit False，guard 抛 20015）
    assert ratelimit.hit("auth_login", "ip", "127.0.0.1", 5, 60, fail_closed=True) is False
    try:
        ratelimit.guard("auth_login", ip="127.0.0.1", limit_ip=5, window_sec=60, fail_closed=True)
        raise AssertionError("fail-closed guard should raise BizException")
    except BizException as exc:
        assert exc.code == 20015


def test_streaming_exports_valid_xlsx_and_temp_cleanup(client, admin_headers, monkeypatch):
    import tempfile

    real_mkstemp = tempfile.mkstemp
    created_paths: list[str] = []

    def _track_mkstemp(*args, **kwargs):
        fd, path = real_mkstemp(*args, **kwargs)
        created_paths.append(path)
        return fd, path

    monkeypatch.setattr(tempfile, "mkstemp", _track_mkstemp)

    r1 = client.get("/api/v1/finance/payments/export", headers=admin_headers)
    assert r1.status_code == 200
    assert r1.content[:2] == b"PK"
    wb = load_workbook(io.BytesIO(r1.content), read_only=True)
    assert wb.sheetnames

    r2 = client.post("/api/v1/asset/items/export", headers=admin_headers)
    assert r2.status_code == 200, r2.text[:300]
    assert r2.content[:2] == b"PK"
    wb2 = load_workbook(io.BytesIO(r2.content), read_only=True)
    assert wb2.sheetnames
    assert created_paths, "streaming export should use temp file"
    import os

    assert all(not os.path.exists(p) for p in created_paths), "temporary xlsx files must be cleaned up"


def test_batched_model_dicts_two_arg_enrich_and_batches(db):
    from sqlalchemy import select

    from app.modules.crm.models import Customer
    from app.services.excel import batched_model_dicts

    stmt = select(Customer).where(Customer.deleted == 0).order_by(Customer.id)
    seen_batches = []

    def _enrich(session, items):
        assert session is db
        seen_batches.append(len(items))
        for it in items:
            it["_enriched"] = True

    rows = list(batched_model_dicts(db, stmt, lambda r: {"id": r.id}, batch_size=2, enrich=_enrich))
    assert all(r["_enriched"] for r in rows)
    assert all(0 < n <= 2 for n in seen_batches)
