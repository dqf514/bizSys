"""质量体系域的流转守卫（模型中心 0.37.0）。

守卫签名 `(db, obj, user, values) -> 拦截原因 | None`（见 `common/transitions.py`）。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session


def nc_handling_required(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """检验结论为不合格时，必须先填好「不合格处置」才能判定。

    **只看已存储的行**：`result` 在这条边的 `need` 里（请求带了就用请求值），
    但 `nc_handling` 不在 `need` 里 —— `apply_transition` 只把 `need` 字段写回对象，
    请求里偷带一个 `nc_handling` 不会落库，放行它等于「判定时填了、库里是空的」，
    后面按 `nc_handling` 生成 NCR 的联动（E09）就会漏单。要填处置就先走编辑接口落库。
    """
    result = str(values.get("result", getattr(obj, "result", "")) or "")
    if result != "fail":
        return None
    if str(getattr(obj, "nc_handling", "") or "").strip():
        return None
    return "检验结论为不合格时，必须先在单据里填写「不合格处置」再判定"


def capa_verify_passed(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """CAPA 未经验证通过不得结案（`verify_result` 必须是 `pass`）。"""
    if str(getattr(obj, "verify_result", "") or "") != "pass":
        return "纠正措施尚未验证通过，不能结案"
    return None
