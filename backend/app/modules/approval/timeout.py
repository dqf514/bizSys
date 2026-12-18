"""审批 SLA：超时提醒与升级（0.62.0，线上反馈 FB202612170001 §2.5 P1-5）。

测试报告指出审批实例积压、无超时/催办/升级机制。本模块补上前两级，**催办**
（人工触发）在 `router.py::urge_instance`：

- **超时提醒**（待办滞留 ≥ `reminder_hours`，默认 48h）：给当前待办审批人发站内通知；
- **超时升级**（滞留 ≥ `escalation_hours`，默认 96h）：改发「升级」通知给
  审批人的部门负责人（主部门起沿 `parent_id` 向上找，最多 3 级）+ 发起人（透明）。
  同一轮扫描里升级**替代**提醒（审批人不会收到两条）。

计时口径：`approval_task.create_time` —— 依次签队列只在轮到某人才创建他的待办
（`engine.py` 逐个建任务），所以 create_time 就是真实的「开始等待」时刻。

配置（`sys_config`，经 `settings/service.py::flag/number` 读取，写入即生效）：

- `approval.timeout.enabled`（默认开）
- `approval.timeout.reminder_hours`（默认 48）
- `approval.timeout.escalation_hours`（默认 96；小于提醒阈值时按提醒阈值处理）

扫描**不 commit**（调用方 commit）：每日调度见 `approval/scheduler.py`，
测试直接调 `scan_overdue`。通知一律走 `common/notify.py::notify`（全站唯一写入口）。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import notify as notify_svc
from app.modules.approval.models import ApprovalInstance, ApprovalTask
from app.modules.settings import service as settings_svc

logger = logging.getLogger("bizsys.approval.timeout")

KEY_ENABLED = "approval.timeout.enabled"
KEY_REMINDER_HOURS = "approval.timeout.reminder_hours"
KEY_ESCALATION_HOURS = "approval.timeout.escalation_hours"

DEFAULT_REMINDER_HOURS = 48.0
DEFAULT_ESCALATION_HOURS = 96.0
#: 阈值上限（30 天）—— 面板写入校验用，防止手滑输成毫秒级数字
MAX_HOURS = 24 * 30

#: 升级时沿部门树向上找负责人的最大级数
_MAX_DEPT_HOPS = 3

BIZ_REMINDER = "approval_timeout"
BIZ_ESCALATION = "approval_escalation"


def sla_settings(db: Session) -> dict:
    """当前 SLA 配置（「流程与事件开关」面板回显用）。"""
    return {
        "enabled": settings_svc.flag(db, KEY_ENABLED, True),
        "reminderHours": settings_svc.number(db, KEY_REMINDER_HOURS, DEFAULT_REMINDER_HOURS),
        "escalationHours": settings_svc.number(db, KEY_ESCALATION_HOURS, DEFAULT_ESCALATION_HOURS),
    }


def _hours_text(hours: float) -> str:
    if hours >= 48:
        return f"{hours / 24:.1f} 天"
    return f"{hours:.0f} 小时"


def _escalation_targets(db: Session, user_id: int) -> list[int]:
    """升级对象：待办人的部门负责人（主部门起向上找，最多 3 级；不含本人、只取启用账号）。

    找不到返回 []（调用方仍会通知发起人兜底 —— 报告 §2.4 指出很多部门没配负责人，
    升级不能因为解析不到人就整轮静默）。
    """
    from app.modules.admin.models import Dept, UserDept
    from app.modules.auth.models import User

    dept_ids: list[int] = []
    primary = db.scalar(
        select(UserDept.dept_id).where(UserDept.user_id == user_id, UserDept.is_primary == 1, UserDept.deleted == 0)
    )
    if primary:
        dept_ids.append(primary)
    user = db.get(User, user_id)
    if user is not None and user.dept_id and user.dept_id not in dept_ids:
        dept_ids.append(user.dept_id)
    if not dept_ids:
        return []

    targets: list[int] = []
    for start_id in dept_ids:
        dept = db.get(Dept, start_id)
        hops = 0
        while dept is not None and dept.deleted == 0 and hops <= _MAX_DEPT_HOPS:
            if dept.manager_id and dept.manager_id != user_id and dept.manager_id not in targets:
                manager = db.get(User, dept.manager_id)
                if manager is not None and manager.deleted == 0 and manager.status == "enabled":
                    targets.append(dept.manager_id)
                    break
            dept = db.get(Dept, dept.parent_id) if dept.parent_id else None
            hops += 1
    return targets


def scan_overdue(db: Session, *, now: datetime | None = None) -> dict:
    """扫一遍超时的待办审批并发通知。返回统计（不 commit）。

    每条滞留待办按其时长落一级：
    - ≥ 升级阈值 → 升级通知（部门负责人 + 发起人；审批人收不到重复提醒）；
    - ≥ 提醒阈值 → 提醒通知（审批人本人）。
    """
    if not settings_svc.flag(db, KEY_ENABLED, True):
        return {"enabled": False, "scanned": 0, "reminded": 0, "escalated": 0, "notified": 0}

    # 「现在」取**数据库时钟**：`approval_task.create_time` 是 `server_default=func.now()`
    # 落的（DB 时钟），与 Python `datetime.now()` 混比会随时区/时钟偏移整体漂移
    # （部署环境实测 MySQL UTC vs 应用 UTC+8 差 8 小时）。调用方显式传 now 时从其传入。
    now = now or db.scalar(select(func.now())) or datetime.now()
    reminder_h = settings_svc.number(db, KEY_REMINDER_HOURS, DEFAULT_REMINDER_HOURS) or DEFAULT_REMINDER_HOURS
    escalation_h = settings_svc.number(db, KEY_ESCALATION_HOURS, DEFAULT_ESCALATION_HOURS) or DEFAULT_ESCALATION_HOURS
    if escalation_h < reminder_h:
        escalation_h = reminder_h  # 配置倒挂时按提醒阈值处理，不让升级永远不触发
    cutoff = now - timedelta(hours=reminder_h)

    rows = db.execute(
        select(ApprovalTask, ApprovalInstance)
        .join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
        .where(
            ApprovalTask.status == "pending",
            ApprovalTask.deleted == 0,
            ApprovalInstance.status == "running",
            ApprovalInstance.deleted == 0,
            ApprovalTask.create_time <= cutoff,
        )
    ).all()

    reminded = escalated = notified = 0
    for task, inst in rows:
        elapsed_h = max((now - task.create_time).total_seconds() / 3600, 0.0)
        title_base = inst.title or f"{inst.biz_type}#{inst.biz_id}"
        if elapsed_h >= escalation_h:
            targets = _escalation_targets(db, task.assignee_id)
            if inst.initiator_id and inst.initiator_id > 0:
                targets.append(inst.initiator_id)
            content = (
                f"审批「{title_base}」已在节点「{task.node_name or '审批'}」滞留 {_hours_text(elapsed_h)}，"
                f"待办人：{task.assignee_name or task.assignee_id}。请协调处理或转办。"
            )
            sent = notify_svc.notify(
                db,
                targets,
                f"审批超时升级：{title_base}",
                content[:500],
                biz_type=BIZ_ESCALATION,
                biz_id=inst.id,
                link="/approval",
            )
            escalated += 1
        else:
            content = (
                f"审批「{title_base}」已在节点「{task.node_name or '审批'}」滞留 {_hours_text(elapsed_h)}，"
                f"请尽快处理。"
            )
            sent = notify_svc.notify(
                db,
                [task.assignee_id],
                f"审批超时提醒：{title_base}",
                content[:500],
                biz_type=BIZ_REMINDER,
                biz_id=inst.id,
                link="/approval",
            )
            reminded += 1
        notified += sent

    result = {"enabled": True, "scanned": len(rows), "reminded": reminded, "escalated": escalated, "notified": notified}
    logger.info("审批超时扫描：%s", result)
    return result
