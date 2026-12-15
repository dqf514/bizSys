"""模型中心·项目中心（0.51.0）：工作台概览 + 运营看板 + WBS 语义扩列。

覆盖：

- 工作台概览：闭环状态计数 / 当前工序 / 今日进度 / 里程碑（暂用 WBS 行的 milestone 标志）；
- 运营看板：在管项目 / 逾期工序 / 待接收工序 / 负责人负荷（**工序视角**）；
- 合同信息只读引用（`ctr_contract`），项目表不双写；
- 手工 WBS 行可以填 `wbsCode` / `phase` / `isCritical`（模板行之外也能标关键路径）。
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from app.core.db import SessionLocal
from app.modules.auth.models import User

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/project"
TODAY = date.today()
D = lambda offset: (TODAY + timedelta(days=offset)).strftime("%Y-%m-%d")  # noqa: E731


def _mk_project(client, headers) -> dict:
    r = client.post(
        f"{BASE}/projects",
        headers=headers,
        json={"name": f"项目中心用例_{SUF}", "startDate": D(-10), "endDate": D(30)},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_task(client, headers, pid: int, **extra) -> dict:
    body = {"taskName": f"工序_{SUF}", "seq": 1, "startDate": D(-5), "endDate": D(5)}
    body.update(extra)
    r = client.post(f"{BASE}/projects/{pid}/tasks", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _admin_id() -> int:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == "admin").one()
        return int(user.id)
    finally:
        db.close()


def _user_id_name(username: str) -> tuple[int, str]:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).one()
        return int(user.id), user.name or user.username
    finally:
        db.close()


def test_workspace_overview(client, admin_headers):
    pid = _mk_project(client, admin_headers)["id"]
    _mk_task(client, admin_headers, pid, taskName="已完成工序", seq=1, status="done", progress=100)
    _mk_task(client, admin_headers, pid, taskName="当前工序", seq=2, wbsCode="0200", isCritical=1)
    _mk_task(
        client,
        admin_headers,
        pid,
        taskName="里程碑工序",
        seq=3,
        milestone=1,
        endDate=D(-2),
    )

    r = client.get(f"{BASE}/center/workspace/{pid}", headers=admin_headers).json()
    assert r["code"] == 0, r
    data = r["data"]

    assert data["projectNo"]
    assert data["summary"]["wbsCount"] == 3
    assert data["summary"]["milestoneCount"] == 1
    assert data["summary"]["milestoneDelayed"] == 1  # 计划完成日已过且未完工
    assert data["summary"]["criticalCount"] == 1
    # 当前工序 = 按序号第一条未完工
    assert data["currentWbs"]["name"] == "当前工序"
    assert data["currentWbs"]["wbsCode"] == "0200"
    # 今日进度：没人报过 → 全部未更新
    assert data["progress"]["total"] == 2
    assert data["progress"]["notUpdatedToday"] == 2
    assert data["contract"] is None  # 没关联合同就是 None，不编造


def test_board_is_process_centric(client, admin_headers):
    admin_id = _admin_id()
    mgr_id, mgr_name = _user_id_name("manager1")
    pid = _mk_project(client, admin_headers)["id"]
    _mk_task(
        client,
        admin_headers,
        pid,
        taskName="待接收工序",
        seq=1,
        ownerId=admin_id,
        status="pending",
        endDate=D(3),
    )
    _mk_task(
        client,
        admin_headers,
        pid,
        taskName="逾期工序",
        seq=2,
        ownerId=mgr_id,
        status="doing",
        endDate=D(-4),
    )

    r = client.get(f"{BASE}/center/board", headers=admin_headers).json()
    assert r["code"] == 0, r
    data = r["data"]

    assert data["kpi"]["total"] >= 1
    mine = [p for p in data["projects"] if p["id"] == pid]
    assert mine, data["projects"]
    row = mine[0]
    assert row["alerts"]["overdueWbs"] >= 1
    assert row["alerts"]["pendingAccept"] >= 1

    assert any(x["projectId"] == pid and x["name"] == "待接收工序" for x in data["pendingAccept"])
    overdue = [x for x in data["overdueWbs"] if x["projectId"] == pid]
    assert overdue and overdue[0]["overdueDays"] >= 4

    owners = {o["ownerName"]: o for o in data["owners"]}
    assert mgr_name in owners
    assert owners[mgr_name]["overdueWbs"] >= 1


def test_wbs_semantics_on_manual_rows(client, admin_headers):
    pid = _mk_project(client, admin_headers)["id"]
    _mk_task(client, admin_headers, pid, taskName="手工关键工序", wbsCode="0300", phase="process", isCritical=1)

    r = client.get(f"{BASE}/projects/{pid}/tasks", headers=admin_headers).json()
    assert r["code"] == 0, r
    item = r["data"]["items"][0]
    assert item["wbsCode"] == "0300"
    assert item["phase"] == "process"
    assert item["isCritical"] is True


def test_project_out_carries_model_center_columns(client, admin_headers):
    project = _mk_project(client, admin_headers)
    r = client.get(f"{BASE}/projects/{project['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    data = r["data"]
    # 模型中心扩列（0.34.0 建表，0.51.0 起出参下发）
    for key in ("secrecyLevel", "projectType", "budgetManHour", "budgetCncHour", "currentRevision"):
        assert key in data, key
