"""AI 每日待办摘要：聚合当前用户待审批/进行中任务/临期逾期 → 一段话摘要；可推送企微（未配置走站内通知）。"""

import json
import logging
from datetime import date

from sqlalchemy.orm import Session

from app.common import notify as notify_svc
from app.modules.auth.models import User
from app.services import ai as ai_svc
from app.services import my_work, prompts

logger = logging.getLogger("bizsys.ai.digest")

DUE_SOON_DAYS = 3


def collect_todos(db: Session, user: User) -> dict:
    """今日待办原始数据（确定性查询，不经 AI）。

    **查询口径不在这里** —— 审批待办 / 进行中任务两段谓词已收进
    `app/services/my_work.py`（工作台「我今天要做的」用的是同一份）。
    本函数只保留摘要自己的收窄：`running_only=True`（排除实例已结束的陈旧待办）、
    `due_within_days=DUE_SOON_DAYS`（只看逾期 + 临期）。
    """
    today = date.today()
    approvals = my_work.approval_todos(db, user, limit=5, running_only=True)
    tasks = my_work.in_progress_tasks(db, user, limit=10, due_within_days=DUE_SOON_DAYS)
    overdue = [
        {"title": t["taskName"], "dueDate": t["planFinishDate"]} for t in tasks["items"] if t["overdue"]
    ]
    due_soon = [
        {"title": t["taskName"], "dueDate": t["planFinishDate"]} for t in tasks["items"] if not t["overdue"]
    ]
    return {
        "date": today.isoformat(),
        "approvalCount": approvals["count"],
        "approvals": [{"title": a["title"], "node": a["nodeName"]} for a in approvals["items"]],
        "overdueTasks": overdue,
        "dueSoonTasks": due_soon,
    }


def _fallback_summary(todos: dict) -> dict:
    """无 AI 时的模板化摘要（降级可用）。"""
    parts = [f"今日有 {todos['approvalCount']} 项审批待办"]
    if todos["overdueTasks"]:
        parts.append(f"{len(todos['overdueTasks'])} 项任务已逾期")
    if todos["dueSoonTasks"]:
        parts.append(f"{len(todos['dueSoonTasks'])} 项任务临近截止")
    highlights = [f"逾期：{t['title']}" for t in todos["overdueTasks"][:3]]
    highlights += [f"待审批：{a['title']}" for a in todos["approvals"][: max(0, 3 - len(highlights))]]
    return {"summary": "；".join(parts) + "。", "highlights": highlights[:3], "degraded": True}


def daily_digest(db: Session, user: User) -> dict:
    """聚合待办 → AI 一段话摘要。AI 不可用/功能关闭时回退模板摘要。"""
    todos = collect_todos(db, user)
    if not ai_svc.feature_enabled(db, "daily_digest"):
        return {**_fallback_summary(todos), "todos": todos}
    messages = [
        {"role": "system", "content": prompts.get("daily_digest")["system"]},
        {"role": "user", "content": json.dumps(todos, ensure_ascii=False)},
    ]
    try:
        raw = ai_svc.gateway_chat(
            db, feature="daily_digest", messages=messages, user=user,
            biz_type="daily_digest", prompt_version=prompts.feature_version("daily_digest"),
            json_mode=True, max_tokens=500,
        )
        parsed = json.loads(raw.strip().removeprefix("```json").removesuffix("```").strip())
        summary = str(parsed.get("summary") or "").strip()
        highlights = [str(h)[:200] for h in (parsed.get("highlights") or [])[:3]]
        if not summary:
            raise ValueError("empty summary")
    except (ai_svc.AiUnavailable, ValueError, TypeError):
        return {**_fallback_summary(todos), "todos": todos}
    return {"summary": summary[:1000], "highlights": highlights, "degraded": False, "todos": todos}


def push_digest(db: Session, user: User, summary: str, highlights: list[str]) -> dict:
    """推送摘要给本人：企微凭据就绪且已绑定 → 企微；否则站内通知。通道失败不阻断。"""
    from app.modules.integration.adapters import ADAPTERS
    from app.modules.settings import service as settings_svc

    content = summary + ("\n" + "\n".join(f"· {h}" for h in highlights) if highlights else "")
    channel = "notify"
    if user.wecom_userid and settings_svc.wecom_ready(db):
        _, corp_id, agent_id, secret = settings_svc.wecom_creds(db)
        try:
            ADAPTERS["wecom"].send_message(
                user.wecom_userid, "AI 每日待办摘要",
                corp_id=corp_id, secret=secret, agent_id=agent_id,
                description=summary[:120],
            )
            channel = "wecom"
        except Exception as exc:  # noqa: BLE001 —— 外部通道失败回落站内
            logger.warning("wecom digest push failed: user=%s err=%s", user.id, exc)
    notify_svc.notify(
        db,
        [user.id],
        "AI 每日待办摘要",
        content[:2000],
        biz_type="daily_digest",
        link="/workbench",
        create_by=user.id,
    )
    return {"channel": channel}
