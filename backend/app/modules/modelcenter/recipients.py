"""收件人解析（按权限点 / 角色反查）—— 联动通知的统一入口。

规格来源里「待办 / 通知」的收件人是**取角色下第一个活跃用户**（`db.query(User).filter(
role_code == x).first()`）。那有两个问题：① 同角色多人的时候另一个人永远收不到；② 角色是
业务概念、权限点才是授权口径 —— 管理员给某个角色加了「质量判定」权限却忘了建对应角色时，
按角色找的人就是错的。

所以这里一律**按权限点反查**（`sys_user_role` → `sys_role_menu` → `sys_menu`），取**全部**
有该权限点的启用用户，再走 `app/common/notify.py::notify()`（全站唯一通知写入口，
0.33.0 起有源码扫描用例守这条 —— **不要**在别处直接 new 通知模型并 `db.add`）。
（docstring 里也不要写出模型构造式：扫描用例按字面量匹配该构造式判定违规。）

超管（`role_code=super`）由 `users_with_perm` 一并补齐 —— 与 `core/deps.py` 的绕过口径一致。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.notify import notify, users_with_perm
from app.modules.admin.models import Role, UserRole
from app.modules.auth.models import User


def resolve_by_perm(db: Session, perm: str) -> list[int]:
    """拥有该权限点的全部启用用户 id（含超管）。"""
    return users_with_perm(db, perm)


def resolve_by_role(db: Session, role_code: str) -> list[int]:
    """该角色下的全部启用用户 id（角色码口径，仅在确实要「按岗位找人」时用）。"""
    if not role_code:
        return []
    rows = db.execute(
        select(User.id)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            Role.code == role_code,
            Role.deleted == 0,
            Role.status == "enabled",
            User.deleted == 0,
            User.status == "enabled",
        )
    ).all()
    return [r[0] for r in rows]


def notify_by_perm(
    db: Session,
    perm: str,
    title: str,
    content: str,
    *,
    biz_type: str = "",
    biz_id: int | None = None,
    link: str = "",
    exclude_user_id: int | None = None,
    create_by: int | None = None,
) -> int:
    """给「有该权限点的所有人」发站内通知，返回实际写入条数。"""
    targets = resolve_by_perm(db, perm)
    if not targets:
        return 0
    return notify(
        db,
        targets,
        title,
        content,
        biz_type=biz_type,
        biz_id=biz_id,
        link=link,
        exclude_user_id=exclude_user_id,
        create_by=create_by,
    )


def notify_by_role(
    db: Session,
    role_code: str,
    title: str,
    content: str,
    *,
    biz_type: str = "",
    biz_id: int | None = None,
    link: str = "",
    exclude_user_id: int | None = None,
    create_by: int | None = None,
) -> int:
    """给该角色下的所有人发站内通知，返回实际写入条数。"""
    targets = resolve_by_role(db, role_code)
    if not targets:
        return 0
    return notify(
        db,
        targets,
        title,
        content,
        biz_type=biz_type,
        biz_id=biz_id,
        link=link,
        exclude_user_id=exclude_user_id,
        create_by=create_by,
    )
