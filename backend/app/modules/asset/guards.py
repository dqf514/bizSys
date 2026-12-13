"""资产运维域的流转守卫（模型中心 0.37.0）。

守卫签名 `(db, obj, user, values) -> 拦截原因 | None`（见 `common/transitions.py`）。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.asset.maint_models import PlateLog
from app.modules.modelcenter.refs import table_exists


def _as_date(value: Any) -> date | None:
    """把守卫读到的值归一成 `date`。

    `apply_transition` 在 guard **之前**不做任何类型转换：请求 `values` 里是原始字符串，
    库里的列是 `date` —— 直接比较 `str < date` 会抛 TypeError（500）。这里统一归一，
    解析不了就按「没填」放行（格式错误由写入环节暴露，不该由守卫拦）。
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value).strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def maint_dates_ordered(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """保养工单的完成日期不得早于开始日期。

    `end_date` 在 `complete` 边的 `need` 里 —— 请求带了就用请求值，没带看库里已存的；
    两侧都可能是字符串或 `date`，一律先归一再比。
    """
    end = _as_date(values.get("end_date", getattr(obj, "end_date", None)))
    start = _as_date(values.get("start_date", getattr(obj, "start_date", None)))
    if end is None or start is None:
        return None
    if end < start:
        return "完成日期不能早于开始日期"
    return None


def fixture_life_ok(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """超额定使用次数的工装不得验证投用 —— 只能报废。

    `life_uses = 0` 表示不限次数，直接放行。
    """
    life = int(getattr(obj, "life_uses", 0) or 0)
    used = int(getattr(obj, "used_count", 0) or 0)
    if life <= 0 or used <= life:
        return None
    return f"工装已使用 {used} 次、超过额定 {life} 次，不能再验证投用；请报废或更换"


def turntable_plate_enabled(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """转台作业开工时，所用铸铁平台不得处于停用状态。"""
    plate = str(getattr(obj, "plate_no", "") or "").strip()
    if not plate or not table_exists(db, "ast_plate_log"):
        return None
    row = db.scalar(select(PlateLog.status).where(PlateLog.plate_no == plate, PlateLog.deleted == 0))
    if row == "disabled":
        return f"平台 {plate} 已停用，不能安排转台作业"
    return None
