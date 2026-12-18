"""审批 SLA 每日扫描调度（0.62.0，FB202612170001 §2.5 P1-5）。

形态照抄 `app/modules/asset/metrology_scheduler.py`（同一套锁 / 告警 / 启停口径），
在 `main.py` lifespan 里多启停一个调度器；**失败不影响主服务**（`start()` 吞异常）。

- 每日 **08:20** 执行（模型中心扫描 08:00、计量 08:10，错开 10 分钟）；
- Redis 日锁 `approval:timeout:daily:{YYYYMMDD}`，TTL 24h；Redis 不可用时 **fail-closed**，
  单实例开发态可复用 `BACKUP_ALLOW_NO_LOCK=1`；
- 失败释放锁 + `logger.critical` + 独立 session 写审计 `approval_timeout_scan_failed`；
- 扫描本身（`timeout.scan_overdue`）不 commit，由这里 commit。
"""

from __future__ import annotations

import logging
from datetime import datetime

from app.core.db import SessionLocal

logger = logging.getLogger("bizsys.approval.scheduler")

JOB_ID = "approval_timeout_daily"
_LOCK_TTL = 24 * 3600
SCAN_HOUR = 8
SCAN_MINUTE = 20

_scheduler = None


def _allow_no_lock() -> bool:
    from app.core.config import settings

    return bool(settings.backup_allow_no_lock)


def _acquire_daily_lock(prefix: str) -> tuple[str | None, bool]:
    lock_key = f"{prefix}:{datetime.now():%Y%m%d}"
    try:
        from app.core.redis import get_redis

        if get_redis().set(lock_key, "1", nx=True, ex=_LOCK_TTL):
            return lock_key, True
        return lock_key, False
    except Exception:  # noqa: BLE001
        logger.critical("Redis 不可用，无法抢审批 SLA 日锁 %s —— 拒绝执行", lock_key, exc_info=True)
        return None, False


def _release_lock(lock_key: str | None) -> None:
    if not lock_key:
        return
    try:
        from app.core.redis import get_redis

        get_redis().delete(lock_key)
    except Exception:  # noqa: BLE001
        logger.warning("释放审批 SLA 日锁失败：%s", lock_key, exc_info=True)


def _alert(action: str, detail: dict) -> None:
    logger.critical("审批 SLA 调度任务失败：%s %s", action, detail)
    try:
        from app.common import audit as audit_svc

        db = SessionLocal()
        try:
            audit_svc.record(
                db,
                user_id=None,
                module="approval",
                action=action,
                biz_type="scheduler",
                detail=detail,
            )
            db.commit()
        finally:
            db.close()
    except Exception:  # noqa: BLE001
        logger.exception("写入审批 SLA 调度失败告警失败：%s", action)


def run_daily() -> dict | None:
    """跑一遍超时扫描并提交；没抢到锁返回 None。"""
    lock_key, acquired = _acquire_daily_lock("approval:timeout:daily")
    if not acquired:
        if lock_key is None and _allow_no_lock():
            logger.warning("BACKUP_ALLOW_NO_LOCK 生效：无锁执行审批 SLA 扫描（仅单实例开发态安全）")
        else:
            return None

    from app.modules.approval import timeout

    db = SessionLocal()
    try:
        result = timeout.scan_overdue(db)
        db.commit()
        logger.info(
            "审批 SLA 扫描完成：滞留 %s 条 / 提醒 %s / 升级 %s / 通知 %s 人",
            result["scanned"],
            result["reminded"],
            result["escalated"],
            result["notified"],
        )
        return result
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("审批 SLA 扫描失败")
        _alert("approval_timeout_scan_failed", {"date": datetime.now().strftime("%Y-%m-%d")})
        _release_lock(lock_key)
        return None
    finally:
        db.close()


def _job() -> None:
    run_daily()


def start() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler

        _scheduler = BackgroundScheduler(daemon=True)
        _scheduler.add_job(
            _job,
            trigger="cron",
            hour=SCAN_HOUR,
            minute=SCAN_MINUTE,
            id=JOB_ID,
            replace_existing=True,
        )
        _scheduler.start()
        logger.info("审批 SLA 调度器已启动（每日 %02d:%02d）", SCAN_HOUR, SCAN_MINUTE)
    except Exception:  # noqa: BLE001
        logger.exception("审批 SLA 调度器启动失败")
        _scheduler = None


def shutdown() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown(wait=True)
        except Exception:  # noqa: BLE001
            logger.exception("审批 SLA 调度器关闭失败")
        _scheduler = None
