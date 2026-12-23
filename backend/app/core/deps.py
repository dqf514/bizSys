"""FastAPI 依赖：当前用户 / 权限点校验。

P1-52 权限码缓存口径（保守方案）：

- `user.perm_codes` 是 **property**，每次访问都遍历 `role.menus` 重建集合；`require_any_perm`
  旧实现对**每个 code 各求值一次**（`any(code in user.perm_codes for code in codes)`），
  N 个 code 就是 N 次重建。672 处 `require_perm` / `require_any_perm` 调用全部受影响。
- 现在统一走 `user_perms()`：**请求内 memo（`db.info`，随 session 生命周期）+ 进程内短 TTL 缓存**。
  请求内 memo 零陈旧风险；跨请求 TTL 默认 5 秒（可用环境变量 `PERM_CACHE_TTL_SECONDS`
  调小或置 0 关闭），用来砍掉每请求 3 条 SQL（user + roles + menus 两条 selectin）。
- **TODO（需要清单外改动）**：`sys_user` 加 `perm_version` 列，改角色/菜单时自增，
  缓存 key 变成 `user_id + perm_version`，即可做到零陈旧 + 长 TTL；再配 Redis 兜底跨 worker。

**分层（P2）**：`core` 是最底层，不应该在**模块级**反向依赖 `app.modules.*`。
`User` 模型因此改为**函数内导入**，对外类型标注用 `Any` + duck typing
（只需要 `id` / `deleted` / `status` / `role_codes` / `perm_codes`）。
`SUPER_ROLE` 是全站共享常量，定义在本模块（`common/notify.py` 等也从这里取，
不再各自硬编码 `"super"`）。
"""

import os
import time
from typing import Any

import jwt as pyjwt
from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.db import get_db
from app.core.exceptions import BizException
from app.core.security import decode_token

#: 超管角色码 —— 绕过所有权限点。全站唯一定义处（勿再硬编码 "super"）。
SUPER_ROLE = "super"

# 跨请求权限缓存 TTL（秒）。0 = 只做请求内 memo（零陈旧，代价是每请求 3 条 SQL）。
try:
    _PERM_CACHE_TTL = float(os.getenv("PERM_CACHE_TTL_SECONDS", "5") or 0)
except ValueError:
    _PERM_CACHE_TTL = 5.0

# user_id -> (写入时刻, (role_codes, perm_codes))
_perm_cache: dict[int, tuple[float, tuple[frozenset[str], frozenset[str]]]] = {}


def invalidate_perm_cache(user_id: int | None = None) -> None:
    """失效权限缓存（改角色 / 改菜单授权 / 停用用户时调用；user_id=None 全清）。"""
    if user_id is None:
        _perm_cache.clear()
    else:
        _perm_cache.pop(int(user_id), None)


def _bearer(authorization: str | None) -> str:
    if not authorization:
        raise BizException(R.AUTH_UNAUTHORIZED, http_status=401) from None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise BizException(R.AUTH_UNAUTHORIZED, http_status=401) from None
    return token


def get_current_user(
    request: Request,
    authorization: str | None = Header(None),
    x_api_key: str | None = Header(None, alias="X-API-Key"),
    db: Session = Depends(get_db),
) -> Any:
    from app.modules.auth.models import User  # 函数内导入：core 不在模块级依赖业务模型

    # 0.54.0：X-API-Key 优先于 Bearer；有效期 / 状态 / 频率在服务层校验。
    if x_api_key:
        from app.modules.admin import api_keys as api_key_svc

        principal = api_key_svc.authenticate(db, x_api_key)
        # 先记录上下文，限流拒绝（429）也要进入调用历史
        request.state.api_key_ctx = {
            "id": principal.key.id,
            "name": principal.key.name,
            "ownerId": principal.key.owner_id,
        }
        api_key_svc.check_rate_limit(principal)
        db.info["_auth_user"] = principal
        return principal

    token = _bearer(authorization)
    try:
        payload = decode_token(token, "access")
    except pyjwt.ExpiredSignatureError:
        raise BizException(R.AUTH_UNAUTHORIZED, "登录已过期", http_status=401) from None
    except pyjwt.InvalidTokenError:
        raise BizException(R.AUTH_UNAUTHORIZED, http_status=401) from None

    user = db.get(User, int(payload["sub"]))
    if not user or user.deleted:
        raise BizException(R.AUTH_UNAUTHORIZED, http_status=401) from None
    if user.status == "locked":
        raise BizException(R.AUTH_LOCKED, http_status=401)
    if user.status != "enabled":
        raise BizException(R.AUTH_FORBIDDEN, http_status=403)
    db.info["_auth_user"] = user
    return user


def user_perms(user: Any, db: Session) -> frozenset[str]:
    """权限点集合（请求内 memo + 进程内短 TTL 缓存）。

    两级：
    1. `db.info["_perm_codes"]` —— 同一请求内只算一次（同一 session 多次依赖注入/多次
       `require_any_perm` 共享），**零陈旧**；
    2. 进程内 `_perm_cache`（默认 5s TTL）—— 砍掉每请求 roles + menus 两条 selectin。
       代价是权限撤销最长 5 秒生效；置 `PERM_CACHE_TTL_SECONDS=0` 可关闭。
    """
    # API Key 主体：权限只来自 Key 自身授权，**不能走按 user.id 的缓存**（会与归属账号串权限）
    if getattr(user, "is_api_key", False):
        return frozenset(user.perm_codes)

    memo = db.info.get("_perm_codes")
    if memo is not None and memo[0] == user.id:
        return memo[1]

    now = time.monotonic()
    hit = _perm_cache.get(user.id)
    if hit is not None and _PERM_CACHE_TTL > 0 and now - hit[0] < _PERM_CACHE_TTL:
        roles, perms = hit[1]
    else:
        roles = frozenset(user.role_codes)
        perms = frozenset(user.perm_codes)
        if _PERM_CACHE_TTL > 0:
            _perm_cache[user.id] = (now, (roles, perms))
    db.info["_role_codes"] = (user.id, roles)
    db.info["_perm_codes"] = (user.id, perms)
    return perms


def user_roles(user: Any, db: Session) -> frozenset[str]:
    """启用角色码集合（与 `user_perms` 同一套缓存口径）。"""
    if getattr(user, "is_api_key", False):
        return frozenset(user.role_codes)
    user_perms(user, db)  # 一次算齐 roles + perms 并写入两级缓存
    memo = db.info.get("_role_codes")
    if memo is not None and memo[0] == user.id:
        return memo[1]
    return frozenset(user.role_codes)


def require_perm(code: str):
    """权限依赖工厂：require_perm('contract:create')。超管角色绕过。"""

    def _checker(
        user: Any = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> Any:
        if SUPER_ROLE in user_roles(user, db):
            return user
        if code in user_perms(user, db):
            return user
        raise BizException(R.AUTH_FORBIDDEN, f"缺少权限：{code}", http_status=403)

    return _checker


def require_any_perm(*codes: str):
    """任一权限点满足即可（如菜单树同时服务菜单管理与角色授权两个入口）。超管角色绕过。"""

    def _checker(
        user: Any = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> Any:
        if SUPER_ROLE in user_roles(user, db):
            return user
        # 旧实现对每个 code 各求值一次 perm_codes（N 次重建集合），这里只取一次
        perms = user_perms(user, db)
        if any(code in perms for code in codes):
            return user
        raise BizException(R.AUTH_FORBIDDEN, f"缺少权限：{'|'.join(codes)}", http_status=403)

    return _checker

