"""员工邀请链接令牌（0.44.0 对外免登录访客预约）。

**无状态 HMAC 签名，不建表**。邀请链接只用来**预填并锁定被访人** —— 真正的闸门
是「被访人审批」（`approval` 节点 `FORM_USER` + `approverValue="hostUserId"`）。
因此不需要可作废的邀请台账：令牌 7 天自然过期，代价是不可提前作废（可接受）。

令牌形状：`{host_user_id}.{exp_ts}.{sig}`，签名 = HMAC-SHA256(域分隔子密钥, `"{host_id}.{exp}"`)。
- 密钥走 `app/core/crypto.py::derive_key("visitor-invite")`（与 JWT / 配置密文 / 证件号密文
  **域分隔**，一处泄露不牵连其它用途）；
- 比较一律 `hmac.compare_digest`，避免时序侧信道；
- 解析失败（格式错 / 签名不符 / 已过期 / 被访人已停用）一律返回 `None`，
  调用方统一按 `VISITOR_INVITE_INVALID`(98018) 处理，**不区分具体原因**（避免探测）。
"""

from __future__ import annotations

import hashlib
import hmac
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import derive_key

DOMAIN = "visitor-invite"
#: 邀请链接默认有效期（秒）
DEFAULT_TTL = 7 * 24 * 3600


def _sign(payload: str) -> str:
    return hmac.new(derive_key(DOMAIN), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def make_token(host_user_id: int, ttl: int = DEFAULT_TTL) -> tuple[str, int]:
    """生成邀请令牌，返回 `(token, 过期时间戳)`。"""
    exp = int(time.time()) + max(60, int(ttl))
    payload = f"{int(host_user_id)}.{exp}"
    return f"{payload}.{_sign(payload)}", exp


def parse_token(token: str) -> int | None:
    """校验令牌并返回被访人 id；无效 / 过期一律 `None`。"""
    raw = (token or "").strip()
    parts = raw.split(".")
    if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    payload = f"{parts[0]}.{parts[1]}"
    if not hmac.compare_digest(_sign(payload), parts[2]):
        return None
    if int(parts[1]) <= int(time.time()):
        return None
    return int(parts[0])


def resolve_host(db: Session, token: str):
    """令牌 → 启用的被访人 `sys_user`；无效 / 停用一律 `None`。"""
    from app.modules.auth.models import User

    host_id = parse_token(token)
    if host_id is None:
        return None
    host = db.scalar(select(User).where(User.id == host_id, User.deleted == 0, User.status == "enabled"))
    return host


__all__ = ["DEFAULT_TTL", "DOMAIN", "make_token", "parse_token", "resolve_host"]
