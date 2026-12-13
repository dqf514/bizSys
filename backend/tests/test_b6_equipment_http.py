"""B6 设备台账 / 能耗 / 预警 HTTP 层测试 —— 14 个端点此前零覆盖。

覆盖 CLAUDE.md 明写的行为：
- `POST /asset/equipment-alerts/scan` **幂等**：同设备同规则已有未关闭预警则跳过；**跳过已报废设备**；
- 窗口内无采集数据时**不判定**利用率与能耗（避免误报）；
- 能耗异常需 ≥ `ENERGY_MIN_SAMPLE_DAYS` 天样本；利用率阈值 = 8h/天 × 30 天 × 30%；
- 预警状态机 `open → processing → closed`，已关闭不能重复处理；
- 设备删除走回收站软删，且 `equipment_no` 改名让位（`#del{id}`）—— 否则同名重建撞物理唯一索引；
- `/counts` 这类静态路径必须注册在 `/{id}` 之前（否则 422）。
"""

import uuid
from datetime import date, timedelta

UUID = uuid.uuid4().hex[:8]
BASE = "/api/v1/asset"
TODAY = date.today()


def _ok(resp):
    body = resp.json()
    assert body["code"] == 0, body
    return body["data"]


def _code(resp):
    return resp.json()["code"]


def _mk_equipment(client, headers, **over):
    body = {
        "equipmentNo": f"EQ{UUID}{uuid.uuid4().hex[:4]}",
        "name": f"E2E 设备_{UUID}",
        "category": "wind_tunnel",
        "status": "idle",
        "workshop": "一号车间",
    }
    body.update(over)
    return _ok(client.post(f"{BASE}/equipments", headers=headers, json=body))


# ---------------- 设备台账 ----------------


def test_equipment_crud(client, admin_headers):
    e = _mk_equipment(client, admin_headers)
    assert e["categoryText"] == "风洞"
    assert e["statusText"] == "闲置"
    assert e["runHours"] == 0

    detail = _ok(client.get(f"{BASE}/equipments/{e['id']}", headers=admin_headers))
    assert detail["id"] == e["id"]
    assert detail["metrics"] == []
    assert detail["alerts"] == []

    upd = _ok(
        client.put(
            f"{BASE}/equipments/{e['id']}",
            headers=admin_headers,
            json={
                "equipmentNo": e["equipmentNo"],
                "name": f"改名_{UUID}",
                "category": "cfd",
                "status": "running",
                "version": e["version"],
            },
        )
    )
    assert upd["name"] == f"改名_{UUID}"
    assert upd["categoryText"] == "CFD 计算"
    assert upd["statusText"] == "运行中"
    # 每次更新乐观锁版本 +1
    assert upd["version"] == (e["version"] or 0) + 1


def test_equipment_optimistic_lock(client, admin_headers):
    e = _mk_equipment(client, admin_headers)
    stale = (e["version"] or 0) + 99
    r = client.put(
        f"{BASE}/equipments/{e['id']}",
        headers=admin_headers,
        json={"equipmentNo": e["equipmentNo"], "name": "并发改", "version": stale},
    )
    assert _code(r) != 0, "乐观锁没生效"


def test_equipment_no_duplicate(client, admin_headers):
    e = _mk_equipment(client, admin_headers)
    r = client.post(
        f"{BASE}/equipments",
        headers=admin_headers,
        json={"equipmentNo": e["equipmentNo"], "name": "重复编号"},
    )
    assert _code(r) != 0


def test_equipment_delete_frees_number(client, admin_headers):
    """软删后 equipment_no 改名让位，同名可重建（否则撞物理唯一索引）。"""
    no = f"EQ{UUID}del"
    e = _mk_equipment(client, admin_headers, equipmentNo=no)
    _ok(client.delete(f"{BASE}/equipments/{e['id']}", headers=admin_headers))
    assert _code(client.get(f"{BASE}/equipments/{e['id']}", headers=admin_headers)) != 0

    again = _mk_equipment(client, admin_headers, equipmentNo=no)
    assert again["equipmentNo"] == no


def test_equipment_counts_registered_before_id(client, admin_headers):
    counts = _ok(client.get(f"{BASE}/equipments/counts", headers=admin_headers))
    assert set(counts) >= {"idle", "running", "maintenance", "fault", "scrapped", "all"}
    assert counts["all"] == sum(v for k, v in counts.items() if k != "all")


def test_equipment_list_filters(client, admin_headers):
    _mk_equipment(client, admin_headers, name=f"检索设备_{UUID}", status="running")
    data = _ok(client.get(f"{BASE}/equipments", headers=admin_headers, params={"q": f"检索设备_{UUID}"}))
    assert data["total"] >= 1
    data = _ok(client.get(f"{BASE}/equipments", headers=admin_headers, params={"status": "running"}))
    assert all(it["status"] == "running" for it in data["items"])


def test_equipment_not_found(client, admin_headers):
    assert _code(client.get(f"{BASE}/equipments/99999999", headers=admin_headers)) != 0


# ---------------- 能耗 / 运行数据 ----------------


def test_metric_create_accumulates_run_hours(client, admin_headers):
    e = _mk_equipment(client, admin_headers)
    _ok(
        client.post(
            f"{BASE}/equipment-metrics",
            headers=admin_headers,
            json={"equipmentId": e["id"], "runHours": 3.5, "energy": 120, "shift": "day"},
        )
    )
    _ok(
        client.post(
            f"{BASE}/equipment-metrics",
            headers=admin_headers,
            json={"equipmentId": e["id"], "runHours": 2.5, "energy": 80, "shift": "night"},
        )
    )
    detail = _ok(client.get(f"{BASE}/equipments/{e['id']}", headers=admin_headers))
    assert detail["runHours"] == 6.0, "累计运行工时没累加"
    assert len(detail["metrics"]) == 2

    data = _ok(
        client.get(
            f"{BASE}/equipment-metrics",
            headers=admin_headers,
            params={"filters[equipment_id]": e["id"]},
        )
    )
    assert data["total"] == 2


def test_metric_requires_existing_equipment(client, admin_headers):
    r = client.post(
        f"{BASE}/equipment-metrics",
        headers=admin_headers,
        json={"equipmentId": 99999999, "runHours": 1},
    )
    assert _code(r) != 0


# ---------------- 预警 ----------------


def test_alert_create_and_handle(client, admin_headers):
    e = _mk_equipment(client, admin_headers)
    a = _ok(
        client.post(
            f"{BASE}/equipment-alerts",
            headers=admin_headers,
            json={"equipmentId": e["id"], "ruleType": "fault", "level": "critical", "content": "风机异响"},
        )
    )
    assert a["status"] == "open"
    assert a["levelText"] == "严重"
    assert a["ruleTypeText"] == "设备故障"

    d = _ok(
        client.post(
            f"{BASE}/equipment-alerts/{a['id']}/handle",
            headers=admin_headers,
            json={"status": "processing", "handleResult": "已停机"},
        )
    )
    assert d["status"] == "processing"
    assert d["handlerName"]

    d = _ok(
        client.post(
            f"{BASE}/equipment-alerts/{a['id']}/handle",
            headers=admin_headers,
            json={"status": "closed", "handleResult": "已修复"},
        )
    )
    assert d["status"] == "closed"

    # 已关闭不能重复处理
    r = client.post(
        f"{BASE}/equipment-alerts/{a['id']}/handle",
        headers=admin_headers,
        json={"status": "processing"},
    )
    assert _code(r) != 0


def test_alert_handle_rejects_bad_status(client, admin_headers):
    e = _mk_equipment(client, admin_headers)
    a = _ok(
        client.post(
            f"{BASE}/equipment-alerts",
            headers=admin_headers,
            json={"equipmentId": e["id"], "ruleType": "fault"},
        )
    )
    r = client.post(f"{BASE}/equipment-alerts/{a['id']}/handle", headers=admin_headers, json={"status": "open"})
    assert _code(r) != 0, "非法状态被接受了"


def test_alert_counts(client, admin_headers):
    counts = _ok(client.get(f"{BASE}/equipment-alerts/counts", headers=admin_headers))
    assert set(counts) >= {"open", "processing", "closed", "all"}


def test_scan_is_idempotent(client, admin_headers):
    """保养逾期规则：第二次扫描必须 created=0（幂等）。"""
    overdue = (TODAY - timedelta(days=10)).isoformat()
    _mk_equipment(client, admin_headers, nextMaintainDate=overdue, status="running")

    first = _ok(client.post(f"{BASE}/equipment-alerts/scan", headers=admin_headers))
    assert first["created"] >= 1
    rules = {it["ruleType"] for it in first["items"]}
    assert "maintain_overdue" in rules

    second = _ok(client.post(f"{BASE}/equipment-alerts/scan", headers=admin_headers))
    assert second["created"] == 0, f"扫描不幂等：第二次又建了 {second['created']} 条"
    assert second["skipped"] >= 1


def test_scan_skips_scrapped_equipment(client, admin_headers):
    overdue = (TODAY - timedelta(days=10)).isoformat()
    _mk_equipment(client, admin_headers, nextMaintainDate=overdue, status="scrapped", name=f"报废_{UUID}")
    before = _ok(client.get(f"{BASE}/equipment-alerts/counts", headers=admin_headers))["all"]
    _ok(client.post(f"{BASE}/equipment-alerts/scan", headers=admin_headers))
    after = _ok(client.get(f"{BASE}/equipment-alerts/counts", headers=admin_headers))["all"]
    # 报废设备不产生任何预警（可能与其它用例的设备叠加，只断言没有新增 maintain_overdue）
    alerts = _ok(client.get(f"{BASE}/equipment-alerts", headers=admin_headers, params={"q": f"报废_{UUID}"}))
    assert alerts["total"] == 0, "已报废设备产生了预警"
    assert after >= before


def test_scan_ignores_utilization_without_metrics(client, admin_headers):
    """窗口内没有任何采集数据 → 不判定利用率与能耗（避免误报）。"""
    _mk_equipment(client, admin_headers, status="running", name=f"无采集_{UUID}")
    _ok(client.post(f"{BASE}/equipment-alerts/scan", headers=admin_headers))
    alerts = _ok(client.get(f"{BASE}/equipment-alerts", headers=admin_headers, params={"q": f"无采集_{UUID}"}))
    assert alerts["total"] == 0, "无采集数据却报了利用率/能耗预警"


def test_scan_low_utilization_and_energy_abnormal(client, admin_headers):
    """有采集数据时：运行工时低于阈值 → low_utilization；某日能耗 > 均值×1.5 → energy_abnormal。"""
    e = _mk_equipment(client, admin_headers, status="running", name=f"低利用_{UUID}")
    # 4 天样本（≥ ENERGY_MIN_SAMPLE_DAYS=3），其中一天能耗明显偏高
    for i, energy in enumerate((10.0, 10.0, 10.0, 100.0)):
        _ok(
            client.post(
                f"{BASE}/equipment-metrics",
                headers=admin_headers,
                json={
                    "equipmentId": e["id"],
                    "statDate": (TODAY - timedelta(days=i)).isoformat(),
                    "runHours": 1.0,  # 4h ≪ 阈值 72h
                    "energy": energy,
                },
            )
        )
    data = _ok(client.post(f"{BASE}/equipment-alerts/scan", headers=admin_headers))
    mine = [it for it in data["items"] if it["equipmentId"] == e["id"]]
    rules = {it["ruleType"] for it in mine}
    assert "low_utilization" in rules, rules
    assert "energy_abnormal" in rules, rules


# ---------------- 看板 ----------------


def test_equipment_board(client, admin_headers):
    board = _ok(client.get(f"{BASE}/equipment-board", headers=admin_headers))
    for key in (
        "from",
        "to",
        "totalEquipments",
        "statusDist",
        "categoryDist",
        "energyTrend",
        "totalEnergy",
        "topEnergy",
        "alertLevelDist",
        "maintainOverdueCount",
    ):
        assert key in board, f"看板缺字段 {key}"
    assert board["totalEquipments"] == sum(x["count"] for x in board["statusDist"])


def test_equipment_board_bad_date(client, admin_headers):
    r = client.get(f"{BASE}/equipment-board", headers=admin_headers, params={"from": "not-a-date"})
    assert _code(r) != 0


def test_equipment_requires_login(client):
    assert client.get(f"{BASE}/equipments").status_code == 401
