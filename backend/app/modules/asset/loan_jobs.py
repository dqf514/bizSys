"""工具与计量仪器借用临期/逾期每日扫描（G-06 提醒闭环）。

复用 `modelcenter/scheduler.py` 每日调度（08:00 主扫描后执行）或手动触发端点；
通知去重：事项中心按借用单 ID 幂等防重，站内推送额外用 Redis 日标记保证同一借用单每天最多提醒一次。
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import notify as notify_svc
from app.modules.asset.models import ToolLoan
from app.modules.opsitem import service as ops_svc
from app.modules.settings import service as settings_svc

logger = logging.getLogger("bizsys.asset.loan_jobs")


def _daily_push_once(loan_id: int, day_str: str) -> bool:
    try:
        from app.core.redis import get_redis

        return bool(get_redis().set(f"tool_loan:remind:{loan_id}:{day_str}", "1", nx=True, ex=86400))
    except Exception:  # noqa: BLE001
        return False


def scan_tool_loan_reminders(db: Session) -> dict:
    today = date.today()
    today_s = today.strftime("%Y%m%d")
    remind_days = int(settings_svc.number(db, "asset.tool.remind_days", 3))
    soon_cutoff = today + timedelta(days=max(remind_days, 0))

    rows = list(
        db.scalars(
            select(ToolLoan).where(
                ToolLoan.status == "borrowed",
                ToolLoan.due_date.is_not(None),
                ToolLoan.deleted == 0,
            )
        ).all()
    )
    overdue_cnt = 0
    soon_cnt = 0
    for loan in rows:
        due = loan.due_date
        if due is None:
            continue
        target_label = "计量仪器" if (loan.target_type or "tool") == "instrument" else "工具"
        if due < today:
            overdue_cnt += 1
            assignee = loan.borrower_id
            uname = loan.borrower_name or ""
            ops_svc.ensure_item(
                db,
                item_type="tool_overdue",
                dedupe_key=f"{loan.id}",
                title=f"{target_label}逾期未归还：{loan.tool_name}（{loan.loan_no}）",
                content=(
                    f"{target_label}「{loan.tool_name}」（单号 {loan.loan_no}）应于 {due.isoformat()} 归还，"
                    f"已逾期 {(today - due).days} 天。关联任务：{loan.task_no or '未关联'}，请及时归还或联系库房延期。"
                ),
                biz_type="tool_loan",
                biz_id=loan.id,
                biz_no=loan.loan_no or "",
                priority="high",
                assignee_id=assignee,
                assignee_name=uname,
                link="/asset/tools",
                quantity=float((today - due).days),
                notify=False,
            )
            if _daily_push_once(loan.id, today_s) and assignee:
                notify_svc.notify(
                    db,
                    [assignee],
                    f"{target_label}逾期催还：{loan.tool_name}",
                    f"您的{target_label}「{loan.tool_name}」已超期 {(today - due).days} 天未归还，请尽快归还库房。",
                    biz_type="tool_loan",
                    biz_id=loan.id,
                    link="/asset/tools",
                )
        elif due <= soon_cutoff:
            soon_cnt += 1
            left_days = max((due - today).days, 0)
            ops_svc.ensure_item(
                db,
                item_type="tool_borrow_return",
                dedupe_key=f"soon:{loan.id}",
                title=f"{target_label}借用临期提醒：{loan.tool_name}（剩 {left_days} 天）",
                content=(
                    f"{target_label}「{loan.tool_name}」将于 {due.isoformat()} 到期归还，"
                    f"关联任务 {loan.task_no or '-'}。",
                ),
                biz_type="tool_loan",
                biz_id=loan.id,
                biz_no=loan.loan_no or "",
                priority="normal",
                assignee_id=loan.borrower_id,
                assignee_name=loan.borrower_name or "",
                link="/asset/tools",
                notify=False,
            )
            if _daily_push_once(loan.id, today_s) and loan.borrower_id:
                notify_svc.notify(
                    db,
                    [loan.borrower_id],
                    f"{target_label}临期归还提醒：{loan.tool_name}",
                    f"「{loan.tool_name}」将于 {due.isoformat()} 到期，请按期归还。",
                    biz_type="tool_loan",
                    biz_id=loan.id,
                    link="/asset/tools",
                )
    return {"overdue": overdue_cnt, "dueSoon": soon_cnt, "scanned": len(rows)}
