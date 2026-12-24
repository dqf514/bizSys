"""系统管理业务：菜单树、角色授权、偏好、账号创建等。"""

import json
from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy import update as sa_update
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.core.security import hash_password
from app.modules.admin.models import Menu, Role, RoleMenu, UserPref, UserRole
from app.modules.admin.org import sync_primary_membership
from app.modules.auth.models import User


def _menu_node(m: Menu) -> dict:
    return {
        "id": m.id,
        "parentId": m.parent_id,
        "name": m.name,
        "titleKey": m.title_key,
        "path": m.path,
        "componentKey": m.component_key,
        "icon": m.icon,
        "permission": m.permission,
        "menuType": m.menu_type,
        "sort": m.sort,
        "visible": m.visible,
    }


def menu_tree_all(db: Session, include_buttons: bool = False) -> list[dict]:
    menus = db.scalars(select(Menu).where(Menu.deleted == 0).order_by(Menu.sort, Menu.id)).all()
    if not include_buttons:
        menus = [m for m in menus if m.menu_type != "button"]
    return _build_tree(menus)


def menu_tree_for_user(db: Session, user: User) -> list[dict]:
    """按用户角色过滤后的可见菜单树（dir/menu，不含按钮）。

    角色通常只挂叶子菜单（按钮/页面），目录节点未必勾选；
    这里自动补齐被授权菜单的全部祖先目录，保证树形分组完整，
    避免叶子节点因找不到父级而被提升为根节点、平铺展示。
    """
    if "super" in user.role_codes:
        menus = db.scalars(
            select(Menu).where(Menu.deleted == 0, Menu.visible == 1).order_by(Menu.sort, Menu.id)
        ).all()
        return _build_tree([m for m in menus if m.menu_type != "button"])
    menu_ids = set(
        db.scalars(
            select(RoleMenu.menu_id)
            .join(Role, Role.id == RoleMenu.role_id)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(
                UserRole.user_id == user.id,
                Role.status == "enabled",
                Role.deleted == 0,
                RoleMenu.deleted == 0,
            )
        ).all()
    )
    if not menu_ids:
        return []
    all_menus = db.scalars(
        select(Menu).where(Menu.deleted == 0, Menu.visible == 1).order_by(Menu.sort, Menu.id)
    ).all()
    by_id = {m.id: m for m in all_menus}
    keep = set(menu_ids)
    for mid in menu_ids:
        node = by_id.get(mid)
        while node and node.parent_id and node.parent_id not in keep:
            keep.add(node.parent_id)
            node = by_id.get(node.parent_id)
    menus = [m for m in all_menus if m.id in keep and m.menu_type != "button"]
    return _build_tree(menus)


def all_menu_paths(db: Session) -> list[str]:
    """全部菜单路由路径（不过滤权限）：前端据此区分 404（路径不存在）与 403（无权限）。"""
    rows = db.scalars(
        select(Menu.path).where(Menu.deleted == 0, Menu.menu_type == "menu", Menu.path.isnot(None), Menu.path != "")
    ).all()
    return sorted(set(rows))


def _build_tree(menus: list[Menu]) -> list[dict]:
    nodes = {m.id: {**_menu_node(m), "children": []} for m in menus}
    roots = []
    for m in menus:
        node = nodes[m.id]
        parent = nodes.get(m.parent_id) if m.parent_id else None
        if parent is not None and parent is not node:
            parent["children"].append(node)
        else:
            roots.append(node)
    return roots


def bump_user_perm_version(db: Session, user_id: int) -> None:
    """递增指定用户的权限版本号并清当前进程本地缓存（跨 worker 靠版本号自然隔离）。"""
    from app.core.deps import invalidate_perm_cache

    db.execute(
        sa_update(User)
        .where(User.id == user_id)
        .values(perm_version=func.coalesce(User.perm_version, 0) + 1)
        .execution_options(synchronize_session=False)
    )
    invalidate_perm_cache(user_id)


def bump_role_users_perm_version(db: Session, role_id: int) -> None:
    from app.core.deps import invalidate_perm_cache

    subq = select(UserRole.user_id).where(UserRole.role_id == role_id, UserRole.deleted == 0)
    db.execute(
        sa_update(User)
        .where(User.id.in_(subq))
        .values(perm_version=func.coalesce(User.perm_version, 0) + 1)
        .execution_options(synchronize_session=False)
    )
    invalidate_perm_cache()


def bump_all_perm_versions(db: Session) -> None:
    from app.core.deps import invalidate_perm_cache

    db.execute(
        sa_update(User)
        .where(User.deleted == 0)
        .values(perm_version=func.coalesce(User.perm_version, 0) + 1)
        .execution_options(synchronize_session=False)
    )
    invalidate_perm_cache()


def set_role_menus(db: Session, role_id: int, menu_ids: list[int]) -> None:
    db.execute(delete(RoleMenu).where(RoleMenu.role_id == role_id))
    for mid in menu_ids:
        db.add(RoleMenu(role_id=role_id, menu_id=mid))
    bump_role_users_perm_version(db, role_id)


def role_menu_ids(db: Session, role_id: int) -> list[int]:
    return list(db.scalars(select(RoleMenu.menu_id).where(RoleMenu.role_id == role_id, RoleMenu.deleted == 0)).all())


# ---------------- 角色授予的提权守卫（P1-2） ----------------

SUPER_ROLE_CODE = "super"  # 与 app/core/deps.py::SUPER_ROLE 同值（此处不 import，避免循环依赖）


def role_codes_of(db: Session, role_ids: list[int]) -> set[str]:
    """这些 role_id 对应的角色码（已删角色不算）。"""
    if not role_ids:
        return set()
    rows = db.scalars(select(Role.code).where(Role.id.in_(role_ids), Role.deleted == 0)).all()
    return set(rows)


def assert_can_grant_roles(db: Session, role_ids: list[int], operator: User | None) -> None:
    """授予角色前的提权校验。

    历史漏洞：`POST/PUT /admin/users` 的 `role_ids` **零校验**，`set_user_roles` 直接
    写库。持 `admin:user:edit`（biz 级管理员）的人可以给自己挂 `super` 角色 —— 而
    `app/core/deps.py::require_perm` 对 `super` 是**全绕过**，等于一次请求拿到全站权限。

    规则：
    - 目标角色集合含 `super` → 调用者**必须本身是 super**；
    - `operator is None`（如 HR 入职生效这类系统内部调用）→ **不允许授予 super**；
    - role_ids 里的 id 必须真实存在（否则 `sys_user_role` 会写入悬空外键）。
    """
    if not role_ids:
        return
    ids = [int(r) for r in role_ids]
    codes = role_codes_of(db, ids)
    found = db.scalars(select(Role.id).where(Role.id.in_(ids), Role.deleted == 0)).all()
    missing = sorted(set(ids) - {int(i) for i in found})
    if missing:
        raise BizException(R.GENERIC_PARAM, f"角色不存在：{missing}")
    if SUPER_ROLE_CODE in codes:
        caller_codes = getattr(operator, "role_codes", ()) or ()
        if SUPER_ROLE_CODE not in caller_codes:
            raise BizException(
                R.AUTH_FORBIDDEN,
                "只有超级管理员可以授予超级管理员角色",
                http_status=403,
            )


def set_user_roles(db: Session, user_id: int, role_ids: list[int], operator: User | None = None) -> None:
    """整体覆盖用户角色。

    `operator` 缺省 = None → 按「非超管」处理（拒绝授予 super），这样任何忘记传
    调用者的内部路径都是安全的默认值。
    """
    assert_can_grant_roles(db, role_ids, operator)
    db.execute(delete(UserRole).where(UserRole.user_id == user_id))
    for rid in role_ids:
        db.add(UserRole(user_id=user_id, role_id=rid))
    bump_user_perm_version(db, user_id)


def user_role_ids(db: Session, user_id: int) -> list[int]:
    return list(db.scalars(select(UserRole.role_id).where(UserRole.user_id == user_id, UserRole.deleted == 0)).all())


def create_user_account(
    db: Session,
    *,
    username: str,
    name: str,
    password: str,
    dept_id: int | None = None,
    dept_name: str = "",
    mobile: str = "",
    email: str = "",
    role_ids: list[int] | None = None,
    employee_no: str = "",
    hire_date: date | None = None,
    status: str = "enabled",
    operator_id: int | None = None,
    operator: User | None = None,
) -> User:
    """创建系统账号（`admin/router.py::create_user` 与 HR 入职生效共用）。

    **只 flush 不 commit** —— 事务边界在调用方（人事生效必须与档案变更同事务）。

    登录名重复直接抛 `ADMIN_USERNAME_EXISTS`，由调用方决定转成什么业务错误。

    `operator` 传调用者对象时才会做角色授予的提权校验；缺省 None = 按非超管处理
    （HR 入职生效不允许给新账号挂 super）。
    """
    if db.scalar(select(User).where(User.username == username, User.deleted == 0)):
        raise BizException(R.ADMIN_USERNAME_EXISTS, f"登录名已存在：{username}")
    u = User(
        username=username,
        password_hash=hash_password(password),
        name=name,
        dept_id=dept_id,
        dept_name=dept_name,
        mobile=mobile,
        email=email,
        status=status,
        employee_no=employee_no,
        hire_date=hire_date,
        create_by=operator_id,
    )
    db.add(u)
    db.flush()
    sync_primary_membership(db, u)
    set_user_roles(db, u.id, role_ids or [], operator=operator)
    db.flush()
    return u


PREF_KEY_MAX = 32
PREF_VALUE_MAX = 1024


def upsert_prefs(db: Session, user_id: int, prefs: dict[str, str]) -> None:
    """写用户偏好。

    唯一约束是 `(user_id, pref_key)`（**不含 `deleted`**）—— 原实现按 `deleted == 0` 查，
    遇到同键的软删行就查不到 → 直接 `db.add` → 唯一键冲突 500。这里**不过滤软删**，
    命中软删行就复活它。长度校验在服务端兜底（`PrefIn` 本身没有任何约束，
    写超长会变成 DataError 而不是业务错误）。
    """
    for k, v in prefs.items():
        if not k or len(k) > PREF_KEY_MAX or len(v) > PREF_VALUE_MAX:
            raise BizException(R.ADMIN_PREF_INVALID, f"偏好不合法：{k[:32]}")
        row = db.scalar(select(UserPref).where(UserPref.user_id == user_id, UserPref.pref_key == k))
        if row:
            row.pref_value = v
            row.deleted = 0
        else:
            db.add(UserPref(user_id=user_id, pref_key=k, pref_value=v))


# ---------------- 角色导航预设（N2：默认展开分区 + 默认常用页） ----------------
#
# 刻意**不**放进 `RoleIn`：`PUT /admin/roles/{rid}` 是 setattr 全量覆盖，
# 前端漏传字段会被重置成默认值。预设单独落 `sys_config`（key = `nav.preset.<role_code>`），
# 全员共享、个人可再改（个人偏好优先，见前端 useNavZones / useShortcuts）。

NAV_PRESET_KEY_PREFIX = "nav.preset."
NAV_PRESET_MAX_FAVORITES = 20
#: `sys_config.key` 是 String(64)
_NAV_PRESET_KEY_MAX = 64


def _nav_preset_key(role_code: str) -> str:
    key = f"{NAV_PRESET_KEY_PREFIX}{role_code}"
    if len(key) > _NAV_PRESET_KEY_MAX:
        raise BizException(R.ADMIN_NAV_PRESET_INVALID, f"角色编码过长：{role_code[:64]}")
    return key


def get_nav_preset(db: Session, role_code: str) -> dict:
    """读角色预设（没配过返回空预设）。脏 JSON 一律按未配置处理，不 500。"""
    from app.modules.settings.service import get_value

    raw = get_value(db, _nav_preset_key(role_code), "")
    if not raw:
        return {"openZone": "", "favorites": []}
    try:
        data = json.loads(raw)
    except ValueError:
        return {"openZone": "", "favorites": []}
    if not isinstance(data, dict):
        return {"openZone": "", "favorites": []}
    favorites = [str(p) for p in (data.get("favorites") or []) if isinstance(p, str) and p]
    return {"openZone": str(data.get("openZone") or ""), "favorites": favorites[:NAV_PRESET_MAX_FAVORITES]}


def set_nav_preset(db: Session, role_code: str, open_zone: str, favorites: list[str], user_id: int | None) -> dict:
    """写角色预设：页面路径必须是真实菜单页，分区名必须是真实顶层菜单（防手滑配错）。"""
    from app.modules.settings.service import set_value

    key = _nav_preset_key(role_code)
    paths = list(dict.fromkeys(p for p in favorites if p))
    if len(paths) > NAV_PRESET_MAX_FAVORITES:
        raise BizException(R.ADMIN_NAV_PRESET_INVALID, f"常用页最多 {NAV_PRESET_MAX_FAVORITES} 个")
    known_paths = set(all_menu_paths(db))
    unknown = [p for p in paths if p not in known_paths]
    if unknown:
        raise BizException(R.ADMIN_NAV_PRESET_INVALID, f"页面不存在：{unknown[0]}")
    if open_zone:
        top_names = set(
            db.scalars(select(Menu.name).where(Menu.parent_id.is_(None), Menu.deleted == 0, Menu.visible == 1)).all()
        )
        if open_zone not in top_names:
            raise BizException(R.ADMIN_NAV_PRESET_INVALID, f"分区不存在：{open_zone}")
    payload = {"openZone": open_zone, "favorites": paths}
    set_value(db, key, json.dumps(payload, ensure_ascii=False), user_id=user_id, remark="角色导航预设")
    return payload


def nav_preset_for_user(db: Session, user: User) -> dict:
    """合并用户**启用**角色的预设，并用该用户可见菜单过滤。

    - `openZone` 取第一个有值的角色；`favorites` 去重保序；
    - 预设里配了用户没权限的页面 / 分区**一律不下发**（角色级配置不该变成越权入口）。
    """
    open_zone = ""
    favorites: list[str] = []
    for code in user.role_codes:
        # 超长角色码写预设时已被拒（键 > 64），读侧直接跳过 —— 别让 `/auth/me` 因为一个
        # 不可能存在的预设键抛业务异常。
        if len(NAV_PRESET_KEY_PREFIX + code) > _NAV_PRESET_KEY_MAX:
            continue
        preset = get_nav_preset(db, code)
        if not open_zone and preset["openZone"]:
            open_zone = preset["openZone"]
        for p in preset["favorites"]:
            if p not in favorites:
                favorites.append(p)

    tree = menu_tree_for_user(db, user)
    visible_paths: set[str] = set()
    visible_zones: set[str] = set()
    for node in tree:
        visible_zones.add(node["name"])
        for leaf in _collect_leaf_nodes(node, []):
            if leaf.get("path"):
                visible_paths.add(leaf["path"])
    return {
        "openZone": open_zone if open_zone in visible_zones else "",
        "favorites": [p for p in favorites if p in visible_paths],
    }


def _collect_leaf_nodes(node: dict, out: list[dict]) -> list[dict]:
    """收集节点下的全部叶子菜单（目录递归）。"""
    for child in node.get("children") or []:
        if child.get("menuType") == "menu":
            out.append(child)
        else:
            _collect_leaf_nodes(child, out)
    return out
