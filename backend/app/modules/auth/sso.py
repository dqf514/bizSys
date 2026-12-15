"""SSO 联合认证（bizSys → MeetingRoom，单向票据 SSO）。

设计文档：``docs/sso-meetingroom-design.md``（v1.2）。核心契约：

- **不共享令牌、不共享会话**：bizSys 是身份源，发 60 秒一次性票据；
  MeetingRoom 后端拿票经服务间 ``verify`` 换身份后自开会话。
- 票据落 Redis ``sso:mr:{jti}``，``GETDEL`` 原子消费（一次性），payload 带 ``aud``
  绑定防跨系统复用。
- ``verify`` 只认 ``X-API-Key`` 服务间鉴权（0.54.0 治理：限流 / 调用历史 /
  归属账号停用即失败），**不认用户登录态** —— Bearer 与票据在本端点互斥。
- 票据值不写日志、不进审计 detail、不出现在任何列表出参（同 ``public_token`` 口径）。
"""

import json
import secrets
import time
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import ratelimit
from app.core import response as R
from app.core.exceptions import BizException
from app.core.redis import get_redis
from app.modules.auth.models import User
from app.modules.settings import service as settings_service

#: 票据受众：防「发给会议系统的票」被另一个 relying party 复用
AUD_MEETINGROOM = "meetingroom"
KEY_PREFIX = "sso:mr:"
TTL_DEFAULT = 60
TTL_MIN, TTL_MAX = 10, 300


def sso_enabled(db: Session) -> bool:
    """功能总开关（sys_config ``sso.meetingroom.enabled``，缺省关）。"""
    return settings_service.flag(db, "sso.meetingroom.enabled", False)


def sso_base_url(db: Session) -> str:
    """目标系统对外地址（sys_config ``sso.meetingroom.base_url``，服务端拼装跳转用）。"""
    return settings_service.text(db, "sso.meetingroom.base_url", "").strip().rstrip("/")


def sso_ttl(db: Session) -> int:
    return max(TTL_MIN, min(TTL_MAX, int(settings_service.number(db, "sso.meetingroom.ticket_ttl", TTL_DEFAULT))))


def issue_ticket(db: Session, user: User, ip: str = "") -> dict:
    """签发一次性 SSO 票据（仅登录端点，不另设权限码 —— 目标系统权限自治）。

    ``ssoUrl`` 只由服务端配置拼装，不接受前端传入 redirect（杜绝 open-redirect）。
    """
    if not sso_enabled(db):
        raise BizException(R.SSO_MEETINGROOM_DISABLED)
    base = sso_base_url(db)
    if not base:
        raise BizException(R.SSO_MEETINGROOM_DISABLED, "会议系统地址未配置，请联系管理员")
    ratelimit.guard("sso_ticket", account=str(user.id), limit_account=10, window_sec=60)
    ttl = sso_ttl(db)
    jti = secrets.token_urlsafe(24)
    now = int(time.time())
    payload = {
        "uid": user.id,
        "username": user.username,
        "name": user.name,
        "email": user.email or "",
        "deptName": user.dept_name or "",
        "aud": AUD_MEETINGROOM,
        "iat": now,
        "exp": now + ttl,
    }
    try:
        get_redis().set(KEY_PREFIX + jti, json.dumps(payload, ensure_ascii=False), ex=ttl)
    except Exception as exc:  # noqa: BLE001 —— Redis 不可用 fail-closed：宁可不发票也不发不可消费的票
        raise BizException(R.GENERIC_SYSTEM, "SSO 服务暂不可用，请稍后重试", http_status=503) from exc
    # 审计只记「谁签发了票」，**不记票值**（同 public_token 口径）
    audit(db, user_id=user.id, module="auth", action="sso_ticket_issue", detail={"ip": ip})
    return {
        "ticket": jti,
        "ssoUrl": f"{base}/sso/enter?ticket={jti}",
        "expireAt": datetime.fromtimestamp(now + ttl, tz=UTC).isoformat(),
    }


def verify_ticket(db: Session, ticket: str, caller: str, ip: str = "") -> dict:
    """票据换身份白名单字段（服务间端点）。原子消费：一次性，过期/已用统一 20024。"""
    token = (ticket or "").strip()
    if not token:
        raise BizException(R.SSO_TICKET_INVALID)
    ratelimit.guard("sso_verify", ip=ip, limit_ip=60, window_sec=60)
    try:
        raw = get_redis().getdel(KEY_PREFIX + token)
    except Exception as exc:  # noqa: BLE001
        raise BizException(R.GENERIC_SYSTEM, "SSO 服务暂不可用，请稍后重试", http_status=503) from exc
    if not raw:
        raise BizException(R.SSO_TICKET_INVALID)
    try:
        payload = json.loads(raw)
    except ValueError:
        raise BizException(R.SSO_TICKET_INVALID) from None
    if payload.get("aud") != AUD_MEETINGROOM:
        raise BizException(R.SSO_TICKET_INVALID)
    user = db.get(User, int(payload.get("uid") or 0))
    # 实时回库查停用/删除：撤销立即生效，不做缓存（同 B9 授权校验口径）
    if user is None or user.deleted or user.status != "enabled":
        audit(
            db,
            user_id=user.id if user else None,
            module="auth",
            action="sso_verify",
            detail={"result": "account_disabled", "ip": ip},
        )
        raise BizException(R.SSO_ACCOUNT_DISABLED)
    audit(db, user_id=user.id, module="auth", action="sso_verify", detail={"caller": caller, "ip": ip})
    return {
        "userId": user.id,
        "username": user.username,
        "name": user.name,
        "email": user.email or "",
        "deptName": user.dept_name or "",
    }