"""数模资产与 CAM 域的流转守卫（模型中心 0.36.0）。

守卫签名 `(db, obj, user, values) -> 拦截原因 | None`（见 `common/transitions.py`）。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

#: 刀路三项校验必须全部通过才能「校验通过」
_REQUIRED_CHECKS = (
    ("travel_limit_check", "行程校验"),
    ("collision_check", "碰撞校验"),
    ("overcut_check", "过切校验"),
)


def toolpath_checks_passed(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """行程 / 碰撞 / 过切三项必须都是 `pass`。

    规格的按钮文案写的是「校验通过（行程/碰撞/过切均为通过）」，但实现只校验「填了没」——
    本仓把文案承诺的校验真正落地：三项里任何一项是 `fail` / `unchecked` 都拦。
    """
    not_passed = [label for col, label in _REQUIRED_CHECKS if str(getattr(obj, col, "") or "") != "pass"]
    if not_passed:
        return f"以下校验尚未通过，不能标记为已校验：{'、'.join(not_passed)}"
    return None
