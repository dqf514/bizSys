"""工作台「我今天要做的」（N4 / 0.43.0）。

要点：
- 四段聚合：审批待办 / 我负责的任务 / 指派给我的工单 / 待我处理的检验，**每行带 `link`**；
- **无权限的段不返回**（不是空数组）—— 员工不该看到自己进不去的模块；
- 跨用户隔离：别人的待办 / 任务 / 工单 / 检验一律不出现；
- 工单与检验按 **username** 命中（`operator_id` / `inspector` 存的是账号不是 id）；
- 审批深链 `GET /approval/tasks?tab=todo&instanceId=` 精确命中那条待办，且仍限定本人。

测试库跨次运行残留，所有单号 / 账号 / 角色码都带 `uuid4().hex[:8]` 后缀；
断言只做**成员关系**，不断言全量计数（残留数据会让计数漂移）。
"""

from datetime import date, timedelta
from uuid import uuid4

from conftest import _login
from sqlalchemy import select


def _uid() -> str:
    return uuid4().hex[:8]


def _admin() -> tuple[int, str]:
    from app.core.db import SessionLocal
    from app.modules.auth.models import User

    db = SessionLocal()
    try:
        u = db.scalar(select(User).where(User.username == "admin"))
        return u.id, u.username
    finally:
        db.close()


def _my_work(client, headers) -> dict:
    r = client.get("/api/v1/workbench/my-work", headers=headers)
    body = r.json()
    assert body["code"] == 0, body
    return body["data"]


def _section(data: dict, key: str) -> dict | None:
    return next((s for s in data["sections"] if s["key"] == key), None)


def _seed(user_id: int, username: str, other_username: str) -> dict:
    """给 admin 与「别人」各造一批待办，返回造出来的唯一标识。"""
    from app.core.db import SessionLocal
    from app.modules.approval.models import ApprovalInstance, ApprovalTask
    from app.modules.mes.models import WorkOrder
    from app.modules.quality.models import Inspection
    from app.modules.task.models import Task

    suf = _uid()
    marks = {
        "approval": f"mywork_审批_{suf}",
        "task": f"mywork_任务_{suf}",
        "workOrder": f"WO-{suf}",
        "inspection": f"QC-{suf}",
        "otherApproval": f"mywork_别人的审批_{suf}",
        "otherTask": f"mywork_别人的任务_{suf}",
        "otherWorkOrder": f"WO-OTHER-{suf}",
        "otherInspection": f"QC-OTHER-{suf}",
    }
    db = SessionLocal()
    try:
        base_biz_id = int(suf[:8], 16) % 10**8 + 10**8
        # `uq_approval_instance_running` 按 (biz_type, biz_id) 唯一 → 每个实例用不同 biz_id
        for offset, (title, assignee_id, assignee_name) in enumerate((
            (marks["approval"], user_id, username),
            (marks["otherApproval"], user_id + 10_000_000, other_username),
        )):
            inst = ApprovalInstance(
                biz_type="mywork_test", biz_id=base_biz_id + offset,
                definition_code="contract", title=title,
                status="running", initiator_id=user_id, initiator_name=username,
            )
            db.add(inst)
            db.flush()
            db.add(ApprovalTask(
                instance_id=inst.id, seq=1, node_name="部门审批",
                assignee_id=assignee_id, assignee_name=assignee_name, status="pending",
            ))
            if title == marks["approval"]:
                marks["instanceId"] = inst.id

        db.add(Task(
            task_no=f"MW-{suf}", task_name=marks["task"], owner_id=user_id, owner_name=username,
            status="in_progress", plan_finish_date=date.today() - timedelta(days=1),
        ))
        db.add(Task(
            task_no=f"MW-OTHER-{suf}", task_name=marks["otherTask"], owner_id=user_id + 10_000_000,
            owner_name=other_username, status="in_progress", plan_finish_date=date.today(),
        ))
        db.add(WorkOrder(
            work_order_no=marks["workOrder"], project_no=f"PJ-{suf}", part_no="PART-1",
            process_step_no="0410", operator_id=username, status="in_progress",
        ))
        db.add(WorkOrder(
            work_order_no=marks["otherWorkOrder"], operator_id=other_username, status="pending",
        ))
        db.add(Inspection(
            inspection_no=marks["inspection"], inspection_type="first_article", project_no=f"PJ-{suf}",
            part_no="PART-1", inspector=username, status="inspecting",
        ))
        db.add(Inspection(
            inspection_no=marks["otherInspection"], inspector=other_username, status="inspecting",
        ))
        db.commit()
    finally:
        db.close()
    return marks


def test_my_work_four_sections_with_links(client, admin_headers):
    """超管四段齐全；每行带 `link`，`total` = 各段 count 之和。"""
    user_id, username = _admin()
    marks = _seed(user_id, username, "someone_else")

    data = _my_work(client, admin_headers)
    keys = [s["key"] for s in data["sections"]]
    assert keys == ["approval", "task", "workOrder", "inspection"], keys
    assert data["total"] == sum(s["count"] for s in data["sections"])

    approval = _section(data, "approval")
    hit = next(i for i in approval["items"] if i["title"] == marks["approval"])
    assert hit["link"] == f"/approval?instanceId={hit['instanceId']}"
    assert hit["nodeName"] == "部门审批"

    task = _section(data, "task")
    hit = next(i for i in task["items"] if i["taskName"] == marks["task"])
    assert hit["link"] == f"/task/tasks/{hit['id']}"
    assert hit["overdue"] is True and hit["planFinishDate"]

    wo = _section(data, "workOrder")
    hit = next(i for i in wo["items"] if i["workOrderNo"] == marks["workOrder"])
    assert hit["link"] == f"/modelcenter/work-orders?id={hit['id']}"
    assert hit["statusText"]  # 标签由 status_canon 派生，不下发裸码

    insp = _section(data, "inspection")
    hit = next(i for i in insp["items"] if i["inspectionNo"] == marks["inspection"])
    assert hit["link"] == f"/modelcenter/inspections?id={hit['id']}"


def test_my_work_hides_other_users_rows(client, admin_headers):
    """别人的待办 / 任务 / 工单 / 检验一律不出现。"""
    user_id, username = _admin()
    marks = _seed(user_id, username, "someone_else")

    data = _my_work(client, admin_headers)
    titles = {i["title"] for i in _section(data, "approval")["items"]}
    task_names = {i["taskName"] for i in _section(data, "task")["items"]}
    wo_nos = {i["workOrderNo"] for i in _section(data, "workOrder")["items"]}
    insp_nos = {i["inspectionNo"] for i in _section(data, "inspection")["items"]}

    assert marks["otherApproval"] not in titles
    assert marks["otherTask"] not in task_names
    assert marks["otherWorkOrder"] not in wo_nos
    assert marks["otherInspection"] not in insp_nos


def test_my_work_omits_sections_without_permission(client, admin_headers):
    """只授 `task:list` 的角色 → 只返回任务段，其余三段**不出现**（不是空数组）。"""
    tree = client.get("/api/v1/admin/menus/tree", headers=admin_headers).json()["data"]

    def _find(node: dict, perm: str) -> dict | None:
        if node.get("permission") == perm:
            return node
        for child in node.get("children") or []:
            hit = _find(child, perm)
            if hit:
                return hit
        return None

    task_menu = None
    for node in tree:
        task_menu = _find(node, "task:list")
        if task_menu:
            break
    assert task_menu is not None, "种子里应有 task:list 菜单"

    rid = client.post(
        "/api/v1/admin/roles", headers=admin_headers,
        json={"code": f"mywork_role_{_uid()}", "name": "工作台裁段角色"},
    ).json()["data"]["id"]
    r = client.put(f"/api/v1/admin/roles/{rid}/menus", headers=admin_headers, json={"menuIds": [task_menu["id"]]})
    assert r.json()["code"] == 0, r.text

    username = f"mywork_user_{_uid()}"
    r = client.post(
        "/api/v1/admin/users", headers=admin_headers,
        json={"username": username, "password": "Mw@1234567", "name": "工作台用户", "roleIds": [rid]},
    )
    assert r.json()["code"] == 0, r.text

    data = _my_work(client, _login(client, username, "Mw@1234567"))
    assert [s["key"] for s in data["sections"]] == ["task"], data


def test_my_work_requires_login(client):
    r = client.get("/api/v1/workbench/my-work")
    assert r.status_code == 401, r.text


def test_approval_todo_deeplink_filter(client, admin_headers):
    """`?instanceId=` 精确命中那条待办；别人的实例查不到。"""
    user_id, username = _admin()
    marks = _seed(user_id, username, "someone_else")

    r = client.get(
        "/api/v1/approval/tasks",
        headers=admin_headers,
        params={"tab": "todo", "instanceId": marks["instanceId"]},
    )
    body = r.json()
    assert body["code"] == 0, body
    items = body["data"]["items"]
    assert len(items) == 1 and items[0]["instanceId"] == marks["instanceId"]
    assert items[0]["title"] == marks["approval"]
