"""集成队列后台异步执行调度器（G-08）：每分钟轻量消费 queued 任务。

- Redis 短锁 `intg:worker:tick`（TTL 50s）防多副本同一分钟重复执行，行级 `FOR UPDATE SKIP LOCKED` 二次兜底。
- 测试环境通过环境变量 `BIZSYS_DISABLE_INTG_WORKER=1` 关闭（`tests/conftest.py` 默认设置），绝不后台偷跑测试数据。
- 可在 `sys_config` 设置 `integration.worker.enabled=false` 动态关闭。
"""

from __future__ import annotations

import logging
import os

from app.core.db import SessionLocal
from app.core.redis import get_redis

logger = logging.getLogger("bizsys.integration.worker")
_scheduler = None
LOCK_KEY = "intg:worker:tick"


def start() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    if os.environ.get("BIZSYS_DISABLE_INTG_WORKER") == "1":
        logger.info("BIZSYS_DISABLE_INTG_WORKER=1，集成后台 worker 未启动")
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler

        _scheduler = BackgroundScheduler(daemon=True)
        _scheduler.add_job(_tick, trigger="interval", seconds=60, id="intg_queue_worker", replace_existing=True)
        _scheduler.start()
        logger.info("集成队列异步执行器已启动（每 60s 轮询）")
    except Exception:  # noqa: BLE001
        logger.exception("集成队列调度器启动失败（不影响主服务）")
        _scheduler = None


def shutdown() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown(wait=False)
        except Exception:  # noqa: BLE001
            pass
        _scheduler = None


def _tick() -> dict | None:
    from app.modules.settings import service as settings_svc

    db = SessionLocal()
    try:
        if not settings_svc.flag(db, "integration.worker.enabled", True):
            return None
    except Exception:  # noqa: BLE001
        return None
    finally:
        db.close()

    locked = False
    try:
        locked = bool(get_redis().set(LOCK_KEY, "1", nx=True, ex=50))
    except Exception:  # noqa: BLE001 — Redis 不可用时靠行级 SKIP LOCKED 保护单实例仍可跑
        locked = True
    if not locked:
        return None
    try:
        from app.modules.integration.executor import run_queued_jobs

        res = run_queued_jobs(20)
        if any(res.values()):
            logger.info("集成队列后台执行结果：%s", res)
        return res
    finally:
        try:
            get_redis().delete(LOCK_KEY)
        except Exception:  # noqa: BLE001
            pass
