"""EHS 域的流转守卫（模型中心 0.38.0）。

守卫签名 `(db, obj, user, values) -> 拦截原因 | None`（见 `common/transitions.py`）。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session


def witness_required(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """销毁单执行销毁时必须有见证人。

    **只看已存储的行**：`witness` 不在这条边的 `need` 里 —— `apply_transition` 只把 `need`
    字段写回对象，请求里偷带一个 `witness` 不会落库；放行它等于「执行时填了、库里是空的」，
    事后翻单据看不出谁在场见证。要补见证人就走编辑接口落库（销毁单批准后仍可编辑见证人）。
    """
    if str(getattr(obj, "witness", "") or "").strip():
        return None
    return "销毁不可逆，执行销毁前必须先在单据里登记见证人"
