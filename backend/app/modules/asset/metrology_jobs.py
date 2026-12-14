"""计量每日任务（B1a，0.45.0）。

**只做两件事**：计划逾期标记 + 超期自动停用。
临期 / 逾期通知由 `modelcenter/scan.py`（每日 08:00）统一发送，这里**不再发同类提醒**，
避免同一器具一天收到两条。
"""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.modules.asset import metrology_service as svc


def run_daily(db: Session, *, today: date | None = None) -> dict:
    """执行每日任务（不 commit；由调度器负责事务边界）。"""
    return svc.run_daily(db, today=today)
