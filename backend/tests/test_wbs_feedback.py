"""WBS 反馈整改（0.55.0）：负责人账号联动 / 工时日报 / 里程碑完成状态 / 更新履历。"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from app.core import response as R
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
        json={"name": f"WBS反馈用例_{SUF}", "startDate": D(-10), "endDate": D(30)},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _user(username: str) -> tuple[int, str]:
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.username == username).one()
        return int(u.id), u.name or u.username
    finally:
        db.close()


def _mk_task(client, headers, pid: int, **extra) -> dict:
    body = {"taskName": f"工序_{SUF}", "seq": 1, "startDate": D(-5), "endDate": D(5), "wbsCode": "0100"}
    body.update(extra)
    r = client.post(f"{BASE}/projects/{pid}/tasks", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _task_by_code(client, headers, pid: int, code: str) -> dict:
    r = client.get(f"{BASE}/projects/{pid}/tasks", headers=headers).json()
    assert r["code"] == 0, r
    return next(i for i in r["data"]["items"] if i["wbsCode"] == code)


def test_owner_must_be_system_user_and_changes_are_logged(client, admin_headers):
    admin_id, _ = _user("admin")
    mgr_id, mgr_name = _user("manager1")
    pid = _mk_project(client, admin_headers)["id"]

    # 手工填写不存在的负责人姓名 → 99126
    r = client.post(
        f"{BASE}/projects/{pid}/tasks",
        headers=admin_headers,
        json={"taskName": "坏负责人", "seq": 1, "ownerName": "不存在的人"},
    ).json()
    assert r["code"] == R.PROJECT_TASK_OWNER_INVALID, r

    _mk_task(client, admin_headers, pid, taskName="负责人变更工序", ownerId=admin_id, seq=1)
    item = _task_by_code(client, admin_headers, pid, "0100")
    assert item["ownerId"] == admin_id

    # 通过 ownerId 改负责人 → ownerName 自动派生 + 写入更新履历
    r = client.put(
        f"{BASE}/project-tasks/{item['id']}",
        headers=admin_headers,
        json={
            "taskName": item["taskName"],
            "seq": item["seq"],
            "ownerId": mgr_id,
            "progress": item["progress"],
            "status": item["status"],
            "milestone": 0,
            "dependsOn": item["dependsOn"],
            "wbsCode": item["wbsCode"],
        },
    ).json()
    assert r["code"] == 0, r
    updated = _task_by_code(client, admin_headers, pid, "0100")
    assert updated["ownerId"] == mgr_id
    assert updated["ownerName"] == mgr_name
    assert updated["lastUpdateAt"] and updated["lastUpdateBy"]

    logs = client.get(f"{BASE}/project-tasks/{item['id']}/change-logs", headers=admin_headers).json()
    assert logs["code"] == 0, logs
    items = logs["data"]["items"]
    assert any("负责人" in x["summary"] and mgr_name in x["summary"] for x in items), items


def test_worklog_auto_stats_suggested_hours_rollback_and_history(client, admin_headers):
    admin_id, admin_name = _user("admin")
    pid = _mk_project(client, admin_headers)["id"]

    # 手工新增（插入）两道工序
    _mk_task(
        client, admin_headers, pid, taskName="前置工序", wbsCode="0100", seq=1, ownerId=admin_id
    )
    _mk_task(
        client, admin_headers, pid, taskName="后续工序", wbsCode="0200", seq=2, ownerId=admin_id
    )
    t1 = _task_by_code(client, admin_headers, pid, "0100")
    t2 = _task_by_code(client, admin_headers, pid, "0200")

    # 1) 接收 + 提交（工时 3h / 1h）
    assert client.post(f"{BASE}/project-tasks/{t1['id']}/accept", headers=admin_headers).json()["code"] == 0
    r = client.post(
        f"{BASE}/project-tasks/{t1['id']}/submit",
        headers=admin_headers,
        json={"manHours": 3, "cncHours": 1, "note": "第一道完成", "workDate": D(0)},
    ).json()
    assert r["code"] == 0, r

    # 2) 工时日报自动统计（第一道已完工）
    ws = client.get(f"{BASE}/center/workspace/{pid}", headers=admin_headers).json()
    assert ws["code"] == 0, ws
    worklogs = {w["wbsCode"]: w for w in ws["data"]["worklogs"]}
    assert set(worklogs) == {"0100", "0200"}
    w1 = worklogs["0100"]
    assert w1["actualStart"] and w1["actualEnd"], w1
    assert w1["manHours"] == 3.0 and w1["cncHours"] == 1.0 and w1["totalHours"] == 4.0
    assert w1["submitterName"] == admin_name
    assert w1["inserted"] is True

    # 3) 第二道接收并提交，再回退（覆盖退回场景）
    assert client.post(f"{BASE}/project-tasks/{t2['id']}/accept", headers=admin_headers).json()["code"] == 0
    r = client.post(
        f"{BASE}/project-tasks/{t2['id']}/submit",
        headers=admin_headers,
        json={"manHours": 2, "cncHours": 0, "note": "第二道完成", "workDate": D(0)},
    ).json()
    assert r["code"] == 0, r
    r = client.post(
        f"{BASE}/project-tasks/{t2['id']}/rollback",
        headers=admin_headers,
        json={"reason": "发现尺寸偏差"},
    ).json()
    assert r["code"] == 0, r
    ws = client.get(f"{BASE}/center/workspace/{pid}", headers=admin_headers).json()
    worklogs = {w["wbsCode"]: w for w in ws["data"]["worklogs"]}
    assert worklogs["0200"]["rollbackCount"] == 1
    # 回退会把上一道工序重置为进行中（进度归零）
    assert worklogs["0100"]["status"] == "doing"

    # 4) 修改建议工时（0.55.0）
    r = client.put(
        f"{BASE}/project-tasks/{t1['id']}/suggested-hours",
        headers=admin_headers,
        json={"suggestedManHours": 6, "suggestedCncHours": 2},
    ).json()
    assert r["code"] == 0, r
    ws = client.get(f"{BASE}/center/workspace/{pid}", headers=admin_headers).json()
    w1 = next(w for w in ws["data"]["worklogs"] if w["wbsCode"] == "0100")
    assert w1["suggestedManHours"] == 6.0 and w1["suggestedCncHours"] == 2.0

    # 5) 更新履历：含接收 / 进度 / 提交 / 建议工时 / 回退
    logs = client.get(f"{BASE}/project-tasks/{t1['id']}/change-logs", headers=admin_headers).json()
    actions = {x["action"] for x in logs["data"]["items"]}
    assert {"create", "accept", "submit", "suggested_hours"}.issubset(actions), actions
    logs2 = client.get(f"{BASE}/project-tasks/{t2['id']}/change-logs", headers=admin_headers).json()
    assert any(x["action"] == "rollback" and "尺寸偏差" in x["summary"] for x in logs2["data"]["items"])


def test_milestone_actual_date_owner_and_completion_status(client, admin_headers):
    admin_id, admin_name = _user("admin")
    pid = _mk_project(client, admin_headers)["id"]
    _mk_task(
        client,
        admin_headers,
        pid,
        taskName="超前里程碑",
        wbsCode="0100",
        seq=1,
        milestone=1,
        ownerId=admin_id,
        endDate=D(5),
    )
    _mk_task(
        client,
        admin_headers,
        pid,
        taskName="延期里程碑",
        wbsCode="0200",
        seq=2,
        milestone=1,
        endDate=D(-2),
    )
    early = _task_by_code(client, admin_headers, pid, "0100")
    # 提前完成：实际完成日早于计划完成日
    r = client.post(
        f"{BASE}/project-tasks/{early['id']}/progress",
        headers=admin_headers,
        json={"progress": 100, "actualDate": D(-1)},
    ).json()
    assert r["code"] == 0, r

    ws = client.get(f"{BASE}/center/workspace/{pid}", headers=admin_headers).json()
    assert ws["code"] == 0, ws
    ms = {m["wbsCode"]: m for m in ws["data"]["milestones"]}
    assert ms["0100"]["ownerName"] == admin_name
    assert ms["0100"]["actualDate"] == D(-1)
    assert ms["0100"]["completionStatus"] == "ahead"
    assert ms["0200"]["completionStatus"] == "delayed"
