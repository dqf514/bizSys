"""单据写入的公共小工具（模型中心 0.36.0 起）。

只放**无业务含义**的三件事：写回字段、乐观锁自增 + flush、唯一键判重、路径防穿越。
取号 / 引用校验 / 状态机 / 删除保护都在各域 service 里显式写 —— 这里不碰业务规则。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import BizException


def apply_values(row: Any, values: dict[str, Any], user: Any, *, is_new: bool = False) -> None:
    """把校验过的 `{列名: 值}` 写回行，并维护审计列。"""
    for key, value in values.items():
        if key in ("id", "version"):
            continue
        setattr(row, key, value)
    if is_new:
        row.create_by = user.id
    row.update_by = user.id


def bump(db: Session, row: Any) -> None:
    """编辑后自增乐观锁并 flush。

    `SessionLocal(autoflush=False)`：同一事务里改过的值要显式 `flush()` 才被后续 SELECT 看见。
    """
    row.version = int(row.version or 0) + 1
    db.flush()


def assert_unique(
    db: Session, model: Any, col: str, value: str, *, code: int, label: str, exclude_id: int = 0
) -> None:
    """单列唯一（只看未软删的行）。冲突抛 `code`。"""
    column = getattr(model, col)
    stmt = select(model.id).where(column == value, model.deleted == 0)
    if exclude_id:
        stmt = stmt.where(model.id != exclude_id)
    if db.scalar(stmt):
        raise BizException(code, f"{label}「{value}」已存在")


def check_relative_path(path: str, *, code: int, label: str) -> None:
    """文件路径必须是相对路径、不含 `..`（防目录穿越）。空值跳过。"""
    if not path:
        return
    if path.startswith(("/", "\\")) or ".." in path.replace("\\", "/").split("/"):
        raise BizException(code, f"{label}必须是不含 .. 的相对路径")
