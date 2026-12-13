"""取号（模型中心 0.36.0 起）。

规格里「单号计数器可能被重置」（管理员在编号规则页重置序列 / 一键清空后计数归零），
取号**不能假设号段连续**：资产域为此专门做了 `asset/service.py::next_asset_no` 逐号试探。
模型中心 11 类单据同理 —— 这里统一成「取号 → 若已被未软删的行占用则再取」。

不发号的字段（刀路号 / 材料牌号等物理标识）不走这里，由各域 service 手填校验唯一性。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.services.numbering import next_no

#: 逐号试探上限（计数器落后于存量数据时，最多跳过这么多已占用号）
MAX_TRIES = 200


def next_unique_no(db: Session, biz_type: str, model: Any, col: str, *, category: str | None = None) -> str:
    """取一个**当前未被占用**的单号。

    Args:
        biz_type: 编号规则的 biz_type（`app/seeds/init_data.py::NUMBER_RULES`）。
        model / col: 判重用的模型与列名。
        category: 编号分类（如 `qms_inspection` 的 `iqc`）。
    """
    column = getattr(model, col)
    for _ in range(MAX_TRIES):
        no = next_no(db, biz_type, category)
        taken = db.scalar(select(model.id).where(column == no, model.deleted == 0))
        if not taken:
            return no
    raise BizException(R.ADMIN_NUMBER_CONFLICT, f"{biz_type} 取号失败：连续 {MAX_TRIES} 个号都已被占用")
