"""审批 SLA：超时提醒 / 升级 / 催办（0.62.0，FB202612170001 §2.5 P1-5）。

覆盖：

- 超时扫描两级阶梯：滞留 ≥48h 提醒当前待办人、≥96h 升级（部门负责人 + 发起人兜底），
  计时口径是 `approval_task.create_time`（依次签只建当前人的待办）；
- 升级对象解析：主部门 `manager_id` 起沿 `parent_id` 向上（最多 3 级）、不含本人；
- 总开关关闭 → 扫描直接返回 enabled=False，不发任何通知；
- 催办端点：发起人 / 超管可催，非发起人 403，同一实例每小时一次，非 running 拒绝；
- 「流程与事件开关」面板 SLA 块：GET 回显、PUT 落 sys_config、阈值倒挂拒绝。

测试库跨次运行残留的 running 实例不会误报：它们的待办是本轮新建的（create_time=now），
过不了 48h 的滞留线；断言一律按本用例自己的实例 id 过滤。
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from conftest import approve_instance
from sqlalchemy import func, select

from app.core import response as R
from app.core.db import SessionLocal
from app.modules.admin.models import Dept, Notify, UserDept
from app.modules.approval import timeout
from app.modules.approval.models import ApprovalInstance, ApprovalTask
from app.modules.auth.models import User
from app.modules.settings import service as settings_svc

SUF = uuid.uuid4().hex[:8]


# ---------------- helpers ----------------


def _set_cfg(key: str, value: str) -> None:
    """写 sys_config 并失效 Redis 共享缓存（set_value 内部已 invalidate）。"""
    db = SessionLocal()
    try:
        settings_svc.set_value(db, key, value)
        db.commit()
    finally:
        db.close()


def _reset_sla_cfg() -> None:
    _set_cfg(timeout.KEY_ENABLED, "1")
    _set_cfg(timeout.KEY_REMINDER_HOURS, str(timeout.DEFAULT_REMINDER_HOURS))
    _set_cfg(timeout.KEY_ESCALATION_HOURS, str(timeout.DEFAULT_ESCALATION_HOURS))


def _mk_running_task(client, headers) -> tuple[int, int]:
    """建任务并提交 → 返回 (task_id, 审批实例 id)。种子 task_approve 是 USER 节点
    （manager1 → leader1 两级顺序），发起后第一级待办确定落在 manager1。"""
    _set_cfg("flow.task.enabled", "1")
    r = client.post(
        "/api/v1/task/tasks", headers=headers, json={"task_name": f"SLA用例_{SUF}", "items": [], "samples": []}
    ).json()
    assert r["code"] == 0, r
    tid = r["data"]["id"]
    r = client.post(f"/api/v1/task/tasks/{tid}/submit", headers=headers).json()
    assert r["code"] == 0, r
    db = SessionLocal()
    try:
        inst = db.scalar(
            select(ApprovalInstance).where(
                ApprovalInstance.biz_type == "task",
                ApprovalInstance.biz_id == tid,
                ApprovalInstance.status == "running",
                ApprovalInstance.deleted == 0,
            )
        )
        assert inst, "task submit did not create a running instance"
        return tid, inst.id
    finally:
        db.close()


def _pending_task(inst_id: int) -> ApprovalTask:
    db = SessionLocal()
    try:
        task = db.scalar(
            select(ApprovalTask).where(
                ApprovalTask.instance_id == inst_id,
                ApprovalTask.status == "pending",
                ApprovalTask.deleted == 0,
            )
        )
        assert task, "no pending task on instance"
        return task
    finally:
        db.close()


def _backdate_pending(inst_id: int, hours: float) -> int:
    """把实例当前待办的 create_time 回拨 hours 小时，返回待办人 id。

    回拨基准用**数据库时钟**（与扫描的「现在」同源 —— create_time 本来就是
    server_default=func.now() 落的 DB 时钟值）。
    """
    db = SessionLocal()
    try:
        task = db.scalar(
            select(ApprovalTask).where(
                ApprovalTask.instance_id == inst_id,
                ApprovalTask.status == "pending",
                ApprovalTask.deleted == 0,
            )
        )
        assert task, "no pending task on instance"
        assignee = task.assignee_id
        db_now = db.scalar(select(func.now()))
        task.create_time = db_now - timedelta(hours=hours)
        db.commit()
        return assignee
    finally:
        db.close()


def _run_scan() -> dict:
    db = SessionLocal()
    try:
        result = timeout.scan_overdue(db)
        db.commit()
        return result
    finally:
        db.close()


def _notify_users(biz_type: str, inst_id: int) -> list[int]:
    db = SessionLocal()
    try:
        rows = db.scalars(
            select(Notify.user_id).where(
                Notify.biz_type == biz_type, Notify.biz_id == inst_id, Notify.deleted == 0
            )
        ).all()
        return list(rows)
    finally:
        db.close()


# ---------------- 超时扫描 ----------------


def test_scan_reminder_level(client, admin_headers):
    """滞留 72h（≥48 提醒线、<96 升级线）→ 只给当前待办人发提醒。"""
    _reset_sla_cfg()
    _tid, inst_id = _mk_running_task(client, admin_headers)
    assignee = _backdate_pending(inst_id, hours=72)

    result = _run_scan()
    assert result["enabled"] is True and result["scanned"] >= 1, result

    reminded = _notify_users(timeout.BIZ_REMINDER, inst_id)
    assert assignee in reminded, (reminded, assignee)
    # 未到升级线：不发升级通知
    assert _notify_users(timeout.BIZ_ESCALATION, inst_id) == []


def test_scan_escalation_level(client, admin_headers):
    """滞留 120h（≥96 升级线）→ 升级通知含发起人兜底；审批人不重复收提醒。"""
    _reset_sla_cfg()
    _tid, inst_id = _mk_running_task(client, admin_headers)
    _backdate_pending(inst_id, hours=120)

    result = _run_scan()
    assert result["enabled"] is True and result["escalated"] >= 1, result

    escalated = _notify_users(timeout.BIZ_ESCALATION, inst_id)
    db = SessionLocal()
    try:
        initiator_id = db.get(ApprovalInstance, inst_id).initiator_id
    finally:
        db.close()
    assert initiator_id in escalated, (escalated, initiator_id)
    # 升级替代提醒（同一轮扫描里审批人只收升级口径）
    assert _notify_users(timeout.BIZ_REMINDER, inst_id) == []


def test_scan_disabled_switch(client, admin_headers):
    """总开关关闭 → 扫描不发任何通知（即使有待办滞留 5 天）。"""
    _reset_sla_cfg()
    _set_cfg(timeout.KEY_ENABLED, "0")
    try:
        _tid, inst_id = _mk_running_task(client, admin_headers)
        _backdate_pending(inst_id, hours=120)

        result = _run_scan()
        assert result == {"enabled": False, "scanned": 0, "reminded": 0, "escalated": 0, "notified": 0}, result
        assert _notify_users(timeout.BIZ_REMINDER, inst_id) == []
        assert _notify_users(timeout.BIZ_ESCALATION, inst_id) == []
    finally:
        _set_cfg(timeout.KEY_ENABLED, "1")


def test_escalation_targets_resolution():
    """升级对象解析：主部门 manager_id / 沿父部门向上 / 不含本人 / 无部门返回空。

    用一次性用户造数，不碰 admin / manager1 的既有任职（避免影响其它用例的
    DEPT_LEADER 解析）。
    """
    db = SessionLocal()
    try:
        boss = User(username=f"sla_boss_{SUF}", password_hash="!disabled", name="SLA上级", status="enabled")
        member = User(username=f"sla_member_{SUF}", password_hash="!disabled", name="SLA成员", status="enabled")
        self_mgr = User(username=f"sla_self_{SUF}", password_hash="!disabled", name="SLA本人", status="enabled")
        db.add_all([boss, member, self_mgr])
        db.flush()

        # 父部门 P（有负责人 boss）→ 子部门 D（无负责人），成员挂 D → 向上找到 boss
        dept_p = Dept(code=f"SLAP{SUF}", name="SLA父部门", manager_id=boss.id)
        dept_d = Dept(code=f"SLAD{SUF}", name="SLA子部门", parent_id=None)
        db.add_all([dept_p, dept_d])
        db.flush()
        dept_d.parent_id = dept_p.id

        # 自引用部门：负责人就是成员本人 → 排除
        dept_self = Dept(code=f"SLAS{SUF}", name="SLA自部门", manager_id=self_mgr.id)
        db.add(dept_self)
        db.flush()

        db.add_all(
            [
                UserDept(user_id=member.id, dept_id=dept_d.id, is_primary=1),
                UserDept(user_id=self_mgr.id, dept_id=dept_self.id, is_primary=1),
            ]
        )
        db.commit()

        targets = timeout._escalation_targets(db, member.id)
        assert boss.id in targets, targets

        targets_self = timeout._escalation_targets(db, self_mgr.id)
        assert self_mgr.id not in targets_self, targets_self

        # 无部门用户 → 空（调用方靠发起人兜底）
        orphan = User(username=f"sla_orphan_{SUF}", password_hash="!disabled", name="SLA无部门", status="enabled")
        db.add(orphan)
        db.commit()
        assert timeout._escalation_targets(db, orphan.id) == []
    finally:
        db.close()


# ---------------- 催办端点 ----------------


def test_urge_endpoint(client, admin_headers, manager_headers):
    _reset_sla_cfg()
    tid, inst_id = _mk_running_task(client, admin_headers)
    task = _pending_task(inst_id)

    # 发起人催办成功
    r = client.post(f"/api/v1/approval/instances/{inst_id}/urge", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["urged"] >= 1, r
    urged_users = _notify_users("approval_urge", inst_id)
    assert task.assignee_id in urged_users, (urged_users, task.assignee_id)

    # 一小时内重复催 → 拒
    r2 = client.post(f"/api/v1/approval/instances/{inst_id}/urge", headers=admin_headers).json()
    assert r2["code"] == R.GENERIC_PARAM, r2

    # 非发起人（当前待办人自己）催 → 403
    r3 = client.post(f"/api/v1/approval/instances/{inst_id}/urge", headers=manager_headers)
    assert r3.status_code == 403 and r3.json()["code"] == R.AUTH_FORBIDDEN, r3.text

    # 审批结束（两级都过）→ 不可催
    approve_instance("task", tid, times=2)
    r4 = client.post(f"/api/v1/approval/instances/{inst_id}/urge", headers=admin_headers).json()
    assert r4["code"] == R.APPROVAL_INVALID_STATE, r4


# ---------------- 面板 SLA 配置 ----------------


def test_automation_sla_panel(client, admin_headers):
    _reset_sla_cfg()

    r = client.get("/api/v1/admin/automation", headers=admin_headers).json()
    assert r["code"] == 0, r
    sla = r["data"]["sla"]
    assert sla == {"enabled": True, "reminderHours": 48.0, "escalationHours": 96.0}, sla

    # 保存：关开关 + 改阈值
    r = client.put(
        "/api/v1/admin/automation",
        headers=admin_headers,
        json={"sla": {"enabled": False, "reminderHours": 24, "escalationHours": 72}},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["sla"] == {"enabled": False, "reminderHours": 24.0, "escalationHours": 72.0}, r["data"]["sla"]

    # 阈值倒挂 → 拒
    r = client.put(
        "/api/v1/admin/automation",
        headers=admin_headers,
        json={"sla": {"enabled": True, "reminderHours": 100, "escalationHours": 50}},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 复位，别留给其它用例
    _reset_sla_cfg()
