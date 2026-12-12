"""邮箱验证码登录 + 域名白名单自动注册（B14）。

流程：
1. `POST /auth/email-code` —— 校验总开关与域名白名单 → 60s 冷却 → 6 位验证码写 Redis（5 分钟）；
2. `POST /auth/email-login` —— 校验验证码 → 找到已登记账号直接放行；
   **未登记且开启自动注册** → 建 `sys_user`（无部门、只挂「待开通」角色、无任何菜单权限）→ 放行。

安全口径：
- 只有白名单域名（本企业专属后缀）的邮箱能走这条路 —— 外部邮箱无法借「登录即注册」刷号；
- 验证码错误 5 次即作废；发送 60s 冷却 + IP/邮箱双维限流（`app/core/ratelimit.py`）；
- **自动注册的账号没有任何菜单权限**（`pending` 角色不绑菜单），必须由管理员分配部门 / 角色后才可用；
- 登录成功仍走 `auth/service.py::_issue_tokens` 单一出口（token / 审计 / 登录日志口径与密码登录一致）。
"""

from __future__ import annotations

import hashlib
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import ratelimit
from app.core import response as R
from app.core.config import settings
from app.core.exceptions import BizException
from app.core.redis import get_redis
from app.core.security import hash_password
from app.modules.admin.models import Notify, Role, UserRole
from app.modules.auth import service as auth_svc
from app.modules.auth.models import User
from app.modules.settings import email_login as cfg
from app.modules.settings import notify

CODE_TTL_SEC = 5 * 60
SEND_COOLDOWN_SEC = 60
CODE_FAIL_LIMIT = 5
#: 自动注册账号挂的角色（种子创建，**不绑任何菜单**）—— 与 `auth/service.py::_user_out` 同源
PENDING_ROLE_CODE = auth_svc.PENDING_ROLE_CODE

_KEY_CODE = "email_login_code"
_KEY_FAIL = "email_login_fail"
_KEY_COOL = "email_login_send"


def _key(prefix: str, email: str) -> str:
    """Redis 键：邮箱哈希化（避免把用户输入直接拼进键、也避免键里出现 @）。"""
    return f"{prefix}:{hashlib.sha256(email.encode('utf-8')).hexdigest()[:32]}"


def _require_enabled(db: Session) -> None:
    if not cfg.enabled(db):
        raise BizException(R.AUTH_EMAIL_LOGIN_DISABLED, http_status=403)


def _check_domain(db: Session, email: str) -> None:
    if not cfg.domain_allowed(db, email):
        raise BizException(R.AUTH_EMAIL_DOMAIN_NOT_ALLOWED, http_status=403)


def _find_users(db: Session, email: str) -> list[User]:
    return list(db.scalars(select(User).where(User.email == email, User.deleted == 0)).all())


def send_code(db: Session, email: str, ip: str = "") -> dict:
    """发送登录验证码。返回 `{sent, cooldown, mode, target}`；非生产环境回显 `debugCode`。"""
    email = cfg.normalize_email(email)
    if not auth_svc.EMAIL_RE.fullmatch(email):
        raise BizException(R.GENERIC_PARAM, "邮箱格式不正确")
    _require_enabled(db)
    _check_domain(db, email)
    ratelimit.guard(
        "auth_email_code",
        ip=ip,
        account=email,
        limit_ip=10,
        limit_account=5,
        window_sec=60,
        message="验证码发送过于频繁，请稍后再试",
    )

    r = get_redis()
    if r.get(_key(_KEY_COOL, email)):
        raise BizException(R.AUTH_MFA_SEND_TOO_OFTEN, http_status=429)
    r.setex(_key(_KEY_COOL, email), SEND_COOLDOWN_SEC, "1")

    code = f"{secrets.randbelow(1000000):06d}"
    r.setex(_key(_KEY_CODE, email), CODE_TTL_SEC, code)
    r.delete(_key(_KEY_FAIL, email))

    mode = notify.send_email(
        db,
        email,
        "登录验证码",
        f"您的登录验证码为 {code}，{CODE_TTL_SEC // 60} 分钟内有效。如非本人操作请忽略。",
    )
    audit(
        db,
        user_id=None,
        module="auth",
        action="email_login_send",
        detail={"target": auth_svc.mask_email(email), "mode": mode},
        ip=ip,
    )
    db.commit()
    out: dict = {
        "sent": True,
        "cooldown": SEND_COOLDOWN_SEC,
        "mode": mode,
        "target": auth_svc.mask_email(email),
    }
    if settings.is_dev:
        out["debugCode"] = code  # 仅非生产环境回显，生产（ENV=prod）绝不返回
    return out


def _consume_code(email: str, code: str) -> None:
    """校验并一次性消费验证码；错 5 次即作废本次验证码（必须重新发送）。"""
    r = get_redis()
    stored = r.get(_key(_KEY_CODE, email))
    if not stored:
        raise BizException(R.AUTH_EMAIL_CODE_INVALID, "请先获取验证码", http_status=400)
    if not secrets.compare_digest(str(stored), code.strip()):
        fail_key = _key(_KEY_FAIL, email)
        n = r.incr(fail_key)
        r.expire(fail_key, CODE_TTL_SEC)
        if n >= CODE_FAIL_LIMIT:
            r.delete(_key(_KEY_CODE, email))
            r.delete(fail_key)
            raise BizException(R.AUTH_EMAIL_CODE_INVALID, "错误次数过多，请重新获取验证码", http_status=400)
        raise BizException(R.AUTH_EMAIL_CODE_INVALID, http_status=400)
    r.delete(_key(_KEY_CODE, email))
    r.delete(_key(_KEY_FAIL, email))


def _unique_username(db: Session, email: str) -> str:
    base = email[:64]
    if db.scalar(select(User.id).where(User.username == base)) is None:
        return base
    for _ in range(5):
        candidate = f"{base[:55]}_{secrets.token_hex(4)}"
        if db.scalar(select(User.id).where(User.username == candidate)) is None:
            return candidate
    raise BizException(R.GENERIC_SYSTEM, "无法生成唯一登录名，请联系管理员")


def _notify_admins(db: Session, user: User) -> None:
    """给超管发站内通知：有新账号自助注册、等待开通。失败不阻断注册。"""
    try:
        admins = db.scalars(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                Role.code == "super",
                Role.deleted == 0,
                Role.status == "enabled",
                UserRole.deleted == 0,
                User.deleted == 0,
                User.status == "enabled",
            )
        ).all()
        for admin in admins:
            db.add(
                Notify(
                    user_id=admin.id,
                    title="新账号自助注册，待开通权限",
                    content=f"{user.name or user.username}（{user.email}）通过邮箱验证码首次登录，请分配部门与角色。",
                    biz_type="sys_user",
                    biz_id=user.id,
                    link="/admin/users",
                )
            )
    except Exception:  # noqa: BLE001 —— 通知失败不影响注册本身
        pass


def _auto_register(db: Session, email: str, ip: str) -> User:
    """建「待开通」账号：无部门、无菜单权限、随机不可用口令（只能用验证码登录，直到管理员设密）。"""
    user = User(
        username=_unique_username(db, email),
        password_hash=hash_password(secrets.token_urlsafe(32)),
        name=email.split("@", 1)[0],
        dept_id=None,
        dept_name="",
        email=email,
        status="enabled",
    )
    db.add(user)
    db.flush()
    role = db.scalar(select(Role).where(Role.code == PENDING_ROLE_CODE, Role.deleted == 0))
    if role is not None:
        db.add(UserRole(user_id=user.id, role_id=role.id))
    audit(
        db,
        user_id=user.id,
        module="auth",
        action="email_auto_register",
        detail={"email": auth_svc.mask_email(email), "role": PENDING_ROLE_CODE},
        ip=ip,
    )
    if cfg.notify_admins(db):
        _notify_admins(db, user)
    return user


def login(db: Session, email: str, code: str, ip: str = "", ua: str = "", remember: bool = False) -> dict:
    """验证码登录；未登记的白名单邮箱在开启自动注册时「登录即注册」。"""
    email = cfg.normalize_email(email)
    if not auth_svc.EMAIL_RE.fullmatch(email):
        raise BizException(R.GENERIC_PARAM, "邮箱格式不正确")
    _require_enabled(db)
    _check_domain(db, email)
    ratelimit.guard(
        "auth_email_login",
        ip=ip,
        account=email,
        limit_ip=20,
        limit_account=10,
        window_sec=60,
        message="登录尝试过于频繁，请稍后再试",
    )

    users = _find_users(db, email)
    if len(users) > 1:
        raise BizException(R.AUTH_EMAIL_AMBIGUOUS, http_status=409)
    if not users and not cfg.auto_register(db):
        raise BizException(R.AUTH_EMAIL_NOT_REGISTERED, http_status=403)

    _consume_code(email, code)

    user = users[0] if users else _auto_register(db, email, ip)
    if user.status != "enabled":
        audit(db, user_id=user.id, module="auth", action="login_denied", detail={"reason": user.status}, ip=ip)
        auth_svc._login_log(db, user.username, 0, reason=user.status, ip=ip, ua=ua)
        db.commit()
        raise BizException(R.AUTH_FORBIDDEN, http_status=401)
    if not users:
        db.commit()  # 先把新账号与通知落库，再走统一发 token 出口
    return auth_svc._issue_tokens(db, user, user.username, ip, ua, remember)
