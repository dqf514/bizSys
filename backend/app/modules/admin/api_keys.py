"""后台 API Key 管理（0.54.0）。

- 发放：生成 `bsk_` 前缀的随机密钥，**只存 sha256 哈希 + 可见前缀**，明文只在创建 /
  轮换响应中返回一次；
- 权限：显式配置 `permissions`（权限码数组，支持 `prefix:*` 与 `*`），不继承归属账号角色；
- 限流：每分钟 / 每天两档（Redis 固定窗口，0 = 不限）；
- 调用历史：每次通过 API Key 的请求写 `sys_api_key_call_log`（只追加），并回写
  `last_used_at / last_used_ip`；
- 认证：`X-API-Key` 头由 `core.deps.get_current_user` 解析；返回的主体会被包装成
  `ApiKeyPrincipal`：`role_codes` 为空（`*` 除外），`perm_codes` 为 Key 的授权集合。
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime
from typing import Any

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import recycle
from app.core import response as R
from app.core.client_ip import client_ip
from app.core.exceptions import BizException
from app.modules.admin.models import ApiKey, ApiKeyCallLog, Menu
from app.modules.auth.models import User

KEY_PREFIX = "bsk_"
PREFIX_LEN = 12  # 可见前缀：bsk_ + 8 位
MAX_PERMISSIONS = 200
STATUSES = ("enabled", "disabled")
UNSET = object()


def hash_key(raw: str) -> str:
    return hashlib.sha256((raw or "").strip().encode("utf-8")).hexdigest()


def generate_key() -> tuple[str, str, str]:
    """返回 `(raw_key, key_hash, key_prefix)`。"""
    raw = KEY_PREFIX + secrets.token_urlsafe(32)
    return raw, hash_key(raw), raw[:PREFIX_LEN]


def _load_permissions(row: ApiKey) -> list[str]:
    try:
        data = json.loads(row.permissions or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [str(x) for x in data if str(x).strip()]


def _fmt(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


def _is_expired(row: ApiKey) -> bool:
    return bool(row.expires_at and row.expires_at <= datetime.now())


def key_out(row: ApiKey, created_by_name: str = "") -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "keyPrefix": row.key_prefix,
        "ownerId": row.owner_id,
        "ownerName": row.owner_name,
        "permissions": _load_permissions(row),
        "rateLimitPerMinute": int(row.rate_limit_per_minute or 0),
        "rateLimitPerDay": int(row.rate_limit_per_day or 0),
        "status": row.status,
        "expired": _is_expired(row),
        "expiresAt": _fmt(row.expires_at),
        "lastUsedAt": _fmt(row.last_used_at),
        "lastUsedIp": row.last_used_ip or "",
        "remark": row.remark or "",
        "createdByName": created_by_name,
        "createTime": _fmt(row.create_time),
        "updateTime": _fmt(row.update_time),
    }


def _catalog_codes(db: Session) -> list[str]:
    cache = db.info.get("_api_key_catalog")
    if cache is not None:
        return cache
    rows = db.scalars(
        select(Menu.permission).where(Menu.deleted == 0, Menu.permission != "").distinct()
    ).all()
    codes = sorted({str(x) for x in rows if x})
    db.info["_api_key_catalog"] = codes
    return codes


def _scope_allowed(scope: str, code: str) -> bool:
    if scope == "*" or scope == code:
        return True
    return scope.endswith(":*") and code.startswith(scope[:-1])


def _issuer_super(issuer: Any) -> bool:
    return "super" in list(getattr(issuer, "role_codes", None) or ())


def _issuer_perms(issuer: Any, db: Session) -> set[str]:
    from app.core.deps import user_perms

    return set(user_perms(issuer, db))


def normalize_permissions(db: Session, raw: Any, issuer: Any) -> list[str]:
    """校验并规范化授权范围：只允许目录里存在的权限码 / 合法通配；非超管只能授予自己已有的权限。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BizException(R.ADMIN_API_KEY_INVALID, "permissions 必须是权限码数组")
    if len(raw) > MAX_PERMISSIONS:
        raise BizException(R.ADMIN_API_KEY_INVALID, f"权限码最多 {MAX_PERMISSIONS} 个")

    catalog = set(_catalog_codes(db))
    supers = _issuer_super(issuer)
    own_perms = set() if supers else _issuer_perms(issuer, db)
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        scope = str(item or "").strip()
        if not scope:
            continue
        if len(scope) > 64:
            raise BizException(R.ADMIN_API_KEY_INVALID, f"权限码过长：{scope[:40]}…")
        if scope in seen:
            continue
        seen.add(scope)
        if scope == "*":
            if not supers and "*" not in own_perms:
                raise BizException(R.ADMIN_API_KEY_INVALID, "只有超管或拥有 * 权限的主体可以授予全部权限")
            out.append(scope)
            continue
        if scope.endswith(":*"):
            prefix = scope[:-1]
            matched = [c for c in catalog if c.startswith(prefix)]
            if not matched:
                raise BizException(R.ADMIN_API_KEY_INVALID, f"未知的权限前缀：{scope}")
            if not supers:
                missing = [c for c in matched if c not in own_perms]
                if missing:
                    raise BizException(R.ADMIN_API_KEY_INVALID, f"不能授予自身没有的权限：{scope}")
            out.append(scope)
            continue
        if scope not in catalog:
            raise BizException(R.ADMIN_API_KEY_INVALID, f"未知的权限码：{scope}")
        if not supers and scope not in own_perms:
            raise BizException(R.ADMIN_API_KEY_INVALID, f"不能授予自身没有的权限：{scope}")
        out.append(scope)
    return out


def permissions_catalog(db: Session, issuer: Any) -> dict:
    """可授予权限目录（超管看全部；其他主体只看到自己拥有的权限）。"""
    labels: dict[str, str] = {}
    for perm, name, title_key in db.execute(
        select(Menu.permission, Menu.name, Menu.title_key)
        .where(Menu.deleted == 0, Menu.permission != "")
        .order_by(Menu.id)
    ).all():
        code = str(perm or "").strip()
        if not code or code in labels:
            continue
        labels[code] = str(title_key or name or code)
    supers = _issuer_super(issuer)
    own = None if supers else _issuer_perms(issuer, db)
    items = [
        {"code": code, "label": labels[code]}
        for code in sorted(labels)
        if own is None or code in own
    ]
    wildcard = supers or (own is not None and "*" in own)
    return {"items": items, "wildcardAllowed": bool(wildcard)}


def _parse_expires(value: Any, *, existing: datetime | None = None) -> datetime | None:
    """解析过期时间：空串/None 表示不过期；支持 `YYYY-MM-DD HH:mm:ss` / ISO / 纯日期（当日 23:59:59）。"""
    if value is UNSET:
        return existing
    if value in (None, ""):
        return None
    text = str(value).strip().replace("T", " ")
    try:
        if len(text) == 10:
            dt = datetime.strptime(text, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
        elif len(text) == 19:
            dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        else:
            dt = datetime.fromisoformat(text).replace(tzinfo=None)
    except ValueError as exc:
        raise BizException(R.ADMIN_API_KEY_INVALID, "过期时间格式不正确") from exc
    return dt


def _check_rate_value(value: Any, *, label: str, maximum: int = 100000) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError) as exc:
        raise BizException(R.ADMIN_API_KEY_INVALID, f"{label}必须是整数") from exc
    if n < 0 or n > maximum:
        raise BizException(R.ADMIN_API_KEY_INVALID, f"{label}需在 0~{maximum} 之间（0 = 不限）")
    return n


def _resolve_owner(db: Session, owner_id: int | None, current: User) -> User:
    if owner_id is None:
        return current
    owner = db.get(User, int(owner_id))
    if owner is None or owner.deleted:
        raise BizException(R.ADMIN_API_KEY_INVALID, "归属账号不存在")
    if owner.status != "enabled":
        raise BizException(R.ADMIN_API_KEY_INVALID, "归属账号未启用")
    return owner


def create_key(db: Session, payload: Any, current: User) -> tuple[dict, str]:
    name = (getattr(payload, "name", "") or "").strip()
    if not name:
        raise BizException(R.ADMIN_API_KEY_INVALID, "请填写 API Key 名称")
    if len(name) > 64:
        raise BizException(R.ADMIN_API_KEY_INVALID, "名称不能超过 64 个字符")
    owner = _resolve_owner(db, getattr(payload, "owner_id", None), current)
    perms = normalize_permissions(db, getattr(payload, "permissions", None), current)
    rate_min = _check_rate_value(getattr(payload, "rate_limit_per_minute", 60), label="每分钟调用上限")
    rate_day = _check_rate_value(getattr(payload, "rate_limit_per_day", 0), label="每天调用上限", maximum=10000000)
    expires_at = _parse_expires(getattr(payload, "expires_at", None))
    if expires_at and expires_at <= datetime.now():
        raise BizException(R.ADMIN_API_KEY_INVALID, "过期时间必须晚于当前时间")
    raw, key_hash, key_prefix = generate_key()
    row = ApiKey(
        name=name,
        key_prefix=key_prefix,
        key_hash=key_hash,
        owner_id=owner.id,
        owner_name=owner.name or owner.username,
        permissions=json.dumps(perms, ensure_ascii=False),
        rate_limit_per_minute=rate_min,
        rate_limit_per_day=rate_day,
        status="enabled",
        expires_at=expires_at,
        remark=str(getattr(payload, "remark", "") or "")[:255],
        create_by=getattr(current, "id", None),
        update_by=getattr(current, "id", None),
    )
    db.add(row)
    db.flush()
    return key_out(row, getattr(current, "name", "") or ""), raw


def update_key(db: Session, row: ApiKey, payload: Any, current: User) -> dict:
    fields = getattr(payload, "model_fields_set", set())
    if "name" in fields:
        name = (getattr(payload, "name", "") or "").strip()
        if not name:
            raise BizException(R.ADMIN_API_KEY_INVALID, "请填写 API Key 名称")
        if len(name) > 64:
            raise BizException(R.ADMIN_API_KEY_INVALID, "名称不能超过 64 个字符")
        row.name = name
    if "owner_id" in fields:
        owner = _resolve_owner(db, getattr(payload, "owner_id", None), current)
        row.owner_id = owner.id
        row.owner_name = owner.name or owner.username
    if "permissions" in fields:
        perms = normalize_permissions(db, getattr(payload, "permissions", None), current)
        row.permissions = json.dumps(perms, ensure_ascii=False)
    if "rate_limit_per_minute" in fields:
        row.rate_limit_per_minute = _check_rate_value(
            getattr(payload, "rate_limit_per_minute", None), label="每分钟调用上限"
        )
    if "rate_limit_per_day" in fields:
        row.rate_limit_per_day = _check_rate_value(
            getattr(payload, "rate_limit_per_day", None), label="每天调用上限", maximum=10000000
        )
    if "expires_at" in fields:
        expires_at = _parse_expires(getattr(payload, "expires_at", None))
        if expires_at and expires_at <= datetime.now():
            raise BizException(R.ADMIN_API_KEY_INVALID, "过期时间必须晚于当前时间")
        row.expires_at = expires_at
    if "status" in fields:
        status = str(getattr(payload, "status", "") or "").strip()
        if status not in STATUSES:
            raise BizException(R.ADMIN_API_KEY_INVALID, "状态只能是 enabled / disabled")
        row.status = status
    if "remark" in fields:
        row.remark = str(getattr(payload, "remark", "") or "")[:255]
    row.update_by = getattr(current, "id", None)
    row.update_time = datetime.now()
    db.flush()
    return key_out(row)


def rotate_key(db: Session, row: ApiKey, current: User) -> tuple[dict, str]:
    raw, key_hash, key_prefix = generate_key()
    row.key_hash = key_hash
    row.key_prefix = key_prefix
    row.update_by = getattr(current, "id", None)
    row.update_time = datetime.now()
    db.flush()
    return key_out(row), raw


def delete_key(db: Session, row: ApiKey, current: User) -> None:
    recycle.soft_delete(
        db,
        ApiKey,
        row,
        user=current,
        module="admin",
        resource="ApiKey",
        cascade=[],
    )


def find_for_update(db: Session, kid: int) -> ApiKey:
    row = db.get(ApiKey, int(kid))
    if row is None or row.deleted:
        raise BizException(R.ADMIN_API_KEY_NOT_FOUND, "API Key 不存在", http_status=404)
    return row


def log_call(request: Request, ctx: dict, status_code: int, duration_ms: int) -> None:
    """写调用历史 + 更新最近使用信息（独立 session，失败不影响主响应）。"""
    from app.core.db import SessionLocal

    db = SessionLocal()
    try:
        key_id = int(ctx.get("id") or 0)
        now = datetime.now()
        ip = client_ip(request)
        row = db.get(ApiKey, key_id)
        if row is not None:
            row.last_used_at = now
            row.last_used_ip = ip[:64]
        db.add(
            ApiKeyCallLog(
                api_key_id=key_id,
                api_key_name=str(ctx.get("name") or "")[:64],
                owner_id=ctx.get("ownerId"),
                method=str(request.method or "")[:10],
                path=str(request.url.path or "")[:255],
                status_code=int(status_code or 0),
                duration_ms=max(0, int(duration_ms or 0)),
                client_ip=ip[:64],
                user_agent=str(request.headers.get("user-agent") or "")[:255],
                trace_id=str(getattr(request.state, "trace_id", "") or "")[:32],
            )
        )
        db.commit()
    finally:
        db.close()


def list_logs(db: Session, key_id: int, query_params: Any, page: Any) -> tuple[list[ApiKeyCallLog], int]:
    from app.common.filters import apply_list_filters

    stmt = select(ApiKeyCallLog).where(ApiKeyCallLog.api_key_id == key_id)
    stmt, total = apply_list_filters(
        stmt,
        ApiKeyCallLog,
        query_params,
        db,
        page,
        search_cols=["path", "method", "client_ip", "trace_id"],
        filter_cols={"method", "status_code"},
        range_cols={"create_time"},
        sort_cols={"create_time", "duration_ms", "status_code", "id"},
        default_sort=("create_time", "desc"),
        include_deleted=True,
    )
    rows = list(db.scalars(stmt).all())
    return rows, total


# ---------------------------------------------------------------------------
# 认证
# ---------------------------------------------------------------------------


class ApiKeyPrincipal:
    """API Key 请求主体：对外伪装成归属用户，但权限只来自 Key 自身授权。"""

    is_api_key = True

    def __init__(self, user: User, key: ApiKey, scopes: tuple[str, ...], expanded: tuple[str, ...]):
        self._user = user
        self.key = key
        self.api_key_id = key.id
        self.api_key_name = key.name
        self._scopes = scopes
        self._expanded = expanded

    @property
    def role_codes(self) -> list[str]:
        # 只有显式授予 `*` 的 Key 才享有超管旁路；绝不继承归属用户的角色
        return ["super"] if "*" in self._scopes else []

    @property
    def perm_codes(self) -> list[str]:
        return list(self._expanded)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._user, name)

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"<ApiKeyPrincipal user={self._user.id} key={self.key.id}>"


def _expand_scopes(scopes: list[str], catalog: list[str]) -> tuple[str, ...]:
    out: set[str] = set()
    for scope in scopes:
        if scope == "*":
            out.add("*")
            out.update(catalog)
        elif scope.endswith(":*"):
            prefix = scope[:-1]
            out.add(scope)
            out.update(c for c in catalog if c.startswith(prefix))
        else:
            out.add(scope)
    return tuple(sorted(out))


def authenticate(db: Session, raw_key: str) -> ApiKeyPrincipal:
    """解析并校验 `X-API-Key`：无效 / 停用 / 过期 / 归属账号不可用一律 20021。"""
    token = (raw_key or "").strip()
    if not token:
        raise BizException(R.API_KEY_INVALID, http_status=401)
    row = db.scalar(
        select(ApiKey).where(ApiKey.key_hash == hash_key(token), ApiKey.deleted == 0)
    )
    if row is None:
        raise BizException(R.API_KEY_INVALID, http_status=401)
    if row.status != "enabled":
        raise BizException(R.API_KEY_INVALID, "API Key 已停用", http_status=401)
    if row.expires_at and row.expires_at <= datetime.now():
        raise BizException(R.API_KEY_INVALID, "API Key 已过期", http_status=401)
    owner = db.get(User, int(row.owner_id))
    if owner is None or owner.deleted:
        raise BizException(R.API_KEY_INVALID, "API Key 归属账号不存在", http_status=401)
    if owner.status == "locked":
        raise BizException(R.API_KEY_INVALID, "API Key 归属账号已锁定", http_status=401)
    if owner.status != "enabled":
        raise BizException(R.API_KEY_INVALID, "API Key 归属账号未启用", http_status=401)
    scopes = tuple(_load_permissions(row))
    expanded = _expand_scopes(list(scopes), _catalog_codes(db))
    return ApiKeyPrincipal(owner, row, scopes, expanded)


def check_rate_limit(principal: ApiKeyPrincipal) -> None:
    """按 Key 维度限流（分钟 / 天固定窗口）；超限抛 20022 / HTTP 429。"""
    from app.core import ratelimit

    row = principal.key
    if int(row.rate_limit_per_minute or 0) > 0:
        if not ratelimit.hit(
            "api_key_min", "key", str(row.id), int(row.rate_limit_per_minute), 60
        ):
            raise BizException(R.API_KEY_RATE_LIMITED, http_status=429)
    if int(row.rate_limit_per_day or 0) > 0:
        if not ratelimit.hit(
            "api_key_day", "key", str(row.id), int(row.rate_limit_per_day), 86400
        ):
            raise BizException(R.API_KEY_RATE_LIMITED, http_status=429)


__all__ = [
    "ApiKeyPrincipal",
    "KEY_PREFIX",
    "authenticate",
    "check_rate_limit",
    "create_key",
    "delete_key",
    "find_for_update",
    "generate_key",
    "hash_key",
    "key_out",
    "list_logs",
    "log_call",
    "normalize_permissions",
    "permissions_catalog",
    "rotate_key",
    "update_key",
    "UNSET",
]
