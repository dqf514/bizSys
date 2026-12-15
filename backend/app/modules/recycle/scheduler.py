"""回收站自动清理调度（0.53.0）：每日凌晨把**已过保留期**的条目彻底删除。

形态与 `modelcenter/scheduler.py` / `maintenance/scheduler.py` 同口径：

1. **Redis 不可用即拒绝执行**（fail-closed；单实例开发态可 `BACKUP_ALLOW_NO_LOCK=1` 放行，
   与备份 / 扫描调度共用同一个开关，不另造）；
2. **失败释放锁**（否则当天不再重试）；
3. **失败必须告警**：`logger.critical` + 独立 session 写 `sys_audit_log`；
4. `start()` 吞异常 —— 调度器挂了不影响主服务。
"""

from __future__ import annotations

import logging
from datetime import datetime

from app.core.db import SessionLocal

logger = logging.getLogger("bizsys.recycle.scheduler")

JOB_ID = "recycle_daily_purge"
_LOCK_TTL = 24 * 3600

#: 每日清理时间（本地时区，cron）—— 凌晨 03:20，避开备份与扫描
PURGE_HOUR = 3
PURGE_MINUTE = 20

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
        logger.critical("Redis 不可用，无法抢日锁 %s —— 多副本部署下拒绝执行", lock_key, exc_info=True)
        return None, False


def _release_lock(lock_key: str | None) -> None:
    if not lock_key:
        return
    try:
        from app.core.redis import get_redis

        get_redis().delete(lock_key)
    except Exception:  # noqa: BLE001
        logger.warning("释放日锁失败：%s", lock_key, exc_info=True)


def _alert(action: str, detail: dict) -> None:
    logger.critical("回收站调度任务失败：%s %s", action, detail)
    try:
        from app.common import audit as audit_svc

        db = SessionLocal()
        try:
            audit_svc.record(
                db, user_id=None, module="recycle", action=action, biz_type="scheduler", detail=detail
            )
            db.commit()
        finally:
            db.close()
    except Exception:  # noqa: BLE001
        logger.exception("写入调度失败告警失败：%s", action)


def run_daily() -> dict | None:
    """跑一遍超期清理并提交；未执行（没抢到锁）返回 None。"""
    lock_key, acquired = _acquire_daily_lock("recycle:purge:daily")
    if not acquired:
        if lock_key is None and _allow_no_lock():
            logger.warning("BACKUP_ALLOW_NO_LOCK 生效：无锁执行回收站清理（仅单实例开发态安全）")
        else:
            return None

    from app.modules.recycle import jobs

    db = SessionLocal()
    try:
        result = jobs.purge_expired(db)
        db.commit()
        logger.info(
            "回收站清理完成：扫描 %s / 清除 %s / 失败 %s",
            result["scanned"],
            result["purged"],
            len(result["failed"]),
        )
        return result
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("回收站清理失败")
        _alert("recycle_daily_purge_failed", {"date": datetime.now().strftime("%Y-%m-%d")})
        _release_lock(lock_key)
        return None
    finally:
        db.close()


def start() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler

        _scheduler = BackgroundScheduler(daemon=True)
        _scheduler.add_job(
            run_daily,
            trigger="cron",
            hour=PURGE_HOUR,
            minute=PURGE_MINUTE,
            id=JOB_ID,
            replace_existing=True,
        )
        _scheduler.start()
        logger.info("回收站清理调度器已启动（每日 %02d:%02d）", PURGE_HOUR, PURGE_MINUTE)
    except Exception:  # noqa: BLE001
        logger.exception("回收站清理调度器启动失败")
        _scheduler = None


def shutdown() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown(wait=True)
        except Exception:  # noqa: BLE001
            logger.exception("回收站清理调度器关闭失败")
        _scheduler = None
