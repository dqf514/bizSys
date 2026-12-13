"""MES 执行域的流转守卫（模型中心 0.36.0）。

守卫签名 `(db, obj, user, values) -> 拦截原因 | None`（见 `common/transitions.py`）。

`ast_calibration`（计量校准台账）由 S4 落表，所以这里的校准守卫**必须能降级**：
表不存在 / 列漂移时按「无校准数据」放行，表落地后自动生效 —— 与
`production/capacity_router.py` 读 `ast_equipment` 的 SAVEPOINT 降级同口径。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.modules.modelcenter.refs import table_exists

#: 首件判定里算「已判定」的取值（空 / pending 都算未判定）
_JUDGED = ("pass", "fail")


def calibration_valid(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """机台的计量已超期则禁止开工 / 复工 / 解冻。"""
    machine = str(getattr(obj, "machine_id", "") or "").strip()
    if not machine or not table_exists(db, "ast_calibration"):
        return None
    try:
        row = db.execute(
            sa.text(
                "SELECT 1 FROM ast_calibration WHERE asset_no = :m AND status = 'overdue' AND deleted = 0 LIMIT 1"
            ),
            {"m": machine},
        ).first()
    except Exception:  # noqa: BLE001 —— 列漂移 / 表结构未定型时降级放行，不让开工 500
        return None
    if row is not None:
        return f"设备 {machine} 的计量已超期，禁止开工；请先送检"
    return None


def first_piece_judged(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """首件未判定禁止完工（超规格增强，已拍板）。

    **只看已存储的行**：首件判定不在完工边的 `need` 里，`apply_transition` 不会把请求
    `values` 里的非 `need` 字段写回对象 —— 放行一个「只在请求里带、库里没落」的判定
    等于没判定。要判定就先走编辑接口落库，再完工。
    """
    if str(getattr(obj, "first_piece_result", "") or "") not in _JUDGED:
        return "首件检验尚未判定（合格 / 不合格），不能完工；请先完成首件判定"
    return None


def spray_permit_passed(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """喷涂放行单必须是「通过」——`need` 只保证填了，这里保证填的是通过。

    `spray_permit` 在这条边的 `need` 里，`apply_transition` 已把请求值归一进 `values`
    并会写回对象，所以这里看 `values` 优先。
    """
    value = values.get("spray_permit", getattr(obj, "spray_permit", ""))
    if str(value or "") != "pass":
        return "喷涂放行未通过，不能开始喷涂"
    return None
