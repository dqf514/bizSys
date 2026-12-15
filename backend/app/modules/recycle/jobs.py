"""回收站超期自动清理（0.53.0）。

口径（用户明确要求的三道闸门之三）：

1. 删除**先进回收站**（`recycle.soft_delete`，全站已统一）；
2. 保留期内**禁止彻底删除**（`purge_entry` 抛 30006）；
3. **只有超过保留期（30 / 90 / 180 天）的条目才会被自动移除** —— 本模块的每日任务负责。

实现要点：

- 逐条 SAVEPOINT：某一条彻底删除失败（表已改 / 钩子报错）不影响其它条目；
- 失败条目留在回收站（`status` 不变），下一次任务再试；
- **不 commit**：事务边界归调度器（与全仓「service 不 commit」一致）。
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import recycle
from app.modules.recycle.models import RecycleBin

logger = logging.getLogger("bizsys.recycle.jobs")

#: 单次最多处理多少条（避免一次任务跑太久；剩下的下次再清）
BATCH_LIMIT = 500


def purge_expired(db: Session, *, limit: int = BATCH_LIMIT) -> dict[str, Any]:
    """把**已过保留期**的回收站条目彻底删除。返回 `{scanned, purged, failed}`。"""
    now = datetime.now()
    rows = list(
        db.scalars(
            select(RecycleBin)
            .where(
                RecycleBin.deleted == 0,
                RecycleBin.status == recycle.STATUS_RECYCLED,
                RecycleBin.purge_after.is_not(None),
                RecycleBin.purge_after <= now,
            )
            .order_by(RecycleBin.purge_after, RecycleBin.id)
            .limit(limit)
        ).all()
    )
    purged = 0
    failed: list[dict] = []
    for entry in rows:
        try:
            with db.begin_nested():
                recycle.purge_entry(db, entry)
            purged += 1
        except Exception as exc:  # noqa: BLE001 —— 单条失败不阻断整批
            logger.warning("回收站条目 %s 自动清理失败：%s", entry.id, exc)
            failed.append({"id": entry.id, "table": entry.table_name, "reason": str(exc)[:200]})
    db.flush()
    return {"scanned": len(rows), "purged": purged, "failed": failed}
