"""运行指标、JSON 日志与备份恢复演练纯逻辑测试。"""

import json
import logging

import pytest
from sqlalchemy.engine.url import make_url

from app.core import reqctx
from app.core.observability import JsonLogFormatter, MetricsRegistry
from app.modules.maintenance.drill import (
    build_mysql_restore_cmd,
    compare_row_counts,
    prepare_container_cnf,
    safe_ident,
    scratch_db_name,
)


def test_json_log_formatter_includes_trace_id():
    tok = reqctx.set_context(reqctx.RequestContext(trace_id="abcd1234efgh5678", ip="127.0.0.1", user_agent="t"))
    try:
        rec = logging.LogRecord("test.logger", logging.INFO, __file__, 1, "hello %s", ("world",), None)
        line = JsonLogFormatter().format(rec)
        obj = json.loads(line)
        assert obj["msg"] == "hello world"
        assert obj["traceId"] == "abcd1234efgh5678"
        assert obj["level"] == "INFO"
    finally:
        reqctx.reset_context(tok)


def test_metrics_registry_aggregates_classes_slow_and_top_routes():
    reg = MetricsRegistry(slow_threshold_ms=100)
    reg.record("GET", "/api/v1/customers", 200, 20)
    reg.record("GET", "/api/v1/customers", 200, 30)
    reg.record("POST", "/api/v1/export", 500, 250)
    snap = reg.snapshot()
    assert snap["totalRequests"] == 3
    assert snap["byClass"]["2xx"] == 2 and snap["byClass"]["5xx"] == 1
    assert snap["slowRequests"] == 1
    assert snap["avgDurationMs"] == pytest.approx(100.0)
    assert snap["topSlowRoutes"][0]["route"] == "POST /api/v1/export"
    assert "bizsys_http_requests_total 3" in reg.prometheus_text()


def test_metrics_runtime_endpoint_permission_and_formats(client, admin_headers):
    unauth = client.get("/api/v1/metrics/runtime")
    assert unauth.json()["code"] != 0

    r = client.get("/api/v1/metrics/runtime", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["totalRequests"] > 0

    p = client.get("/api/v1/metrics/runtime?format=prometheus", headers=admin_headers)
    assert "bizsys_uptime_seconds" in p.text


def test_scratch_db_name_and_safe_ident():
    s1 = scratch_db_name("bizsys")
    assert s1 != "bizsys" and "_drill_" in s1 and len(s1) <= 64
    assert scratch_db_name("bizsys") != scratch_db_name("bizsys")
    with pytest.raises(ValueError):
        safe_ident("bizsys` DROP DATABASE `x")
    with pytest.raises(ValueError):
        safe_ident("bad-name")


def test_compare_row_counts_tolerance_missing_and_critical():
    base = {"sys_user": 10, "sys_menu": 100, "alembic_version": 1, "biz_table": 1000}
    good_actual = dict(base, biz_table=1001)
    r = compare_row_counts(base, good_actual, tolerance_ratio=0.001)
    assert r["ok"] and r["checkedTables"] == 4

    bad_actual = dict(base, biz_table=980)
    assert not compare_row_counts(base, bad_actual, tolerance_ratio=0.001)["ok"]

    missing = dict(base)
    del missing["sys_menu"]
    assert not compare_row_counts(base, missing)["ok"]

    empty_critical = dict(base, sys_user=0)
    assert not compare_row_counts(base, empty_critical)["ok"]


def test_build_mysql_restore_cmd_never_puts_password_on_argv(monkeypatch):
    url = make_url("mysql+pymysql://root:SecretPw123@127.0.0.1:3307/bizsys?charset=utf8mb4")
    cmd, _env = build_mysql_restore_cmd(url, "bizsys_drill_a1b2c3", "bizsys-test-mysql", "/tmp/bizsys_drill_a1b2c3.cnf")
    joined = " ".join(cmd)
    assert "SecretPw123" not in joined
    assert cmd[:3] == ["docker", "exec", "-i"] and cmd[-1] == "bizsys_drill_a1b2c3"
    assert "--port=3306" in cmd and "--port=3307" not in cmd

    monkeypatch.setattr("app.modules.maintenance.drill.shutil.which", lambda _: "/usr/bin/mysql")
    cmd2, env2 = build_mysql_restore_cmd(url, "bizsys_drill_a1b2c3")
    assert "SecretPw123" not in " ".join(cmd2)
    assert env2["MYSQL_PWD"] == "SecretPw123"



def test_prepare_container_cnf_passes_password_via_stdin_and_cleans_up(monkeypatch):
    calls = []

    class _R:
        returncode = 0
        stderr = b""

    def fake_run(cmd, **kw):
        calls.append((cmd, kw.get("input")))
        return _R()

    monkeypatch.setattr("app.modules.maintenance.drill.subprocess.run", fake_run)
    path, cleanup = prepare_container_cnf("bizsys-test-mysql", "SecretPw123")
    assert path.startswith("/tmp/bizsys_drill_") and path.endswith(".cnf")
    cleanup()

    write_cmd, write_input = calls[0]
    assert "SecretPw123" not in " ".join(write_cmd)
    assert b"password=" in write_input
    assert calls[1][0] == ["docker", "exec", "bizsys-test-mysql", "rm", "-f", path]



def test_builtin_dump_excludes_generated_columns_on_real_schema():
    import pymysql

    from app.core.config import settings
    from app.modules.maintenance.backup import _non_generated_columns

    u = make_url(settings.db_url)
    conn = pymysql.connect(
        host=u.host or "127.0.0.1", port=u.port or 3306, user=u.username or "root",
        password=u.password or "", database=u.database, charset="utf8mb4",
    )
    try:
        with conn.cursor() as cur:
            cols = _non_generated_columns(cur, "approval_instance")
        assert "id" in cols and "status" in cols
        assert "running_key" not in cols
    finally:
        conn.close()



def test_slow_request_json_log_carries_nonempty_trace_id(client, monkeypatch):
    from app.core.config import settings
    from app.main import metrics_registry  # noqa: F401

    monkeypatch.setattr(settings, "slow_request_ms", 0)
    records: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record):
            if record.name == "bizsys.http":
                records.append(JsonLogFormatter().format(record))

    h = Capture()
    logging.getLogger().addHandler(h)
    try:
        client.get("/api/v1/health/detail")
    finally:
        logging.getLogger().removeHandler(h)

    slow = [json.loads(line) for line in records if "slow request" in line]
    assert slow, "slow request warning should be emitted when threshold=0"
    assert all(len(o.get("traceId") or "") >= 16 for o in slow), slow
