"""每日自动备份调度：APScheduler 常驻线程 + Redis 日锁防多实例重复执行。

同时挂一个**独立的每日审计锚点任务**：锚点不能只依赖备份（备份可能被关闭、
可能失败、也可能被人为跳过），而 C1 的可发现性完全取决于锚点是否持续产出。

P1-30 加固（多副本安全优先）：

1. **Redis 不可用时拒绝执行** —— 旧实现 `except: pass` 掉日锁，每个副本都会各备份一份
   （N 份全量 dump + N 份磁盘占用 + 备份记录重复）。现在默认拒绝；单实例开发态可显式
   设 `BACKUP_ALLOW_NO_LOCK=1` 放行。
2. **失败释放锁** —— 旧实现抢到的锁 TTL 24h 且失败不释放，当天不再重试。
3. **失败必须告警** —— 旧实现只 `logger.exception`，无人知晓。除了 `logger.critical`
   还写一条 `sys_audit_log`（走 `app.common.audit`，独立 session，不受备份事务影响）。
4. **`shutdown(wait=True)`** —— `wait=False` 不等在跑的任务，可能留下半个备份文件。
"""

import logging
import os
from datetime import datetime

from app.core.db import SessionLocal
from app.modules.maintenance import service as svc

logger = logging.getLogger("bizsys.backup")

JOB_ID = "daily_backup"
ANCHOR_JOB_ID = "daily_audit_anchor"
_LOCK_TTL = 24 * 3600

_scheduler = None


def _allow_no_lock() -> bool:
    """单实例开发态显式放行（多副本部署**不要**打开）。"""
    from app.core.config import settings

    return bool(settings.backup_allow_no_lock)


def _acquire_daily_lock(prefix: str) -> tuple[str | None, bool]:
    """抢日锁。返回 (lock_key, 是否抢到)。

    Redis 不可用时返回 (None, False) —— 调用方据此拒绝执行，除非显式放行。
    """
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
    """失败告警：critical 日志 + 写 sys_audit_log（独立 session，失败不阻断）。"""
    logger.critical("调度任务失败：%s %s", action, detail)
    try:
        from app.common import audit as audit_svc

        db = SessionLocal()
        try:
            audit_svc.record(
                db,
                user_id=None,
                module="maintenance",
                action=action,
                biz_type="scheduler",
                detail=detail,
            )
            db.commit()
        finally:
            db.close()
    except Exception:  # noqa: BLE001 告警本身失败不得再抛
        logger.exception("写入调度失败告警失败：%s", action)


def _run_daily() -> None:
    """到点执行：Redis SET NX 抢日锁，抢到才备份（多实例部署只跑一份）。"""
    lock_key, acquired = _acquire_daily_lock("backup:daily")
    if not acquired:
        if lock_key is None and _allow_no_lock():
            logger.warning("BACKUP_ALLOW_NO_LOCK 生效：无锁执行每日备份（仅单实例开发态安全）")
        else:
            return
    db = SessionLocal()
    try:
        info = svc.do_backup(db, kind="auto")
        logger.info("每日备份完成：%s (%s bytes)", info["name"], info["size"])
    except Exception:  # noqa: BLE001
        logger.exception("每日备份失败")
        _alert("daily_backup_failed", {"date": datetime.now().strftime("%Y-%m-%d")})
        # 失败必须释放锁，否则当天不再重试（TTL 24h）
        _release_lock(lock_key)
    finally:
        db.close()


def _run_daily_anchor() -> None:
    """每日锚定审计链（与备份解耦：备份关掉/失败时锚点仍要产出）。"""
    lock_key, acquired = _acquire_daily_lock("audit:anchor:daily")
    if not acquired:
        if lock_key is None and _allow_no_lock():
            logger.warning("BACKUP_ALLOW_NO_LOCK 生效：无锁执行每日锚点（仅单实例开发态安全）")
        else:
            return
    db = SessionLocal()
    try:
        from app.common import audit as audit_svc

        anchor = audit_svc.write_anchor(db)
        db.commit()
        logger.info("每日审计锚点已写入：seq=%s", anchor.get("seq"))
    except Exception:  # noqa: BLE001
        logger.exception("每日审计锚点写入失败")
        db.rollback()
        _alert("daily_anchor_failed", {"date": datetime.now().strftime("%Y-%m-%d")})
        _release_lock(lock_key)
    finally:
        db.close()


def _schedule(scheduler, time_str: str) -> None:
    hh, mm = time_str.split(":")
    scheduler.add_job(
        _run_daily,
        trigger="cron",
        hour=int(hh),
        minute=int(mm),
        id=JOB_ID,
        replace_existing=True,
    )


def _schedule_anchor(scheduler) -> None:
    """锚点任务固定在 03:17（避开整点备份窗口），不随备份开关变化。"""
    scheduler.add_job(
        _run_daily_anchor,
        trigger="cron",
        hour=3,
        minute=17,
        id=ANCHOR_JOB_ID,
        replace_existing=True,
    )


def start() -> None:
    """应用启动时调用（幂等）：启用才挂每日备份；锚点任务始终挂。"""
    global _scheduler
    if _scheduler is not None:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler

        db = SessionLocal()
        try:
            out = svc.settings_out(db)
        finally:
            db.close()
        _scheduler = BackgroundScheduler(daemon=True)
        if out["backup"]["enabled"]:
            _schedule(_scheduler, out["backup"]["time"])
        _schedule_anchor(_scheduler)
        _scheduler.start()
        logger.info("备份调度器已启动（enabled=%s）", out["backup"]["enabled"])
    except Exception:  # noqa: BLE001 调度器失败不影响主服务
        logger.exception("备份调度器启动失败")
        _scheduler = None


def reschedule(time_str: str, enabled: bool) -> None:
    """设置变更后重排任务。"""
    if _scheduler is None:
        return
    try:
        if enabled:
            _schedule(_scheduler, time_str)
        else:
            _scheduler.remove_job(JOB_ID)
    except Exception:  # noqa: BLE001
        logger.exception("备份任务重排失败")


def shutdown() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            # P1-30④：wait=True 等在跑的任务结束，否则可能留下半个备份文件
            _scheduler.shutdown(wait=True)
        except Exception:  # noqa: BLE001
            logger.exception("备份调度器关闭失败")
        _scheduler = None
