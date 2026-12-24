"""FastAPI 依赖：当前用户 / 权限点校验。

权限点缓存口径（`perm_version` 版本化，多 worker 零陈旧）：

- `get_current_user` 每请求用新 session 通过 `db.get(User, sub)` 读取 `sys_user` 行，
  因此 `user.perm_version` 天然是当前数据库最新值，**无需额外 SQL**。
- 角色/角色菜单/用户角色/菜单权限码或角色状态变更时，写路径递增相关用户的 `perm_version`
  并调用 `invalidate_perm_cache` 清本进程缓存；其他 worker 下一请求读到新 `perm_version`
  自动 miss 旧缓存，跨 worker 提交即生效（不再需要 TTL 兜底陈旧窗口）。
- 三级缓存：请求内 `db.info` memo（带版本号）→ 进程内 `_perm_cache`（key 含版本号）→
  Redis 不可变版本快照（key 含 `(uid, perm_version)` 与库实例命名空间，TTL 1 天只做容量清理；
  Redis 故障自动 fail-open 回源 DB 计算，不影响鉴权）。
- API Key 主体权限只来自 Key 自身授权，完全不走按用户 id 的缓存。

**分层（P2）**：`core` 不反向依赖 `app.modules.*`（模型函数内导入，类型用 duck typing）。
`SUPER_ROLE` 是全站共享常量。
"""

import hashlib
import json
import os
import time
from typing import Any

import jwt as pyjwt
from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.config import settings
from app.core.db import get_db
from app.core.exceptions import BizException
from app.core.security import decode_token

#: 超管角色码 —— 绕过所有权限点。全站唯一定义处（勿再硬编码 "super"）。
SUPER_ROLE = "super"

# 本地进程内缓存保留时长（秒）。由于 key 含 perm_version，旧版本条目不会被命中，
# TTL 只控制本地字典容量清理而非「陈旧生效窗口」。可用环境变量覆盖或置 0 关闭本地缓存。
try:
    _PERM_CACHE_TTL = float(os.getenv("PERM_CACHE_TTL_SECONDS", "300") or 0)
except ValueError:
    _PERM_CACHE_TTL = 300.0

# Redis 快照命名空间：按 DB 连接串区分，避免多测试库共用同一 Redis 实例时按 uid 串权限
_CACHE_NS = hashlib.sha1(settings.db_url.encode("utf-8")).hexdigest()[:10]
_REDIS_SNAPSHOT_TTL = 86400

# (user_id, perm_version) -> (写入 monotonic 时刻, (role_codes, perm_codes))
_perm_cache: dict[tuple[int, int], tuple[float, tuple[frozenset[str], frozenset[str]]]] = {}


def invalidate_perm_cache(user_id: int | None = None) -> None:
    """清理当前进程权限缓存（跨 worker 一致性由 perm_version 保证，不依赖本函数）。"""
    if user_id is None:
        _perm_cache.clear()
    else:
        uid = int(user_id)
        for k in [k for k in _perm_cache if k[0] == uid]:
            _perm_cache.pop(k, None)


def _user_version(user: Any) -> int:
    return int(getattr(user, "perm_version", 0) or 0)


def _redis_snapshot_key(uid: int, ver: int) -> str:
    return f"perm:vc:{_CACHE_NS}:{uid}:{ver}"


def _redis_get_snapshot(uid: int, ver: int) -> tuple[frozenset[str], frozenset[str]] | None:
    try:
        from app.core.redis import get_redis

        raw = get_redis().get(_redis_snapshot_key(uid, ver))
        if not raw:
            return None
        obj = json.loads(raw)
        roles = frozenset(str(x) for x in obj.get("r", []))
        perms = frozenset(str(x) for x in obj.get("p", []))
        return roles, perms
    except Exception:  # noqa: BLE001 —— Redis 不可用自动回源 DB
        return None


def _redis_set_snapshot(uid: int, ver: int, roles: frozenset[str], perms: frozenset[str]) -> None:
    try:
        from app.core.redis import get_redis

        payload = json.dumps({"r": sorted(roles), "p": sorted(perms)}, ensure_ascii=False)
        get_redis().set(_redis_snapshot_key(uid, ver), payload, ex=_REDIS_SNAPSHOT_TTL)
    except Exception:  # noqa: BLE001 —— Redis 写失败不影响鉴权结果
        pass


def _store_local(uid: int, ver: int, roles: frozenset[str], perms: frozenset[str]) -> None:
    if _PERM_CACHE_TTL <= 0:
        return
    now = time.monotonic()
    # 清理同一用户旧版本条目与已过期条目，防字典随版本增长无限膨胀
    for k, (ts, _) in list(_perm_cache.items()):
        if (k[0] == uid and k[1] != ver) or (now - ts >= _PERM_CACHE_TTL):
            _perm_cache.pop(k, None)
    _perm_cache[(uid, ver)] = (now, (roles, perms))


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


def _compute_and_cache(user: Any, db: Session) -> tuple[frozenset[str], frozenset[str]]:
    uid = int(user.id)
    ver = _user_version(user)
    roles, perms = _redis_get_snapshot(uid, ver) or (None, None)
    if roles is None or perms is None:
        roles = frozenset(user.role_codes)
        perms = frozenset(user.perm_codes)
        _redis_set_snapshot(uid, ver, roles, perms)
    _store_local(uid, ver, roles, perms)
    db.info["_role_codes"] = (uid, ver, roles)
    db.info["_perm_codes"] = (uid, ver, perms)
    return roles, perms


def _cached_for(user: Any, db: Session) -> tuple[frozenset[str], frozenset[str]] | None:
    uid = int(user.id)
    ver = _user_version(user)
    now = time.monotonic()
    if _PERM_CACHE_TTL > 0:
        hit = _perm_cache.get((uid, ver))
        if hit is not None and now - hit[0] < _PERM_CACHE_TTL:
            return hit[1]
    return None


def user_perms(user: Any, db: Session) -> frozenset[str]:
    """权限点集合（请求内 memo + 本地版本化缓存 + Redis 版本快照，按 perm_version 隔离）。"""
    if getattr(user, "is_api_key", False):
        return frozenset(user.perm_codes)

    memo = db.info.get("_perm_codes")
    if memo is not None and memo[0] == user.id and len(memo) == 3 and memo[1] == _user_version(user):
        return memo[2]

    hit = _cached_for(user, db)
    if hit is not None:
        roles, perms = hit
        db.info["_role_codes"] = (user.id, _user_version(user), roles)
        db.info["_perm_codes"] = (user.id, _user_version(user), perms)
        return perms

    _, perms = _compute_and_cache(user, db)
    return perms


def user_roles(user: Any, db: Session) -> frozenset[str]:
    """启用角色码集合（与 `user_perms` 同一套缓存口径）。"""
    if getattr(user, "is_api_key", False):
        return frozenset(user.role_codes)
    user_perms(user, db)
    memo = db.info.get("_role_codes")
    if memo is not None and memo[0] == user.id and len(memo) == 3:
        return memo[2]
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
        # 同一权限集合只解析一次（memo/缓存），避免逐 code 重建 user.perm_codes
        perms = user_perms(user, db)
        if any(code in perms for code in codes):
            return user
        raise BizException(R.AUTH_FORBIDDEN, f"缺少权限：{'|'.join(codes)}", http_status=403)

    return _checker
