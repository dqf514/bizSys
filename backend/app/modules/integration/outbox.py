"""Outbox 自动登记（ADR-0002 二期 Outbox 落地）：业务事件在同事务写 `intg_job` 幂等队列，不立即外发。

未启用 / 未接通保护（R8）：`integration.unready_policy` 默认 `skip`（不入注定失败队列，只记日志），
可配置为 `queue`（排队留存但不外发，待管理员启用后再投递）。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.integration.channels import channel_capability
from app.modules.integration.models import IntgJob, IntgLink
from app.modules.settings import service as settings_svc

logger = logging.getLogger("bizsys.integration.outbox")


def enqueue(
    db: Session,
    link_key: str,
    biz_type: str,
    biz_no: str,
    payload: dict[str, Any] | str,
    *,
    direction: str = "outbound",
    idempotency_key: str = "",
    max_attempts: int = 3,
    requested_by: str = "system",
    force: bool = False,
) -> IntgJob | None:
    """同事务幂等登记一条集成任务（不 commit）。

    返回已存在或新登记的任务；按未接通策略跳过登记时返回 None（不伪造已入队）。
    """
    if not force and not settings_svc.flag(db, "integration.auto_enqueue.enabled", False):
        return None

    key = (idempotency_key or "")[:128] or None
    if key:
        existing = db.scalar(select(IntgJob).where(IntgJob.link_key == link_key, IntgJob.idempotency_key == key))
        if existing is not None:
            return existing

    link = db.scalar(select(IntgLink).where(IntgLink.link_key == link_key, IntgLink.deleted == 0))
    if link is not None and direction != link.direction and link.direction != "bidirectional":
        raise BizException(R.GENERIC_PARAM, f"连接「{link_key}」方向为 {link.direction}，不允许登记 {direction} 任务")

    cap = channel_capability(db, link_key, link)
    if not cap["usable"]:
        policy = settings_svc.get_value(db, "integration.unready_policy") or "skip"
        if policy == "queue":
            # 排队留存（不立即执行，worker 会在未启用时自动退回 queued 不消耗尝试次数）
            pass
        else:
            logger.info("集成连接 %s 未启用/未就绪（%s），按 skip 策略不登记自动外发任务", link_key, cap["reason"])
            return None

    payload_str = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    row = IntgJob(
        link_key=link_key,
        direction=direction,
        biz_type=biz_type,
        biz_no=str(biz_no or "")[:64],
        payload=payload_str,
        status="queued",
        attempt=0,
        max_attempts=max(int(max_attempts or 3), 1),
        last_error="",
        result="",
        requested_by=requested_by[:64],
        idempotency_key=key,
        next_retry_at=datetime.now(),
        create_by=0,
        update_by=0,
    )
    db.add(row)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        if key:
            dup = db.scalar(select(IntgJob).where(IntgJob.link_key == link_key, IntgJob.idempotency_key == key))
            if dup is not None:
                return dup
        raise
    return row
