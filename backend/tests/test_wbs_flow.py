"""WBS 工序流转（0.51.0）：接收 / 提交 / 回退。

口径对齐塑车云脑（UI 一致，底层仍是我们自己的统一底座）：

- 接收：未开始 / 待接收 → 进行中（仅负责人 / 项目经理 / 超管）；
- 提交：仅「进行中」可提交；**前置工序必须全部完成**；**必须填报工时**；→ 完成 + 进度 100；
- 回退：非「未开始」可回退；必须有上一道工序；本行回未开始、上一道回进行中，两边进度归零；必须填原因。
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from app.core import response as R

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/project"
TODAY = date.today()
D = lambda offset: (TODAY + timedelta(days=offset)).strftime("%Y-%m-%d")  # noqa: E731


def _mk_project(client, headers) -> dict:
    r = client.post(
        f"{BASE}/projects",
        headers=headers,
        json={"name": f"工序流转用例_{SUF}", "startDate": D(-10), "endDate": D(30)},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_task(client, headers, pid: int, code: str, **extra) -> dict:
    body = {"taskName": f"工序{code}_{SUF}", "wbsCode": code, "seq": int(code[:2] or 1)}
    body.update(extra)
    r = client.post(f"{BASE}/projects/{pid}/tasks", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return next(i for i in r["data"]["items"] if i["wbsCode"] == code)


def _task_id(client, headers, pid: int, code: str) -> int:
    r = client.get(f"{BASE}/projects/{pid}/tasks", headers=headers).json()
    return next(i["id"] for i in r["data"]["items"] if i["wbsCode"] == code)


def test_accept_moves_to_doing(client, admin_headers):
    pid = _mk_project(client, admin_headers)["id"]
    _mk_task(client, admin_headers, pid, "0100")
    tid = _task_id(client, admin_headers, pid, "0100")

    r = client.post(f"{BASE}/project-tasks/{tid}/accept", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "doing"

    # 已是进行中 → 不能重复接收
    r = client.post(f"{BASE}/project-tasks/{tid}/accept", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_WBS_FLOW_INVALID, r


def test_submit_requires_hours_and_predecessors(client, admin_headers):
    pid = _mk_project(client, admin_headers)["id"]
    _mk_task(client, admin_headers, pid, "0100", dependsOn="")
    _mk_task(client, admin_headers, pid, "0200", dependsOn="0100FS")
    first = _task_id(client, admin_headers, pid, "0100")
    second = _task_id(client, admin_headers, pid, "0200")

    # 先把第二道接收进「进行中」
    r = client.post(f"{BASE}/project-tasks/{second}/accept", headers=admin_headers).json()
    assert r["code"] == 0, r

    # 前置未完成 → 拒绝
    r = client.post(
        f"{BASE}/project-tasks/{second}/submit", headers=admin_headers, json={"manHours": 4, "cncHours": 2}
    ).json()
    assert r["code"] == R.PROJECT_WBS_FLOW_INVALID, r
    assert "前置工序未完成" in r["message"], r

    # 前置完成，但没填工时 → 拒绝
    client.post(f"{BASE}/project-tasks/{first}/accept", headers=admin_headers)
    r = client.post(
        f"{BASE}/project-tasks/{first}/submit", headers=admin_headers, json={"manHours": 0, "cncHours": 0}
    ).json()
    assert r["code"] == R.PROJECT_WBS_FLOW_INVALID, r

    # 正常提交
    r = client.post(
        f"{BASE}/project-tasks/{first}/submit", headers=admin_headers, json={"manHours": 8, "cncHours": 3}
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "done"
    assert r["data"]["actualManHours"] == 8

    # 第二道现在可以提交
    r = client.post(
        f"{BASE}/project-tasks/{second}/submit", headers=admin_headers, json={"manHours": 2, "cncHours": 1}
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["progress"] == 100


def test_rollback_resets_both_rows(client, admin_headers):
    pid = _mk_project(client, admin_headers)["id"]
    _mk_task(client, admin_headers, pid, "0100")
    _mk_task(client, admin_headers, pid, "0200", dependsOn="0100")
    first = _task_id(client, admin_headers, pid, "0100")
    second = _task_id(client, admin_headers, pid, "0200")

    client.post(f"{BASE}/project-tasks/{first}/accept", headers=admin_headers)
    client.post(f"{BASE}/project-tasks/{first}/submit", headers=admin_headers, json={"manHours": 5})
    client.post(f"{BASE}/project-tasks/{second}/accept", headers=admin_headers)

    # 没填原因 → 拒绝
    r = client.post(f"{BASE}/project-tasks/{second}/rollback", headers=admin_headers, json={"reason": " "}).json()
    assert r["code"] == R.PROJECT_WBS_FLOW_INVALID, r

    r = client.post(
        f"{BASE}/project-tasks/{second}/rollback", headers=admin_headers, json={"reason": "返工"}
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "pending"
    assert r["data"]["prev"]["wbsCode"] == "0100"
    assert r["data"]["prev"]["status"] == "doing"

    items = client.get(f"{BASE}/projects/{pid}/tasks", headers=admin_headers).json()["data"]["items"]
    by_code = {i["wbsCode"]: i for i in items}
    assert by_code["0200"]["progress"] == 0
    assert by_code["0100"]["progress"] == 0
    assert by_code["0100"]["status"] == "doing"

    # 首道工序没有上一道 → 不能回退
    r = client.post(
        f"{BASE}/project-tasks/{first}/rollback", headers=admin_headers, json={"reason": "再改"}
    ).json()
    assert r["code"] == R.PROJECT_WBS_FLOW_INVALID, r


def test_gantt_exposes_hours_and_last_update(client, admin_headers):
    pid = _mk_project(client, admin_headers)["id"]
    _mk_task(client, admin_headers, pid, "0100")
    tid = _task_id(client, admin_headers, pid, "0100")
    client.post(f"{BASE}/project-tasks/{tid}/accept", headers=admin_headers)
    client.post(f"{BASE}/project-tasks/{tid}/submit", headers=admin_headers, json={"manHours": 6, "cncHours": 1})

    r = client.get(f"{BASE}/projects/{pid}/gantt", headers=admin_headers).json()
    assert r["code"] == 0, r
    item = r["data"]["items"][0]
    assert item["actualManHours"] == 6
    assert item["actualCncHours"] == 1
    assert item["lastProgressAt"]
    assert item["lastProgressBy"]
