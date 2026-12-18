"""EHS 域的 HTTP 口径（模型中心 0.38.0）。

覆盖：

- 环境监测记录：**不发号**（监测点位是物理标识）、`(点位, 日期, 班次)` 复合唯一、确认后锁定；
- 烘箱记录：`OV` 取号、设备 / 项目 / 零件硬引用、编辑接口改不了状态；
- 危化品：编码手填唯一、**低库存是读时 `statusHint`（不落库）**、停用 / 恢复；
- 废弃物：`WR` 取号、入暂存间 / 处置的 `need` 必填、已处置锁定；
- 能耗：`ER` 取号、归期由记录日期派生、确认；
- 六类台账的 `/counts` `/meta` 静态路径不被 `/{rid}` 吃掉。

销毁单（接审批引擎）在 `tests/test_destroy_flow.py` 单独覆盖。
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.db import SessionLocal
from app.modules.asset.equipment_models import Equipment
from app.modules.asset.models import Item

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/ehs"

PATHS = (
    "/env-records",
    "/oven-records",
    "/chemicals",
    "/waste-records",
    "/energy-records",
    "/destroy-records",
)


# ---------------- helpers ----------------


@contextlib.contextmanager
def _session(commit: bool = False) -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        if commit:
            s.commit()
    finally:
        s.close()


@pytest.fixture(scope="module")
def ctx(client, admin_headers):
    """真实项目 + 料号 + 设备（`project_no` / `part_no` / `oven_no` 都是硬引用）。"""
    r = client.post(
        "/api/v1/project/projects",
        headers=admin_headers,
        json={"name": f"EHS用例项目_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r
    project = r["data"]

    part_no = f"EP{SUF}"
    equipment_no = f"EQ{SUF}"
    with _session(commit=True) as db:
        db.add(Item(code=part_no, name=f"EHS用例料号_{SUF}"))
        db.add(Equipment(equipment_no=equipment_no, name=f"EHS用例烘箱_{SUF}", category="test"))
        db.flush()

    return {"projectNo": project["projectNo"], "partNo": part_no, "equipmentNo": equipment_no}


def _transition(client, headers, path: str, rid: int, action: str, values: dict | None = None) -> dict:
    return client.post(
        f"{BASE}{path}/{rid}/transition",
        headers=headers,
        json={"action": action, "values": values or {}},
    ).json()


# ---------------- 环境监测记录 ----------------


def test_env_record_unique_confirm_and_lock(client, admin_headers):
    point = f"PT{SUF}"
    body = {
        "pointCode": point,
        "zone": "涂装间",
        "zoneLevel": "green",
        "recordDate": "2026-12-01",
        "shift": "day",
        "temperature": 22.5,
        "humidity": 55,
        "dust": 1.2,
        "result": "normal",
        "recorder": "admin",
    }
    r = client.post(f"{BASE}/env-records", headers=admin_headers, json=body).json()
    assert r["code"] == 0, r
    row = r["data"]
    # 不发号：标识就是监测点位本身
    assert row["pointCode"] == point and row["status"] == "pending"
    assert row["statusText"] == "待确认"
    assert row["temperature"] == 22.5

    # 同一监测点位 + 同一日期 + 同一班次只记一条
    r = client.post(f"{BASE}/env-records", headers=admin_headers, json=body).json()
    assert r["code"] == R.EHS_DUPLICATE, r
    # 换班次即可
    r = client.post(f"{BASE}/env-records", headers=admin_headers, json={**body, "shift": "night"}).json()
    assert r["code"] == 0, r

    # 必填缺失一次性汇总；未知字段直接拒；枚举取值非法
    r = client.post(f"{BASE}/env-records", headers=admin_headers, json={"zone": "涂装间"}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(f"{BASE}/env-records", headers=admin_headers, json={"pointCode": f"X{SUF}", "nope": 1}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(
        f"{BASE}/env-records", headers=admin_headers, json={"pointCode": f"X{SUF}", "zoneLevel": "purple"}
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 记录人是硬引用（人员必须存在）
    r = client.post(
        f"{BASE}/env-records",
        headers=admin_headers,
        json={"pointCode": f"X{SUF}", "recorder": f"ghost_{SUF}"},
    ).json()
    assert r["code"] == R.EHS_REF_INVALID, r

    # 确认 → 锁定（记录类台账确认后就是证据）
    r = _transition(client, admin_headers, "/env-records", row["id"], "confirm")
    assert r["code"] == 0 and r["data"]["status"] == "confirmed", r
    r = client.put(f"{BASE}/env-records/{row['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.EHS_INVALID_STATE, r
    r = client.delete(f"{BASE}/env-records/{row['id']}", headers=admin_headers).json()
    assert r["code"] == R.EHS_INVALID_STATE, r

    # 退回补录后可再改
    r = _transition(client, admin_headers, "/env-records", row["id"], "reopen")
    assert r["code"] == 0 and r["data"]["status"] == "pending", r
    r = client.put(f"{BASE}/env-records/{row['id']}", headers=admin_headers, json={"remark": "补录"}).json()
    assert r["code"] == 0 and r["data"]["remark"] == "补录", r

    # 动作码不存在 / 当前状态没有这条边
    r = _transition(client, admin_headers, "/env-records", row["id"], "nope")
    assert r["code"] == R.MC_TRANSITION_ACTION_UNKNOWN, r
    r = _transition(client, admin_headers, "/env-records", row["id"], "reopen")
    assert r["code"] == R.MC_TRANSITION_NOT_ALLOWED, r


# ---------------- 烘箱记录 ----------------


def test_oven_record_numbering_and_refs(client, admin_headers, ctx):
    body = {
        "ovenNo": ctx["equipmentNo"],
        "projectNo": ctx["projectNo"],
        "partNo": ctx["partNo"],
        "bakeDate": "2026-12-02",
        "temperature": 180,
        "durationHours": 4,
        "operator": "admin",
        "result": "pass",
    }
    r = client.post(f"{BASE}/oven-records", headers=admin_headers, json=body).json()
    assert r["code"] == 0, r
    row = r["data"]
    assert row["ovenRecordNo"].startswith("OV"), row["ovenRecordNo"]
    assert row["status"] == "pending"

    # 设备 / 料号硬引用
    r = client.post(f"{BASE}/oven-records", headers=admin_headers, json={**body, "ovenNo": f"NOEQ{SUF}"}).json()
    assert r["code"] == R.EHS_REF_INVALID, r
    r = client.post(f"{BASE}/oven-records", headers=admin_headers, json={**body, "partNo": f"NOPART{SUF}"}).json()
    assert r["code"] == R.EHS_REF_INVALID, r

    # 0.60.0：单号一律自动发放 —— 客户端传的 ovenRecordNo 被忽略，另发新号
    r = client.post(
        f"{BASE}/oven-records", headers=admin_headers, json={**body, "ovenRecordNo": row["ovenRecordNo"]}
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["ovenRecordNo"] != row["ovenRecordNo"], "客户端注入的编号不应生效"
    assert r["data"]["ovenRecordNo"].startswith("OV")

    # 状态不在字段规格里 —— 编辑接口改不了状态（堵住 PUT 绕过状态机）
    r = client.put(f"{BASE}/oven-records/{row['id']}", headers=admin_headers, json={"status": "confirmed"}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.put(f"{BASE}/oven-records/{row['id']}", headers=admin_headers, json={"temperature": 200}).json()
    assert r["code"] == 0 and r["data"]["temperature"] == 200, r

    r = _transition(client, admin_headers, "/oven-records", row["id"], "confirm")
    assert r["code"] == 0 and r["data"]["status"] == "confirmed", r


# ---------------- 危化品 ----------------


def test_chemical_low_stock_is_read_time_only(client, admin_headers):
    code = f"CH{SUF}"
    r = client.post(
        f"{BASE}/chemicals",
        headers=admin_headers,
        json={
            "chemicalCode": code,
            "name": f"异丙醇_{SUF}",
            "casNo": "67-63-0",
            "category": "flammable",
            "unit": "L",
            "storageLocation": "危化品柜A",
            "stockQty": 5,
            "safetyStock": 10,
            "owner": "admin",
        },
    ).json()
    assert r["code"] == 0, r
    row = r["data"]
    # 状态列只管台账生命周期；低库存是读时算出来的提示
    assert row["status"] == "normal" and row["statusText"] == "正常"
    assert row["statusHint"] == "low"

    r = client.put(f"{BASE}/chemicals/{row['id']}", headers=admin_headers, json={"stockQty": 50}).json()
    assert r["code"] == 0, r
    assert r["data"]["statusHint"] == "" and r["data"]["status"] == "normal"

    # 库里没有「低库存」状态列 —— 状态只会被停用 / 恢复改写
    r = _transition(client, admin_headers, "/chemicals", row["id"], "disable")
    assert r["code"] == 0 and r["data"]["status"] == "disabled", r
    r = _transition(client, admin_headers, "/chemicals", row["id"], "enable")
    assert r["code"] == 0 and r["data"]["status"] == "normal", r

    # 编码唯一；MSDS 路径必须是相对路径
    r = client.post(
        f"{BASE}/chemicals", headers=admin_headers, json={"chemicalCode": code, "name": "重复编码"}
    ).json()
    assert r["code"] == R.EHS_DUPLICATE, r
    r = client.post(
        f"{BASE}/chemicals",
        headers=admin_headers,
        json={"chemicalCode": f"CH2{SUF}", "name": "穿越路径", "msdsPath": "../etc/passwd"},
    ).json()
    assert r["code"] == R.EHS_REF_INVALID, r


# ---------------- 废弃物 ----------------


def test_waste_record_flow_needs_and_lock(client, admin_headers, ctx):
    r = client.post(
        f"{BASE}/waste-records",
        headers=admin_headers,
        json={
            "wasteType": "clay",
            "source": f"油泥间_{SUF}",
            "projectNo": ctx["projectNo"],
            "qty": 120,
            "unit": "kg",
        },
    ).json()
    assert r["code"] == 0, r
    row = r["data"]
    assert row["wasteNo"].startswith("WR"), row["wasteNo"]
    assert row["status"] == "recorded" and row["statusText"] == "已产生"

    # 入暂存间必须给暂存位置
    r = _transition(client, admin_headers, "/waste-records", row["id"], "store")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(client, admin_headers, "/waste-records", row["id"], "store", {"storage_location": "暂存间B"})
    assert r["code"] == 0 and r["data"]["status"] == "stored", r
    assert r["data"]["storageLocation"] == "暂存间B"

    # 处置必须给处置方式 + 处置日期
    r = _transition(client, admin_headers, "/waste-records", row["id"], "dispose")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(
        client,
        admin_headers,
        "/waste-records",
        row["id"],
        "dispose",
        {"dispose_method": "outsourced", "dispose_date": "2026-12-10", "disposer": "admin"},
    )
    assert r["code"] == 0 and r["data"]["status"] == "disposed", r

    # 已处置 = 证据：不能改也不能删
    r = client.put(f"{BASE}/waste-records/{row['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.EHS_INVALID_STATE, r
    r = client.delete(f"{BASE}/waste-records/{row['id']}", headers=admin_headers).json()
    assert r["code"] == R.EHS_INVALID_STATE, r


# ---------------- 能耗 ----------------


def test_energy_record_period_derived_and_confirm(client, admin_headers, ctx):
    r = client.post(
        f"{BASE}/energy-records",
        headers=admin_headers,
        json={
            "energyScope": "electricity",
            "projectNo": ctx["projectNo"],
            "equipmentNo": ctx["equipmentNo"],
            "recordDate": "2026-12-14",
            "amount": 386.5,
            "unit": "kWh",
            "meterNo": f"M{SUF}",
            "recorder": "admin",
        },
    ).json()
    assert r["code"] == 0, r
    row = r["data"]
    assert row["energyNo"].startswith("ER"), row["energyNo"]
    # 归期缺省由记录日期派生
    assert row["period"] == "2026-12", row
    assert row["amount"] == 386.5

    r = _transition(client, admin_headers, "/energy-records", row["id"], "confirm")
    assert r["code"] == 0 and r["data"]["status"] == "confirmed", r
    r = client.delete(f"{BASE}/energy-records/{row['id']}", headers=admin_headers).json()
    assert r["code"] == R.EHS_INVALID_STATE, r

    # 枚举取值非法
    r = client.post(f"{BASE}/energy-records", headers=admin_headers, json={"energyScope": "steam"}).json()
    assert r["code"] == R.GENERIC_PARAM, r


# ---------------- 数值边界与确认必填（FB202612160008） ----------------


def test_ehs_numeric_bounds_and_confirm_need_result(client, admin_headers, ctx):
    """写入校验：负温度 / 零时长 / 湿度 150% / 粉尘 -5 / 电量 -500 全部拒绝；确认必须给结论。"""
    base = {
        "ovenNo": ctx["equipmentNo"],
        "projectNo": ctx["projectNo"],
        "partNo": ctx["partNo"],
        "bakeDate": "2026-12-16",
        "temperature": 180,
        "durationHours": 4,
        "operator": "admin",
    }
    # 烘箱：负温度 / 负时长拒绝（报错带边界文案，不静默钳位）
    r = client.post(f"{BASE}/oven-records", headers=admin_headers, json={**base, "temperature": -5}).json()
    assert r["code"] == R.GENERIC_PARAM and "不能小于" in r["message"], r
    r = client.post(f"{BASE}/oven-records", headers=admin_headers, json={**base, "durationHours": -2}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    # 必填缺失一次性汇总（日期/温度/时长）
    r = client.post(f"{BASE}/oven-records", headers=admin_headers, json={"ovenNo": ctx["equipmentNo"]}).json()
    assert r["code"] == R.GENERIC_PARAM and "烘烤日期" in r["message"], r
    # 环境：湿度上限 100 / 粉尘非负
    env = {"pointCode": f"PT{SUF}B", "recordDate": "2026-12-16", "shift": "day"}
    r = client.post(f"{BASE}/env-records", headers=admin_headers, json={**env, "humidity": 150}).json()
    assert r["code"] == R.GENERIC_PARAM and "不能大于" in r["message"], r
    r = client.post(f"{BASE}/env-records", headers=admin_headers, json={**env, "dust": -5}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    # 能耗：负用量拒绝
    r = client.post(
        f"{BASE}/energy-records",
        headers=admin_headers,
        json={"energyScope": "electricity", "recordDate": "2026-12-16", "amount": -500},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r
    # 确认边必须给结论：空 result 不得把记录锁成证据（need_fields 弹补齐）
    r = client.post(f"{BASE}/oven-records", headers=admin_headers, json=base).json()
    assert r["code"] == 0, r
    rid = r["data"]["id"]
    r = _transition(client, admin_headers, "/oven-records", rid, "confirm")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(client, admin_headers, "/oven-records", rid, "confirm", {"result": "pass"})
    assert r["code"] == 0 and r["data"]["status"] == "confirmed", r


def test_value_range_scan_detects_legacy_dirty_rows(client, admin_headers):
    """FB202612160008：写入校验上线**之前**漏进来的存量脏数据由 `value_range` 扫描兜底检出。

    直接落库越界行（模拟历史数据），只跑 value_range 一类（不触碰其它类的落库副作用），
    断言扫描留痕与当前风险计数都非零，最后清场。
    """
    from datetime import date

    from app.modules.ehs.models import EnvRecord
    from app.modules.modelcenter import scan as scan_svc
    from app.modules.modelcenter.models import ScanLog
    from app.modules.project.models import Project, ProjectShipment

    point = f"DIRT{SUF}"
    proj_no = f"PJDIRT{SUF}"
    with _session(commit=True) as db:
        db.add(EnvRecord(point_code=point, record_date=date(2026, 12, 1), shift="day", humidity=150, dust=-5))
        project = Project(project_no=proj_no, name=f"脏数据口径项目 {SUF}", status="executing")
        db.add(project)
        db.flush()
        db.add(
            ProjectShipment(
                shipment_no=f"FYDIRT{SUF}",
                project_id=project.id,
                project_no=proj_no,
                status="pending",
                qty=-1,
                weight=-50,
            )
        )
        db.flush()
        result = scan_svc.run_scan(db, kinds=("value_range",))
        db.commit()

    try:
        by_kind = result["byKind"]["value_range"]
        assert by_kind["found"] >= 2 and by_kind["created"] >= 2, result
        with _session() as db:
            # ScanLog 是 AppendOnlyModel（无 deleted 列）
            logs = db.scalars(select(ScanLog).where(ScanLog.kind == "value_range")).all()
        assert any(log.ref_no == point for log in logs), "环境脏行应留痕"
        assert any(log.ref_no == f"FYDIRT{SUF}" for log in logs), "发运脏行应留痕"
        with _session() as db:
            live = scan_svc.live_counts(db)
        assert live["value_range"] >= 2
        # 幂等：同一天重扫不重复留痕
        with _session(commit=True) as db:
            again = scan_svc.run_scan(db, kinds=("value_range",))
            db.commit()
        assert again["byKind"]["value_range"]["created"] == 0
    finally:
        with _session(commit=True) as db:
            db.execute(delete(ScanLog).where(ScanLog.kind == "value_range"))
            db.execute(delete(ProjectShipment).where(ProjectShipment.project_no == proj_no))
            db.execute(delete(EnvRecord).where(EnvRecord.point_code == point))
            p = db.scalar(select(Project).where(Project.project_no == proj_no))
            if p is not None:
                db.delete(p)
            db.flush()


# ---------------- 静态路径 ----------------


def test_counts_and_meta_are_not_eaten_by_id(client, admin_headers):
    """`/counts` `/meta` 必须声明在 `/{rid}` 之前 —— 否则会被当成路径参数解析成 422。"""
    for path in PATHS:
        r = client.get(f"{BASE}{path}/counts", headers=admin_headers).json()
        assert r["code"] == 0, (path, r)
        assert "all" in r["data"], (path, r)

        r = client.get(f"{BASE}{path}/meta", headers=admin_headers).json()
        assert r["code"] == 0, (path, r)
        assert r["data"]["flow"] and r["data"]["states"] and r["data"]["fields"], (path, r)

    # 列表带 q 检索 + 分页信封
    r = client.get(f"{BASE}/waste-records", headers=admin_headers, params={"q": f"油泥间_{SUF}"}).json()
    assert r["code"] == 0, r
    assert r["data"]["total"] >= 1 and r["data"]["items"], r

    # 不存在的单据
    r = client.get(f"{BASE}/waste-records/99999999", headers=admin_headers).json()
    assert r["code"] == R.EHS_NOT_FOUND, r
