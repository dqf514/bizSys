"""安全巡检域（B8）HTTP 层测试 —— 22 个端点此前零覆盖。

覆盖 CLAUDE.md 明写的行为：
- 巡检记录**提交时按异常项自动生成隐患**（`POST /inspections/{id}/submit` 返回 `{record, hazards:[id]}`）；
- 状态机：`draft → submit → submitted → close（关联隐患全关闭）→ closed`；
  `open → rectify → rectifying → rectify → verified → verify(pass) → closed`（verify 不通过退回 `rectifying`）；
- P1-45②：建单**不得**从入参取状态（不能直接建 submitted / closed 巡检记录或 closed 隐患）；
  编辑接口**不得**改状态；`verify` 必须先 `verified`；
- 单号 `JH` / `XJ` / `YH`（`NUMBER_RULES` 已登记），软删编号**不可复用**；
- `/counts` 这类静态路径必须注册在 `/{id}` 之前（否则 422）。
"""

import uuid

UUID = uuid.uuid4().hex[:8]
BASE = "/api/v1/safety"


def _ok(resp):
    body = resp.json()
    assert body["code"] == 0, body
    return body["data"]


def _code(resp):
    return resp.json()["code"]


def _mk_plan(client, headers, **over):
    body = {
        "name": f"E2E 巡检计划_{UUID}",
        "planType": "daily",
        "targetArea": f"车间A_{UUID}",
        "checkItems": ["消防设施", "配电箱", "通道畅通"],
        "cycleDays": 7,
        "ownerName": "安保员",
        "status": "active",
    }
    body.update(over)
    return _ok(client.post(f"{BASE}/plans", headers=headers, json=body))


def _mk_inspection(client, headers, plan_id=None, items=None, **over):
    body = {
        "planId": plan_id,
        "area": f"车间A_{UUID}",
        "inspectorName": "安保员",
        "itemsJson": items if items is not None else [],
    }
    body.update(over)
    return _ok(client.post(f"{BASE}/inspections", headers=headers, json=body))


def _mk_hazard(client, headers, **over):
    body = {"description": f"E2E 隐患_{UUID}", "level": "high", "source": "manual"}
    body.update(over)
    return _ok(client.post(f"{BASE}/hazards", headers=headers, json=body))


# ---------------- 巡检计划 ----------------


def test_plan_crud_and_auto_number(client, admin_headers):
    plan = _mk_plan(client, admin_headers)
    # 编号由后端取号：NUMBER_RULES 里 safety_plan 前缀 JH
    assert plan["planNo"].startswith("JH"), plan
    assert plan["checkItems"] == ["消防设施", "配电箱", "通道畅通"]
    assert plan["planTypeText"] == "每日"
    assert plan["statusText"] == "执行中"

    got = _ok(client.get(f"{BASE}/plans/{plan['id']}", headers=admin_headers))
    assert got["id"] == plan["id"]

    upd = _ok(
        client.put(
            f"{BASE}/plans/{plan['id']}",
            headers=admin_headers,
            json={"name": f"改名_{UUID}", "planType": "weekly", "status": "paused", "cycleDays": 14},
        )
    )
    assert upd["name"] == f"改名_{UUID}"
    assert upd["status"] == "paused"
    assert upd["planTypeText"] == "每周"

    # 删除走回收站软删
    assert _ok(client.delete(f"{BASE}/plans/{plan['id']}", headers=admin_headers))["id"] == plan["id"]
    assert _code(client.get(f"{BASE}/plans/{plan['id']}", headers=admin_headers)) != 0


def test_plan_number_not_injectable(client, admin_headers):
    """0.60.0：编号一律后端自动发放 —— 客户端传的 planNo 被忽略，更新亦不可改号。"""
    fake = f"JH{UUID}"
    plan = _mk_plan(client, admin_headers, planNo=fake)
    assert plan["planNo"].startswith("JH")
    assert plan["planNo"] != fake, "客户端注入的编号不应生效"

    upd = _ok(
        client.put(
            f"{BASE}/plans/{plan['id']}",
            headers=admin_headers,
            json={"name": f"改名_{UUID}", "planNo": f"JH{UUID}x"},
        )
    )
    assert upd["planNo"] == plan["planNo"], "更新不应改号"
    _ok(client.delete(f"{BASE}/plans/{plan['id']}", headers=admin_headers))


def test_plan_number_not_reused_after_soft_delete(client, admin_headers):
    """自动发号在软删后不复用旧号（号池计数器不回退）—— 回收站恢复不会撞唯一键。"""
    p1 = _mk_plan(client, admin_headers)
    _ok(client.delete(f"{BASE}/plans/{p1['id']}", headers=admin_headers))
    p2 = _mk_plan(client, admin_headers)
    assert p2["planNo"] != p1["planNo"], "软删后编号被复用了"
    _ok(client.delete(f"{BASE}/plans/{p2['id']}", headers=admin_headers))


def test_plan_list_filters_and_counts(client, admin_headers):
    _mk_plan(client, admin_headers, name=f"检索目标_{UUID}", targetArea=f"检索区_{UUID}")
    _mk_plan(client, admin_headers, name=f"干扰项_{UUID}", targetArea="别处", status="paused")

    # q 关键词
    data = _ok(client.get(f"{BASE}/plans", headers=admin_headers, params={"q": f"检索目标_{UUID}"}))
    assert data["total"] >= 1
    assert all(f"检索目标_{UUID}" in it["name"] for it in data["items"])

    # status 过滤
    data = _ok(client.get(f"{BASE}/plans", headers=admin_headers, params={"status": "paused"}))
    assert all(it["status"] == "paused" for it in data["items"])

    # 服务端排序白名单
    data = _ok(client.get(f"{BASE}/plans", headers=admin_headers, params={"sort": "plan_no:asc"}))
    nos = [it["planNo"] for it in data["items"]]
    assert nos == sorted(nos)

    # /counts 必须在 /{pid} 之前注册，否则 counts 会被当路径参数 → 422
    counts = _ok(client.get(f"{BASE}/plans/counts", headers=admin_headers))
    assert "all" in counts
    assert set(counts) >= {"active", "paused", "finished", "all"}
    assert counts["all"] == sum(v for k, v in counts.items() if k != "all")


def test_plan_not_found(client, admin_headers):
    assert _code(client.get(f"{BASE}/plans/99999999", headers=admin_headers)) != 0


# ---------------- 巡检记录 ----------------


def test_inspection_status_never_from_input(client, admin_headers):
    """P1-45②：建单不得直接 submitted / closed（否则跳过 submit，异常项不生成隐患）。"""
    rec = _mk_inspection(
        client,
        admin_headers,
        items=[{"item": "消防设施", "result": "abnormal", "note": "灭火器过期"}],
        status="closed",
    )
    assert rec["status"] == "draft", "状态从入参泄漏了"
    assert rec["recordNo"].startswith("XJ")


def test_inspection_result_recalculated_from_items(client, admin_headers):
    rec = _mk_inspection(
        client,
        admin_headers,
        items=[
            {"item": "消防设施", "result": "abnormal", "note": "灭火器过期"},
            {"item": "配电箱", "result": "normal"},
        ],
        result="normal",  # 入参说正常，逐项有异常 → 服务端重算
        abnormalCount=0,
    )
    assert rec["result"] == "abnormal"
    assert rec["abnormalCount"] == 1
    assert rec["resultText"] == "异常"


def test_inspection_submit_generates_hazards(client, admin_headers):
    plan = _mk_plan(client, admin_headers)
    rec = _mk_inspection(
        client,
        admin_headers,
        plan_id=plan["id"],
        items=[
            {"item": "消防设施", "result": "abnormal", "note": "灭火器过期"},
            {"item": "配电箱", "result": "normal"},
            {"item": "通道畅通", "result": "abnormal", "note": "堆放杂物"},
        ],
    )
    data = _ok(client.post(f"{BASE}/inspections/{rec['id']}/submit", headers=admin_headers))
    assert data["record"]["status"] == "submitted"
    assert len(data["hazards"]) == 2, data

    # 生成的隐患挂在记录下、来源为 inspection、状态 open、默认 7 天整改期限
    detail = _ok(client.get(f"{BASE}/inspections/{rec['id']}", headers=admin_headers))
    assert len(detail["hazards"]) == 2
    for h in detail["hazards"]:
        assert h["inspectionId"] == rec["id"]
        assert h["source"] == "inspection"
        assert h["status"] == "open"
        assert h["hazardNo"].startswith("YH")
        assert h["deadline"]

    # 重复提交被拒
    assert _code(client.post(f"{BASE}/inspections/{rec['id']}/submit", headers=admin_headers)) != 0


def test_inspection_no_hazard_when_all_normal(client, admin_headers):
    rec = _mk_inspection(client, admin_headers, items=[{"item": "配电箱", "result": "normal"}])
    data = _ok(client.post(f"{BASE}/inspections/{rec['id']}/submit", headers=admin_headers))
    assert data["hazards"] == []
    assert data["record"]["result"] == "normal"


def test_inspection_update_delete_only_in_draft(client, admin_headers):
    rec = _mk_inspection(client, admin_headers, items=[{"item": "配电箱", "result": "normal"}])
    # 草稿可改
    upd = _ok(
        client.put(
            f"{BASE}/inspections/{rec['id']}",
            headers=admin_headers,
            json={"area": f"改区域_{UUID}", "itemsJson": [{"item": "配电箱", "result": "normal"}]},
        )
    )
    assert upd["area"] == f"改区域_{UUID}"

    _ok(client.post(f"{BASE}/inspections/{rec['id']}/submit", headers=admin_headers))
    # 已提交不能改 / 不能删
    r = client.put(
        f"{BASE}/inspections/{rec['id']}",
        headers=admin_headers,
        json={"area": "再改", "itemsJson": []},
    )
    assert _code(r) != 0
    assert _code(client.delete(f"{BASE}/inspections/{rec['id']}", headers=admin_headers)) != 0


def test_inspection_close_requires_all_hazards_closed(client, admin_headers):
    rec = _mk_inspection(
        client,
        admin_headers,
        items=[{"item": "消防设施", "result": "abnormal", "note": "灭火器过期"}],
    )
    data = _ok(client.post(f"{BASE}/inspections/{rec['id']}/submit", headers=admin_headers))
    hid = data["hazards"][0]

    # 草稿不能闭环；已提交但隐患未关闭也不能闭环
    assert _code(client.post(f"{BASE}/inspections/{rec['id']}/close", headers=admin_headers)) != 0

    # 走完隐患闭环：open → rectify → rectifying → rectify → verified → verify(pass) → closed
    _ok(client.post(f"{BASE}/hazards/{hid}/rectify", headers=admin_headers, json={"measure": "更换灭火器"}))
    _ok(client.post(f"{BASE}/hazards/{hid}/rectify", headers=admin_headers, json={"measure": "复检合格"}))
    _ok(
        client.post(
            f"{BASE}/hazards/{hid}/verify",
            headers=admin_headers,
            json={"verifyResult": "现场确认", "pass": True},
        )
    )

    closed = _ok(client.post(f"{BASE}/inspections/{rec['id']}/close", headers=admin_headers))
    assert closed["status"] == "closed"
    # 已闭环不能再闭环
    assert _code(client.post(f"{BASE}/inspections/{rec['id']}/close", headers=admin_headers)) != 0


def test_draft_inspection_cannot_close(client, admin_headers):
    rec = _mk_inspection(client, admin_headers)
    assert _code(client.post(f"{BASE}/inspections/{rec['id']}/close", headers=admin_headers)) != 0


def test_inspection_counts_and_list(client, admin_headers):
    _mk_inspection(client, admin_headers, items=[{"item": "配电箱", "result": "normal"}])
    counts = _ok(client.get(f"{BASE}/inspections/counts", headers=admin_headers))
    assert set(counts) >= {"draft", "submitted", "closed", "all"}
    assert counts["all"] == sum(v for k, v in counts.items() if k != "all")

    data = _ok(client.get(f"{BASE}/inspections", headers=admin_headers, params={"q": f"车间A_{UUID}"}))
    assert data["total"] >= 1
    # 列表出参用 items（逐项结果），不是 itemsJson（那是入参别名）
    assert isinstance(data["items"][0]["items"], list)


# ---------------- 隐患 ----------------


def test_hazard_status_never_from_input(client, admin_headers):
    """P1-45②：不能直接建 closed 隐患。"""
    h = _mk_hazard(client, admin_headers, status="closed")
    assert h["status"] == "open"
    assert h["hazardNo"].startswith("YH")
    assert h["levelText"] == "重大"


def test_hazard_update_cannot_change_status(client, admin_headers):
    h = _mk_hazard(client, admin_headers)
    upd = _ok(
        client.put(
            f"{BASE}/hazards/{h['id']}",
            headers=admin_headers,
            json={"description": f"改描述_{UUID}", "level": "critical", "status": "closed"},
        )
    )
    assert upd["status"] == "open", "编辑接口泄漏了状态"
    assert upd["level"] == "critical"


def test_hazard_verify_requires_verified_state(client, admin_headers):
    """P1-45①：open / rectifying 不允许直接验证通过 —— 否则隐患无需整改即可关闭。"""
    h = _mk_hazard(client, admin_headers)
    # open 直接验证 → 拒绝
    r = client.post(f"{BASE}/hazards/{h['id']}/verify", headers=admin_headers, json={"pass": True})
    assert _code(r) != 0

    # open → rectify → rectifying，仍不允许验证
    d = _ok(client.post(f"{BASE}/hazards/{h['id']}/rectify", headers=admin_headers, json={"measure": "整改一次"}))
    assert d["status"] == "rectifying"
    r = client.post(f"{BASE}/hazards/{h['id']}/verify", headers=admin_headers, json={"pass": True})
    assert _code(r) != 0

    # rectifying → rectify → verified
    d = _ok(client.post(f"{BASE}/hazards/{h['id']}/rectify", headers=admin_headers, json={"measure": "整改二次"}))
    assert d["status"] == "verified"


def test_hazard_verify_fail_returns_to_rectifying(client, admin_headers):
    h = _mk_hazard(client, admin_headers)
    _ok(client.post(f"{BASE}/hazards/{h['id']}/rectify", headers=admin_headers, json={"measure": "一次"}))
    _ok(client.post(f"{BASE}/hazards/{h['id']}/rectify", headers=admin_headers, json={"measure": "二次"}))
    d = _ok(
        client.post(
            f"{BASE}/hazards/{h['id']}/verify",
            headers=admin_headers,
            json={"verifyResult": "不合格", "pass": False},
        )
    )
    assert d["status"] == "rectifying"
    assert d["verifyResult"] == "不合格"


def test_hazard_rectify_requires_measure(client, admin_headers):
    h = _mk_hazard(client, admin_headers)
    r = client.post(f"{BASE}/hazards/{h['id']}/rectify", headers=admin_headers, json={"measure": "   "})
    assert _code(r) != 0


def test_closed_hazard_is_frozen(client, admin_headers):
    h = _mk_hazard(client, admin_headers)
    _ok(client.post(f"{BASE}/hazards/{h['id']}/rectify", headers=admin_headers, json={"measure": "一次"}))
    _ok(client.post(f"{BASE}/hazards/{h['id']}/rectify", headers=admin_headers, json={"measure": "二次"}))
    _ok(client.post(f"{BASE}/hazards/{h['id']}/verify", headers=admin_headers, json={"pass": True}))

    # 已关闭：不能再整改 / 再验证 / 再编辑
    assert _code(client.post(f"{BASE}/hazards/{h['id']}/rectify", headers=admin_headers, json={"measure": "x"})) != 0
    assert _code(client.post(f"{BASE}/hazards/{h['id']}/verify", headers=admin_headers, json={"pass": True})) != 0
    assert (
        _code(
            client.put(
                f"{BASE}/hazards/{h['id']}",
                headers=admin_headers,
                json={"description": "再改", "level": "low"},
            )
        )
        != 0
    )


def test_hazard_counts_and_overdue(client, admin_headers):
    _mk_hazard(client, admin_headers, deadline="2000-01-01")
    counts = _ok(client.get(f"{BASE}/hazards/counts", headers=admin_headers))
    assert set(counts) >= {"open", "rectifying", "verified", "closed", "all", "overdue"}
    assert counts["overdue"] >= 1

    data = _ok(client.get(f"{BASE}/hazards", headers=admin_headers, params={"filters[level]": "high"}))
    assert all(it["level"] == "high" for it in data["items"])


def test_hazard_not_found(client, admin_headers):
    assert _code(client.get(f"{BASE}/hazards/99999999", headers=admin_headers)) != 0


# ---------------- 看板 / 权限 ----------------


def test_safety_board(client, admin_headers):
    board = _ok(client.get(f"{BASE}/board", headers=admin_headers))
    for key in (
        "planTotal",
        "planActive",
        "monthInspections",
        "openHazards",
        "overdueHazards",
        "byLevel",
        "byStatus",
        "byArea",
        "overdueTop",
        "completion",
        "monthlyTrend",
    ):
        assert key in board, f"看板缺字段 {key}"
    assert len(board["monthlyTrend"]) == 6


def test_safety_requires_login(client):
    assert client.get(f"{BASE}/plans").status_code == 401
