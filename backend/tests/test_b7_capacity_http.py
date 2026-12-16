"""B7 产能利用率看板 HTTP 层测试 —— 2 个端点此前零覆盖。

覆盖 CLAUDE.md 明写的**全部**口径：
- **占用工时** = `prd_schedule` 中 `resource_type='equipment'` 且
  `status ∈ {scheduled,published,confirmed,done}` 的 `duration_hours` 之和；
  `conflict` 行**单独计冲突数、不占工时**；`cancelled` 不计；按 `plan_start` 落区间统计。
- **可用工时** = 天数 × 24 × 可用系数（idle/running=1.0，maintenance/fault/scrapped=0——
  FB202612160005 起维护/故障不计入产能，此前 0.5）。
- **利用率** = 占用 ÷ 可用 × 100%，**允许 > 100%**（超负荷）。
- **匹配优先级：编号 > 名称 > id**；给了编号却查不到台账 → 按「未登记设备」处理，**不按 id 猜**。
- **降级**：`ast_equipment` 查询失败时按「无台账数据」降级（SAVEPOINT 包裹），接口不 500。
"""

import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import BigInteger, Column, Integer, Numeric, String
from sqlalchemy.orm import DeclarativeBase

from app.modules.asset.equipment_models import Equipment
from app.modules.production import capacity_router as cap
from app.modules.production.models import ProdSchedule

UUID = uuid.uuid4().hex[:8]
BASE = "/api/v1/production"
#: 统计区间做成本次运行唯一（共享测试库跨次残留：固定日期会让历史条目堆满
#: `MAX_EQUIPMENT_ROWS` 上限，把新条目挤出去）——从 UUID 派生 0~279 天偏移，落在 2031 年内
DAY = date(2031, 3, 15) + timedelta(days=int(UUID[:6], 16) % 280)
FROM = DAY.isoformat()
TO = DAY.isoformat()


def _ok(resp):
    body = resp.json()
    assert body["code"] == 0, body
    return body["data"]


def _code(resp):
    return resp.json()["code"]


def _mk_equipment(client, headers, **over):
    body = {
        "equipmentNo": f"CAP{UUID}{uuid.uuid4().hex[:4]}",
        "name": f"产能设备_{UUID}_{uuid.uuid4().hex[:4]}",
        "category": "wind_tunnel",
        "status": "idle",
        "workshop": f"产能车间_{UUID}",
    }
    body.update(over)
    return _ok(client.post("/api/v1/asset/equipments", headers=headers, json=body))


def _mk_schedule(db, **over):
    row = ProdSchedule(
        schedule_no=f"SC{UUID}{uuid.uuid4().hex[:8]}",
        resource_type="equipment",
        plan_start=datetime.combine(DAY, datetime.min.time()) + timedelta(hours=8),
        plan_end=datetime.combine(DAY, datetime.min.time()) + timedelta(hours=12),
        duration_hours=4,
        status="scheduled",
        task_no=f"T{UUID}",
    )
    for k, v in over.items():
        setattr(row, k, v)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _entry(board, equipment_no):
    for e in board["equipment"]:
        if e["equipmentNo"] == equipment_no:
            return e
    return None


# ---------------- 看板结构 ----------------


def test_capacity_board_structure(client, admin_headers):
    board = _ok(client.get(f"{BASE}/capacity/board", headers=admin_headers))
    for key in ("range", "summary", "byCategory", "byWorkshop", "equipment", "trend", "conflicts"):
        assert key in board, f"看板缺字段 {key}"
    for key in (
        "equipmentTotal",
        "scheduledEquipment",
        "avgUtilization",
        "totalScheduleHours",
        "conflictCount",
        "idleEquipment",
        "overloadEquipment",
        "periodCount",
    ):
        assert key in board["summary"], f"summary 缺字段 {key}"
    assert board["range"]["from"] and board["range"]["to"]


def test_capacity_board_range_swapped(client, admin_headers):
    """from > to 时自动纠正，不报错。"""
    board = _ok(
        client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": TO, "to": FROM})
    )
    assert board["range"]["from"] == FROM
    assert board["range"]["to"] == TO


# ---------------- 占用 / 可用 / 利用率口径 ----------------


def test_occupy_hours_only_for_occupy_status(client, admin_headers, db):
    eq = _mk_equipment(client, admin_headers)
    _mk_schedule(db, resource_id=eq["id"], resource_code=eq["equipmentNo"], duration_hours=4, status="scheduled")
    _mk_schedule(db, resource_id=eq["id"], resource_code=eq["equipmentNo"], duration_hours=6, status="published")
    # conflict：单独计冲突数，**不占工时**
    _mk_schedule(
        db,
        resource_id=eq["id"],
        resource_code=eq["equipmentNo"],
        duration_hours=99,
        status="conflict",
        conflict_reason="设备时段重叠",
    )
    # cancelled：完全不计入
    _mk_schedule(db, resource_id=eq["id"], resource_code=eq["equipmentNo"], duration_hours=50, status="cancelled")

    board = _ok(client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO}))
    e = _entry(board, eq["equipmentNo"])
    assert e is not None
    assert e["scheduleHours"] == 10.0, "占用工时口径不对（conflict/cancelled 不应计入）"
    assert e["scheduleCount"] == 2
    assert e["conflictCount"] == 1
    # 单日 × 24h × 系数 1.0
    assert e["availableHours"] == 24.0
    assert e["utilization"] == round(10 / 24 * 100, 2)


def test_availability_factor_by_status(client, admin_headers, db):
    idle = _mk_equipment(client, admin_headers, status="idle")
    maint = _mk_equipment(client, admin_headers, status="maintenance")
    fault = _mk_equipment(client, admin_headers, status="fault")
    scrap = _mk_equipment(client, admin_headers, status="scrapped")

    board = _ok(client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO}))
    assert _entry(board, idle["equipmentNo"])["availableHours"] == 24.0
    # FB202612160005 #23：维护/故障不计入产能（此前 0.5 折算 = 12h，坏设备看起来仍可排产）
    assert _entry(board, maint["equipmentNo"])["availableHours"] == 0.0
    assert _entry(board, fault["equipmentNo"])["availableHours"] == 0.0
    # 报废：可用工时 0，利用率按 0 处理（不除零）
    s = _entry(board, scrap["equipmentNo"])
    assert s["availableHours"] == 0.0
    assert s["utilization"] == 0.0


def test_utilization_can_exceed_100(client, admin_headers, db):
    eq = _mk_equipment(client, admin_headers, status="idle")
    _mk_schedule(db, resource_id=eq["id"], resource_code=eq["equipmentNo"], duration_hours=100)
    board = _ok(client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO}))
    e = _entry(board, eq["equipmentNo"])
    assert e["utilization"] > 100
    assert e["overloaded"] is True


def test_schedule_outside_range_not_counted(client, admin_headers, db):
    eq = _mk_equipment(client, admin_headers)
    _mk_schedule(
        db,
        resource_id=eq["id"],
        resource_code=eq["equipmentNo"],
        duration_hours=8,
        plan_start=datetime.combine(DAY + timedelta(days=5), datetime.min.time()),
        plan_end=datetime.combine(DAY + timedelta(days=5), datetime.min.time()) + timedelta(hours=8),
    )
    board = _ok(client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO}))
    e = _entry(board, eq["equipmentNo"])
    assert e["scheduleHours"] == 0.0
    assert e["scheduleCount"] == 0


def test_non_equipment_resource_not_counted(client, admin_headers, db):
    eq = _mk_equipment(client, admin_headers)
    _mk_schedule(db, resource_id=eq["id"], resource_code=eq["equipmentNo"], duration_hours=8, resource_type="person")
    board = _ok(client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO}))
    assert _entry(board, eq["equipmentNo"])["scheduleHours"] == 0.0


# ---------------- 匹配优先级：编号 > 名称 > id ----------------


def test_match_by_code_wins(client, admin_headers, db):
    eq = _mk_equipment(client, admin_headers)
    other = _mk_equipment(client, admin_headers)
    # 编号指向 eq，id 却指向 other → 必须按编号落到 eq
    _mk_schedule(db, resource_id=other["id"], resource_code=eq["equipmentNo"], duration_hours=8)
    board = _ok(client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO}))
    assert _entry(board, eq["equipmentNo"])["scheduleHours"] == 8.0
    assert _entry(board, other["equipmentNo"])["scheduleHours"] == 0.0


def test_match_by_name_when_no_code(client, admin_headers, db):
    eq = _mk_equipment(client, admin_headers)
    _mk_schedule(db, resource_id=None, resource_code="", resource_name=eq["name"], duration_hours=7)
    board = _ok(client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO}))
    assert _entry(board, eq["equipmentNo"])["scheduleHours"] == 7.0


def test_match_by_id_only_without_code(client, admin_headers, db):
    eq = _mk_equipment(client, admin_headers)
    _mk_schedule(db, resource_id=eq["id"], resource_code="", resource_name="", duration_hours=6)
    board = _ok(client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO}))
    assert _entry(board, eq["equipmentNo"])["scheduleHours"] == 6.0


def test_unknown_code_is_not_guessed_by_id(client, admin_headers, db):
    """给了编号但台账查不到 → 「未登记设备」，**不按 id 猜**。"""
    eq = _mk_equipment(client, admin_headers)
    code = f"NOT-IN-LEDGER-{UUID}"
    _mk_schedule(db, resource_id=eq["id"], resource_code=code, duration_hours=5)

    board = _ok(client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO}))
    # 真实设备不能被这条排程污染
    assert _entry(board, eq["equipmentNo"])["scheduleHours"] == 0.0
    pseudo = _entry(board, code)
    assert pseudo is not None, "未登记设备没有独立条目"
    assert pseudo["equipmentId"] is None
    assert pseudo["scheduleHours"] == 5.0


# ---------------- 降级 ----------------


class _MissingBase(DeclarativeBase):
    pass


class _MissingEquipment(_MissingBase):
    """指向一张**不存在**的表 —— 模拟 `ast_equipment` 尚未建。"""

    __tablename__ = f"ast_equipment_missing_{UUID}"

    id = Column(BigInteger, primary_key=True)
    equipment_no = Column(String(32))
    name = Column(String(128))
    category = Column(String(32))
    workshop = Column(String(64))
    status = Column(String(16))
    run_hours = Column(Numeric(10, 2))
    deleted = Column(Integer)


def test_degrades_when_equipment_table_missing(client, admin_headers, db, monkeypatch):
    """SAVEPOINT 降级：台账表查询失败 → 按「无台账数据」处理，接口不 500。"""
    monkeypatch.setattr(cap, "_equipment_model", lambda: _MissingEquipment)

    code = f"DEGRADE-{UUID}"
    _mk_schedule(db, resource_id=987654, resource_code=code, resource_name="降级设备", duration_hours=3)

    resp = client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO})
    assert resp.status_code == 200, resp.text
    board = _ok(resp)
    e = _entry(board, code)
    assert e is not None
    assert e["equipmentId"] is None
    assert e["scheduleHours"] == 3.0
    # 无台账 → 可用工时按 24h/天
    assert e["availableHours"] == 24.0


def test_degrades_when_no_equipment_model(client, admin_headers, monkeypatch):
    monkeypatch.setattr(cap, "_equipment_model", lambda: None)
    resp = client.get(f"{BASE}/capacity/board", headers=admin_headers, params={"from": FROM, "to": TO})
    assert resp.status_code == 200, resp.text
    assert _ok(resp)["summary"]["equipmentTotal"] >= 0


# ---------------- 过滤 ----------------


def test_workshop_and_category_filter(client, admin_headers, db):
    eq = _mk_equipment(client, admin_headers, workshop=f"过滤车间_{UUID}", category="cfd")
    _mk_schedule(db, resource_id=eq["id"], resource_code=eq["equipmentNo"], duration_hours=2)

    board = _ok(
        client.get(
            f"{BASE}/capacity/board",
            headers=admin_headers,
            params={"from": FROM, "to": TO, "workshop": f"过滤车间_{UUID}"},
        )
    )
    assert _entry(board, eq["equipmentNo"]) is not None
    assert all(e["workshop"] == f"过滤车间_{UUID}" for e in board["equipment"])

    board = _ok(
        client.get(
            f"{BASE}/capacity/board",
            headers=admin_headers,
            params={"from": FROM, "to": TO, "category": "wind_tunnel"},
        )
    )
    assert _entry(board, eq["equipmentNo"]) is None


# ---------------- 单设备下钻 ----------------


def test_capacity_equipment_drilldown(client, admin_headers, db):
    eq = _mk_equipment(client, admin_headers)
    _mk_schedule(db, resource_id=eq["id"], resource_code=eq["equipmentNo"], duration_hours=4, status="published")
    _mk_schedule(
        db,
        resource_id=eq["id"],
        resource_code=eq["equipmentNo"],
        duration_hours=9,
        status="conflict",
        conflict_reason="时段重叠",
    )

    data = _ok(
        client.get(
            f"{BASE}/capacity/equipment/{eq['id']}",
            headers=admin_headers,
            params={"from": FROM, "to": TO},
        )
    )
    assert data["equipment"]["equipmentId"] == eq["id"]
    assert len(data["schedules"]) == 2
    statuses = {s["status"] for s in data["schedules"]}
    assert statuses == {"published", "conflict"}
    # 每日利用率曲线：conflict 只计冲突数、不占工时
    assert len(data["metrics"]) == 1
    m = data["metrics"][0]
    assert m["scheduleHours"] == 4.0
    assert m["scheduleCount"] == 1
    assert m["conflictCount"] == 1
    assert m["availableHours"] == 24.0


def test_capacity_equipment_not_found(client, admin_headers):
    r = client.get(f"{BASE}/capacity/equipment/99999999", headers=admin_headers, params={"from": FROM, "to": TO})
    assert _code(r) != 0


def test_capacity_requires_login(client):
    assert client.get(f"{BASE}/capacity/board").status_code == 401


def test_equipment_model_is_equipment(client, admin_headers):
    """守卫：`_equipment_model()` 必须真的解析到 `ast_equipment`（否则降级分支会被误当成常态）。"""
    assert cap._equipment_model() is Equipment
