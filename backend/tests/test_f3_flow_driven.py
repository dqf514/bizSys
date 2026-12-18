"""F3 流程驱动改造：任务立项流程（绑定/直通）、结算审批（绑定/直通/重提）、待办通知钩子。"""

import uuid

from sqlalchemy import select, text

from app.core.db import SessionLocal
from app.modules.admin.models import Notify
from app.modules.approval import service as approval
from app.modules.approval.models import ApprovalInstance, ApprovalTask
from app.modules.auth.models import User
from app.modules.task.models import Task

UUID = uuid.uuid4().hex[:8]


def _user_id(username: str) -> int:
    db = SessionLocal()
    try:
        return db.scalar(select(User.id).where(User.username == username))
    finally:
        db.close()


def _create_definition(client, headers, code: str, biz_type: str, approver_id: int) -> int:
    r = client.post(
        "/api/v1/approval/definitions",
        headers=headers,
        json={
            "code": code,
            "name": code,
            "bizType": biz_type,
            "enabled": 1,
            "nodes": [
                {
                    "seq": 1,
                    "nodeName": "审批",
                    "nodeType": "approval",
                    "signMode": "or",
                    "approverType": "USER",
                    "approverValue": str(approver_id),
                }
            ],
        },
    ).json()
    assert r["code"] == 0, r
    return r["data"]["id"]


def _delete_definition(client, headers, def_id: int) -> None:
    client.delete(f"/api/v1/approval/definitions/{def_id}", headers=headers)


def _act_on_instance(biz_type: str, biz_id: int, action: str, comment: str = "ok") -> None:
    db = SessionLocal()
    try:
        target = None
        for t in db.scalars(select(ApprovalTask).where(ApprovalTask.status == "pending", ApprovalTask.deleted == 0)):
            inst = db.get(ApprovalInstance, t.instance_id)
            if inst and inst.biz_type == biz_type and inst.biz_id == biz_id:
                target = t
                break
        assert target, f"{biz_type}#{biz_id} pending task not found"
        user = db.get(User, target.assignee_id)
        if action == "approve":
            approval.approve(db, target.id, user, comment)
        else:
            approval.reject(db, target.id, user, comment)
        db.commit()
    finally:
        db.close()


def _make_finished_task(admin_id: int) -> int:
    db = SessionLocal()
    try:
        t = Task(task_no=f"RW-F3-{uuid.uuid4().hex[:8]}", task_name="F3结算任务", status="finished", create_by=admin_id)
        db.add(t)
        db.commit()
        return t.id
    finally:
        db.close()


def test_task_initiation_flow(client, admin_headers):
    """绑定 task 定义：提交→approving→通过→in_progress；驳回→rejected→可编辑重提；通知已写。"""
    manager_id = _user_id("manager1")
    def_id = _create_definition(client, admin_headers, f"task_f3_{UUID}", "task", manager_id)
    try:
        r = client.post(
            "/api/v1/task/tasks", headers=admin_headers, json={"task_name": f"立项_{UUID}", "items": [], "samples": []}
        ).json()
        assert r["code"] == 0, r
        tid = r["data"]["id"]

        r = client.post(f"/api/v1/task/tasks/{tid}/submit", headers=admin_headers).json()
        assert r["code"] == 0 and r["data"]["status"] == "approving"

        # 待办通知钩子：manager1 收到站内通知
        db = SessionLocal()
        try:
            notify = db.scalar(
                select(Notify).where(
                    Notify.user_id == manager_id, Notify.biz_type == "task", Notify.biz_id == tid
                )
            )
            assert notify and "待办" in notify.title
        finally:
            db.close()

        # 审批通过 → in_progress（生效可执行）
        _act_on_instance("task", tid, "approve")
        r = client.get(f"/api/v1/task/tasks/{tid}", headers=admin_headers).json()
        assert r["data"]["status"] == "in_progress"
        assert r["data"]["flow"]["instanceId"]
        assert [x["action"] for x in r["data"]["flow"]["timeline"]] == ["start", "agree"]

        # 驳回路径：重提开新实例
        r = client.post(
            "/api/v1/task/tasks", headers=admin_headers, json={"task_name": f"驳回_{UUID}", "items": [], "samples": []}
        ).json()
        tid2 = r["data"]["id"]
        client.post(f"/api/v1/task/tasks/{tid2}/submit", headers=admin_headers)
        _act_on_instance("task", tid2, "reject", "退回修改")
        r = client.get(f"/api/v1/task/tasks/{tid2}", headers=admin_headers).json()
        assert r["data"]["status"] == "rejected"
        # rejected 可编辑
        r = client.put(
            f"/api/v1/task/tasks/{tid2}", headers=admin_headers,
            json={"task_name": f"驳回改_{UUID}", "items": [], "samples": []},
        ).json()
        assert r["code"] == 0, r
        # 重新提交 → approving
        r = client.post(f"/api/v1/task/tasks/{tid2}/submit", headers=admin_headers).json()
        assert r["code"] == 0 and r["data"]["status"] == "approving"
        _act_on_instance("task", tid2, "approve")
        r = client.get(f"/api/v1/task/tasks/{tid2}", headers=admin_headers).json()
        assert r["data"]["status"] == "in_progress"
    finally:
        _delete_definition(client, admin_headers, def_id)


def test_task_submit_switch_off_pass_through(client, admin_headers):
    """流程总开关关闭 → 任务提交直通 in_progress（即使种子已带 task_approve 定义）。

    FB202612170001 P0-2：种子带定义后默认提交即发起立项审批（见 test_task_initiation_flow）；
    开关关闭的直通口径与结算单一致（task/service.py::_submit 先判 flow_enabled，
    避免 70006 把任务提交整体打死）。
    """
    from app.core.db import SessionLocal
    from app.modules.settings import service as settings_svc

    r = client.post(
        "/api/v1/task/tasks", headers=admin_headers, json={"task_name": f"直通_{UUID}", "items": [], "samples": []}
    ).json()
    tid = r["data"]["id"]
    db = SessionLocal()
    saved: str | None = None
    try:
        row = db.execute(text("SELECT value FROM sys_config WHERE `key` = 'flow.task.enabled'")).first()
        saved = row[0] if row else None
        if row:
            db.execute(text("UPDATE sys_config SET value = '0' WHERE `key` = 'flow.task.enabled'"))
        else:
            db.execute(
                text(
                    "INSERT INTO sys_config (`key`, value, remark, version, deleted) "
                    "VALUES ('flow.task.enabled', '0', 'test', 0, 0)"
                )
            )
        db.commit()
    finally:
        db.close()
    # 开关值有 Redis 共享缓存——直接写库后必须失效（与 PUT /admin/automation 同效）
    settings_svc.invalidate_switch("flow.task.enabled")
    try:
        r = client.post(f"/api/v1/task/tasks/{tid}/submit", headers=admin_headers).json()
        assert r["code"] == 0 and r["data"]["status"] == "in_progress"
        r = client.get(f"/api/v1/task/tasks/{tid}", headers=admin_headers).json()
        assert r["data"]["flow"] is None
    finally:
        db = SessionLocal()
        try:
            if saved is None:
                db.execute(text("DELETE FROM sys_config WHERE `key` = 'flow.task.enabled'"))
            else:
                db.execute(
                    text("UPDATE sys_config SET value = :v WHERE `key` = 'flow.task.enabled'"),
                    {"v": saved},
                )
            db.commit()
        finally:
            db.close()
        settings_svc.invalidate_switch("flow.task.enabled")


def test_settlement_flow(client, admin_headers):
    """结算单：创建即发起审批（FB202612170001 P0-1，种子带 settlement_approve 定义）；
    通过→pending+任务settled；驳回→rejected→重提。

    总开关关闭时的直通口径见 `test_settlement_flow_switch_off_pass_through`
    与 test_settlement_amount.py 的 `_manual_flows` fixture（整个文件都在开关关下跑直通）。
    """
    admin_id = _user_id("admin")
    manager_id = _user_id("manager1")

    def_id = _create_definition(client, admin_headers, f"settle_f3_{UUID}", "settlement", manager_id)
    try:
        # 绑定后：创建即发起审批（测试定义 id 更大，同 flow_version 下按 biz_type 解析优先命中）
        t2 = _make_finished_task(admin_id)
        r = client.post(
            "/api/v1/finance/settlements", headers=admin_headers, json={"taskId": t2, "amount": 9000}
        ).json()
        assert r["code"] == 0, r
        sid = r["data"]["id"]
        assert r["data"]["status"] == "approving"
        _act_on_instance("settlement", sid, "approve")
        r = client.get(f"/api/v1/finance/settlements/{sid}", headers=admin_headers).json()
        assert r["data"]["status"] == "pending"
        db = SessionLocal()
        try:
            assert db.get(Task, t2).status == "settled"
        finally:
            db.close()

        # 驳回 → rejected → 重新提交 → 通过
        t3 = _make_finished_task(admin_id)
        r = client.post(
            "/api/v1/finance/settlements", headers=admin_headers, json={"taskId": t3, "amount": 6000}
        ).json()
        sid2 = r["data"]["id"]
        _act_on_instance("settlement", sid2, "reject", "金额有误")
        r = client.get(f"/api/v1/finance/settlements/{sid2}", headers=admin_headers).json()
        assert r["data"]["status"] == "rejected"
        r = client.post(f"/api/v1/finance/settlements/{sid2}/submit", headers=admin_headers).json()
        assert r["code"] == 0 and r["data"]["status"] == "approving"
        _act_on_instance("settlement", sid2, "approve")
        r = client.get(f"/api/v1/finance/settlements/{sid2}", headers=admin_headers).json()
        assert r["data"]["status"] == "pending"
    finally:
        _delete_definition(client, admin_headers, def_id)


def test_settlement_flow_switch_off_pass_through(client, admin_headers):
    """FB202612170001 P0-1：流程总开关关闭 → 结算创建直通（即使存在启用定义也不发起）。

    「关掉流程」的语义是恢复人工直通（F5 口径），不能变成 70006 把结算业务整体打死。
    """
    from app.core.db import SessionLocal
    from app.modules.settings import service as settings_svc

    admin_id = _user_id("admin")
    t1 = _make_finished_task(admin_id)
    db = SessionLocal()
    saved: str | None = None
    try:
        row = db.execute(text("SELECT value FROM sys_config WHERE `key` = 'flow.settlement.enabled'")).first()
        saved = row[0] if row else None
        if row:
            db.execute(text("UPDATE sys_config SET value = '0' WHERE `key` = 'flow.settlement.enabled'"))
        else:
            db.execute(
                text(
                    "INSERT INTO sys_config (`key`, value, remark, version, deleted) "
                    "VALUES ('flow.settlement.enabled', '0', 'test', 0, 0)"
                )
            )
        db.commit()
    finally:
        db.close()
    # 开关值有 Redis 共享缓存 —— 直接写库后必须失效（与 PUT /admin/automation 同效）
    settings_svc.invalidate_switch("flow.settlement.enabled")
    try:
        r = client.post(
            "/api/v1/finance/settlements", headers=admin_headers, json={"taskId": t1, "amount": 8000}
        ).json()
        assert r["code"] == 0, r
        assert r["data"]["status"] == "pending"  # 直通：不发起审批
        db = SessionLocal()
        try:
            assert db.get(Task, t1).status == "settled"
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            if saved is None:
                db.execute(text("DELETE FROM sys_config WHERE `key` = 'flow.settlement.enabled'"))
            else:
                db.execute(
                    text("UPDATE sys_config SET value = :v WHERE `key` = 'flow.settlement.enabled'"),
                    {"v": saved},
                )
            db.commit()
        finally:
            db.close()
        settings_svc.invalidate_switch("flow.settlement.enabled")
