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


def asset_file_exists(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """确认入链要求**文件真实存在**（P1-11）。

    旧实现只校验 `file_path` 非空 —— 手填一个不存在的路径也能「确认入链」，
    而按钮文案写的是「确认入链（需已上传文件）」。这里按 `settings.upload_dir` 解析并校验存在，
    路径仍必须落在 `digital_asset/` 下（与下载端点同一口径）。
    """
    from pathlib import Path

    from app.core.config import settings

    rel = str(getattr(obj, "file_path", "") or values.get("file_path") or "").strip()
    if not rel:
        return "请先上传数模文件"
    base = Path(settings.upload_dir).resolve()
    path = (base / rel).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        return "数模文件不存在或已被移除，请重新上传后再确认入链"
    return None


def toolpath_checks_passed(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """行程 / 碰撞 / 过切三项必须都是 `pass`。

    规格的按钮文案写的是「校验通过（行程/碰撞/过切均为通过）」，但实现只校验「填了没」——
    本仓把文案承诺的校验真正落地：三项里任何一项是 `fail` / `unchecked` 都拦。
    """
    not_passed = [label for col, label in _REQUIRED_CHECKS if str(getattr(obj, col, "") or "") != "pass"]
    if not_passed:
        return f"以下校验尚未通过，不能标记为已校验：{'、'.join(not_passed)}"
    return None
