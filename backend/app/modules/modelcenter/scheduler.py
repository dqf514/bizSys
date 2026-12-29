"""模型中心每日扫描调度（0.39.0）：APScheduler 常驻线程 + Redis 日锁防多实例重复执行。

形态照抄 `app/modules/maintenance/scheduler.py`（同一套锁 / 告警 / 启停口径），只在
`main.py` 的 lifespan 里多启停一个调度器。**调度器失败不影响主服务**（`start()` 吞异常）。

三条口径（与备份调度一致，别改）：

1. **Redis 不可用时拒绝执行** —— 日锁是「多副本只跑一份」的唯一保证，Redis 挂了就 fail-closed；
   单实例开发态可显式设 `BACKUP_ALLOW_NO_LOCK=1` 放行（**与备份调度共用同一个开关**，不另造一个）。
2. **失败释放锁** —— 抢到的锁 TTL 24h，失败不释放就当天不再重试。
3. **失败必须告警** —— `logger.critical` + 独立 session 写一条 `sys_audit_log`
   （扫描本身的事务回滚不影响告警留痕）。

扫描本身（`modelcenter/scan.py::run_scan`）**不 commit**，由这里 commit —— 与全仓
「service 不 commit、调用方 commit」的口径一致。管理员手动触发走
`POST /modelcenter/qc/scan`（router 提交），与本调度互不干扰：
手动触发**不抢日锁**（那是「当天已经自动跑过」的语义），但同一 `(kind, ref_no, due_date)`
重复扫不会写两行（唯一键幂等）。
"""

from __future__ import annotations

import logging
from datetime import datetime

from app.core.db import SessionLocal

logger = logging.getLogger("bizsys.modelcenter.scheduler")

JOB_ID = "mc_daily_scan"
_LOCK_TTL = 24 * 3600

#: 每日扫描时间（本地时区，cron）—— 08:00 上班前把发现送到岗位手上
SCAN_HOUR = 8
SCAN_MINUTE = 0

_scheduler = None


def _allow_no_lock() -> bool:
    """单实例开发态显式放行（多副本部署**不要**打开）。

    复用 `BACKUP_ALLOW_NO_LOCK` —— 它的语义本来就是「本机单实例、无 Redis 也允许跑日任务」，
    再造一个同义开关只会让人以为两者含义不同。
    """
    from app.core.config import settings

    return bool(settings.backup_allow_no_lock)


def _acquire_daily_lock(prefix: str) -> tuple[str | None, bool]:
    """抢日锁。返回 (lock_key, 是否抢到)；Redis 不可用时返回 (None, False)。"""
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
    logger.critical("模型中心调度任务失败：%s %s", action, detail)
    try:
        from app.common import audit as audit_svc

        db = SessionLocal()
        try:
            audit_svc.record(
                db,
                user_id=None,
                module="modelcenter",
                action=action,
                biz_type="scheduler",
                detail=detail,
            )
            db.commit()
        finally:
            db.close()
    except Exception:  # noqa: BLE001 告警本身失败不得再抛
        logger.exception("写入调度失败告警失败：%s", action)


def run_daily() -> dict | None:
    """跑一遍每日扫描并提交。返回 `run_scan` 的结果；未执行（没抢到锁）时返回 None。"""
    lock_key, acquired = _acquire_daily_lock("mc:scan:daily")
    if not acquired:
        if lock_key is None and _allow_no_lock():
            logger.warning("BACKUP_ALLOW_NO_LOCK 生效：无锁执行每日扫描（仅单实例开发态安全）")
        else:
            return None

    from app.modules.modelcenter import scan as scan_svc

    db = SessionLocal()
    try:
        result = scan_svc.run_scan(db)
        db.commit()
        # G-06 工具/计量仪器借用临期与逾期扫描：独立事务包裹，不影响主扫描提交与返回值
        try:
            from app.modules.asset.loan_jobs import scan_tool_loan_reminders

            loan_res = scan_tool_loan_reminders(db)
            db.commit()
            logger.info("工具/仪器借用扫描完成：逾期 %s / 临期 %s", loan_res["overdue"], loan_res["dueSoon"])
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("工具/仪器借用逾期扫描失败（不影响主扫描结果）")
        try:
            from app.modules.asset.maint_jobs import auto_generate_maint_plans

            mp_res = auto_generate_maint_plans(db)
            db.commit()
            logger.info("设备保养预生成完成：新建 %s / 跳过 %s", mp_res["created"], mp_res["skipped"])
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("设备保养计划预生成失败（不影响主扫描结果）")
        # P4-A 外协逾期扫描（B-16：提醒与升级通知，不改项目计划日期）
        try:
            from app.modules.mes.outsourcing_ext import scan_overdue_outsourcing

            os_res = scan_overdue_outsourcing(db)
            db.commit()
            logger.info("外协逾期扫描完成：逾期 %s 单", os_res["overdue"])
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("外协逾期扫描失败（不影响主扫描结果）")
        try:
            from app.modules.crm.supplier_service import scan_supplier_cert_due

            cert_res = scan_supplier_cert_due(db)
            db.commit()
            logger.info("供应商证照临期扫描完成：临期 %s / 过期 %s", cert_res["due"], cert_res["expired"])
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("供应商证照临期扫描失败（不影响主扫描结果）")
        try:
            from app.modules.task.sample_lifecycle import scan_sample_retention_due

            sr_res = scan_sample_retention_due(db)
            db.commit()
            logger.info("样品留样到期扫描完成：命中 %s 条", sr_res["count"])
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("样品留样到期扫描失败（不影响主扫描结果）")
        try:
            from app.modules.hr.training_service import scan_training_expiry

            tr_res = scan_training_expiry(db)
            db.commit()
            logger.info("培训到期提醒扫描完成：命中 %s 条", tr_res["count"])
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("培训到期提醒扫描失败（不影响主扫描结果）")
        logger.info(
            "每日扫描完成：新增 %s 条 / 跳过 %s 条 / 通知 %s 人",
            result["created"],
            result["skipped"],
            result["notified"],
        )
        return result
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("每日扫描失败")
        _alert("mc_daily_scan_failed", {"date": datetime.now().strftime("%Y-%m-%d")})
        # 失败必须释放锁，否则当天不再重试（TTL 24h）
        _release_lock(lock_key)
        return None
    finally:
        db.close()


def _job() -> None:
    run_daily()


def start() -> None:
    """应用启动时调用（幂等）：挂每日扫描任务。失败不影响主服务。"""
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
        logger.info("模型中心扫描调度器已启动（每日 %02d:%02d）", SCAN_HOUR, SCAN_MINUTE)
    except Exception:  # noqa: BLE001 调度器失败不影响主服务
        logger.exception("模型中心扫描调度器启动失败")
        _scheduler = None


def shutdown() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown(wait=True)
        except Exception:  # noqa: BLE001
            logger.exception("模型中心扫描调度器关闭失败")
        _scheduler = None
