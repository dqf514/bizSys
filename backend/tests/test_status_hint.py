"""读时状态：有效期 / 寿命**只出现在出参里，库里不落**（模型中心 0.37.0）。

这四类状态（校准有效期、软件许可到期、工装寿命、平台检定）都靠定时扫描或人工维护
才会变更，落到列上就会和「证书换新了但没人改列」漂移 —— 所以口径是：

- `ast_calibration` / `ast_software_license` 的 `status` 只是**台账生命周期**
  （`active` 在用 / `void` 作废），**没有** `overdue` / `expired` 这类值；
- 出参的 `statusHint` / `lifeRate` / `lifeHint` 一律**读时算**；
- `mes/guards.py::calibration_valid` 按 `valid_until < 今天` 判定，而不是查一个
  永远匹配不到的状态值（早先查 `status='overdue'` 时守卫是静默失效的）。

**隔离**：机台号一律 `SUF` 派生 —— 校准守卫按 `ast_calibration.asset_no = 工单 machine_id`
拦截，共用 `M01` 会让 `test_digitalasset` / `test_linkage_idempotent` / `test_mes` 的
开工被这里造出来的过期校准误伤。
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy import select

from app.core import response as R
from app.core.db import SessionLocal, engine
from app.modules.asset.maint_models import Calibration, Fixture, SoftwareLicense

SUF = uuid.uuid4().hex[:8]
ASSET = "/api/v1/asset"
MES = "/api/v1/mes"
TODAY = date.today()
D = lambda offset: (TODAY + timedelta(days=offset)).strftime("%Y-%m-%d")  # noqa: E731
MACHINE = f"MQ{SUF}"


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(engine).get_columns(table)}


def _mk_calibration(**kwargs) -> int:
    """直接落一条旧校准台账行（0.48.0 起该表**只读归档**，写端点已下线）。"""
    db = SessionLocal()
    try:
        row = Calibration(**kwargs)
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.close()


def _void_calibration(row_id: int) -> None:
    db = SessionLocal()
    try:
        db.get(Calibration, row_id).status = "void"
        db.commit()
    finally:
        db.close()


# ---------------- 库里不落读时状态 ----------------


def test_read_time_states_have_no_columns():
    calib = _columns("ast_calibration")
    assert "status_hint" not in calib, calib
    license_cols = _columns("ast_software_license")
    assert "status_hint" not in license_cols, license_cols
    fixture_cols = _columns("ast_fixture")
    assert "life_rate" not in fixture_cols, fixture_cols
    assert "life_hint" not in fixture_cols, fixture_cols

    # 台账生命周期只认 active / void —— 没有 overdue / expired / due_soon 这类值
    db = SessionLocal()
    try:
        assert set(db.scalars(select(Calibration.status).distinct()).all()) <= {"active", "void"}
        assert set(db.scalars(select(SoftwareLicense.status).distinct()).all()) <= {"active", "void"}
        assert set(db.scalars(select(Fixture.status).distinct()).all()) <= {"in_use", "maintenance", "scrapped"}
    finally:
        db.close()


def test_repeated_gets_do_not_write(client, admin_headers):
    """读时算 ≠ 每次读都写：连续 GET 不改 `version` / `updateTime` / 状态列。"""
    # 机台号与 MES 守卫用例错开：这张过期证书只验证读时计算，不该拦住别的用例的开工
    row_id = _mk_calibration(calib_no=f"CAL-RO-{SUF}", asset_no=f"MQ6{SUF}", valid_until=TODAY - timedelta(days=1))
    r = client.get(f"{ASSET}/calibrations/{row_id}", headers=admin_headers).json()
    assert r["code"] == 0, r
    first = r["data"]
    assert first["statusHint"] == "overdue"

    for _ in range(3):
        again = client.get(f"{ASSET}/calibrations/{row_id}", headers=admin_headers).json()["data"]
        assert again["statusHint"] == "overdue"
        assert again["version"] == first["version"]
        assert again["updateTime"] == first["updateTime"]
        assert again["status"] == "active"

    db = SessionLocal()
    try:
        row = db.get(Calibration, row_id)
        assert row.status == "active" and row.version == first["version"]
    finally:
        db.close()


def test_hint_flips_without_touching_status_column(client, admin_headers):
    """改有效期 → hint 立刻翻转，而 `status` 列自始至终是 `active`（没有 overdue 这个值）。"""
    r = client.post(
        f"{ASSET}/software-licenses",
        headers=admin_headers,
        json={"licenseNo": f"LIC-HINT-{SUF}", "softwareName": "NX", "licenseType": "subscription"},
    ).json()
    assert r["code"] == 0, r
    lic = r["data"]
    assert lic["statusHint"] == "active"  # 没填到期日

    for expire, expected in ((D(15), "renew_due"), (D(-1), "expired"), (D(200), "active")):
        r = client.put(
            f"{ASSET}/software-licenses/{lic['id']}", headers=admin_headers, json={"expireDate": expire}
        ).json()
        assert r["code"] == 0, r
        assert r["data"]["statusHint"] == expected, r["data"]
        assert r["data"]["status"] == "active"

    db = SessionLocal()
    try:
        row = db.get(SoftwareLicense, lic["id"])
        assert row.status == "active"
    finally:
        db.close()


# ---------------- MES 校准守卫回归 ----------------


@pytest.fixture(scope="module")
def project_no(client, admin_headers):
    r = client.post(
        "/api/v1/project/projects",
        headers=admin_headers,
        json={"name": f"读时状态用例项目_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r
    return r["data"]["projectNo"]


def _mk_work_order(client, headers, project_no: str, machine_id: str) -> dict:
    r = client.post(
        f"{MES}/work-orders",
        headers=headers,
        json={"projectNo": project_no, "machineId": machine_id, "processStepNo": "10"},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _start(client, headers, wo_id: int) -> dict:
    return client.post(
        f"{MES}/work-orders/{wo_id}/transition",
        headers=headers,
        json={"action": "start", "values": {"startTime": "2026-12-01 08:00"}},
    ).json()


def test_expired_calibration_blocks_work_order_start(client, admin_headers, project_no):
    calib_id = _mk_calibration(
        calib_no=f"CAL-EXP-{SUF}", asset_no=MACHINE, asset_name="三坐标", valid_until=TODAY - timedelta(days=1)
    )
    r = client.get(f"{ASSET}/calibrations/{calib_id}", headers=admin_headers).json()
    assert r["code"] == 0, r
    calib = r["data"]
    # 台账状态不是 overdue（库里没有这个值）—— 拦截靠的是有效期
    assert calib["status"] == "active" and calib["statusHint"] == "overdue"

    wo = _mk_work_order(client, admin_headers, project_no, MACHINE)
    r = _start(client, admin_headers, wo["id"])
    assert r["code"] == R.MES_GUARD_BLOCKED, r
    assert client.get(f"{MES}/work-orders/{wo['id']}", headers=admin_headers).json()["data"]["status"] == "pending"

    # `transitions` 出参同样把这条边置灰（守卫原因）。
    # **先补齐 need 字段**：`transitions_out` 的判定顺序是 权限 → 缺必填 → 守卫，
    # 工单还没填开工时间时 `reason` 是 `need_fields`（补齐表单优先于守卫原因）。
    client.put(f"{MES}/work-orders/{wo['id']}", headers=admin_headers, json={"startTime": "2026-12-01 08:00"})
    items = client.get(f"{MES}/work-orders/{wo['id']}/transitions", headers=admin_headers).json()["data"]["items"]
    start_edge = next(i for i in items if i["action"] == "start")
    assert start_edge["allowed"] is False and "超期" in start_edge["reason"], start_edge

    # 证书作废 → 不再算超期（回落分支只认 status='active' 的行）
    _void_calibration(calib_id)
    r = _start(client, admin_headers, wo["id"])
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r


def test_valid_calibration_and_other_machine_do_not_block(client, admin_headers, project_no):
    # 机台号各用各的 —— 上一条用例造出来的过期证书即使没被作废，也误伤不到这里
    good = f"MQ5{SUF}"
    _mk_calibration(calib_no=f"CAL-OK-{SUF}", asset_no=good, valid_until=TODAY + timedelta(days=180))

    ok = _mk_work_order(client, admin_headers, project_no, good)
    r = _start(client, admin_headers, ok["id"])
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r

    # 过期证书挂在**别的**机台上 → 不误伤
    other = f"MQ2{SUF}"
    _mk_calibration(calib_no=f"CAL-OTHER-{SUF}", asset_no=other, valid_until=TODAY - timedelta(days=30))
    free = _mk_work_order(client, admin_headers, project_no, f"MQ3{SUF}")
    r = _start(client, admin_headers, free["id"])
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r

    # 没填有效期的证书不算超期
    _mk_calibration(calib_no=f"CAL-NONE-{SUF}", asset_no=f"MQ4{SUF}")
    blank = _mk_work_order(client, admin_headers, project_no, f"MQ4{SUF}")
    r = _start(client, admin_headers, blank["id"])
    assert r["code"] == 0, r


def test_guard_degrades_when_calibration_table_missing():
    """校准台账表未落地 → 按「无校准数据」放行，绝不让开工 500（与产能看板同口径）。"""
    from app.modules.mes.guards import calibration_valid

    class _Wo:
        machine_id = MACHINE

    db = SessionLocal()
    try:
        # `refs.table_exists` 按 session 缓存探测结果；把结论钉成「表不存在」
        db.info["mc_known_tables"] = {"ast_calibration": False}
        assert calibration_valid(db, _Wo(), None, {}) is None
    finally:
        db.close()
