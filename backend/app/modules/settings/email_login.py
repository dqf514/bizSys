"""邮箱验证码登录 + 域名白名单自动注册的配置（B14）。

配置落 `sys_config`，写入即生效（与「流程与事件开关」同一口径）：

| 键 | 含义 |
| --- | --- |
| `auth.email_login.enabled` | 总开关：关闭时登录页不显示邮箱页签，接口一律 20016 |
| `auth.email_login.domains` | 允许的企业邮箱后缀（逗号 / 分号 / 换行分隔，如 `hmvic.cn`） |
| `auth.email_login.auto_register` | 未注册邮箱是否「登录即注册」（关闭时仅已登记邮箱可登录） |
| `auth.email_login.notify_admins` | 自动注册后是否给超管发站内通知 |

**域名白名单是安全边界**：只有本企业专属后缀的邮箱才能用验证码登录，
避免外部邮箱借「登录即注册」批量刷号。域名单独存一条配置，
不与 `msg.email.*`（发信通道）混在一起 —— 后者决定「能不能发出邮件」，
这里决定「谁的邮箱可以登录」。
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.settings.service import flag, get_value, set_value

KEY_ENABLED = "auth.email_login.enabled"
KEY_DOMAINS = "auth.email_login.domains"
KEY_AUTO_REGISTER = "auth.email_login.auto_register"
KEY_NOTIFY_ADMINS = "auth.email_login.notify_admins"

#: 域名后缀：字母数字 + 连字符，至少两级（如 `hmvic.cn`），不接受 `@` 前缀与通配符
_DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")

MAX_DOMAINS = 20
MAX_DOMAIN_LEN = 128


def normalize_email(email: str) -> str:
    """邮箱统一小写 + 去空白（登录标识必须大小写不敏感，否则同一个人会有两个账号）。"""
    return (email or "").strip().lower()


def parse_domains(raw: str) -> list[str]:
    """把「逗号 / 分号 / 空白 / 换行」分隔的域名字符串解析成去重后的后缀列表。"""
    out: list[str] = []
    for part in re.split(r"[,;\s]+", raw or ""):
        d = part.strip().lower().lstrip("@").strip(".")
        if d and d not in out:
            out.append(d)
    return out


def domains(db: Session) -> list[str]:
    return parse_domains(get_value(db, KEY_DOMAINS))


def enabled(db: Session) -> bool:
    return flag(db, KEY_ENABLED, False)


def auto_register(db: Session) -> bool:
    return flag(db, KEY_AUTO_REGISTER, False)


def notify_admins(db: Session) -> bool:
    return flag(db, KEY_NOTIFY_ADMINS, True)


def domain_of(email: str) -> str:
    return normalize_email(email).rpartition("@")[2]


def domain_allowed(db: Session, email: str) -> bool:
    """邮箱后缀是否在白名单内（按**完整后缀**匹配，`a.hmvic.cn` 也算 `hmvic.cn`）。"""
    d = domain_of(email)
    if not d:
        return False
    return any(d == item or d.endswith("." + item) for item in domains(db))


def out(db: Session) -> dict:
    return {
        "enabled": enabled(db),
        "autoRegister": auto_register(db),
        "notifyAdmins": notify_admins(db),
        "domains": domains(db),
    }


def update(db: Session, body, user_id: int) -> dict:
    """整体保存：未传的键保持不变；开启登录但没有任何域名 → 拒绝（否则白名单形同虚设）。"""
    if body.enabled is not None:
        set_value(db, KEY_ENABLED, "1" if body.enabled else "0", user_id, "邮箱验证码登录总开关")
    if body.auto_register is not None:
        set_value(
            db,
            KEY_AUTO_REGISTER,
            "1" if body.auto_register else "0",
            user_id,
            "邮箱验证码登录：未注册邮箱登录即注册",
        )
    if body.notify_admins is not None:
        set_value(db, KEY_NOTIFY_ADMINS, "1" if body.notify_admins else "0", user_id, "自动注册后通知管理员")
    if body.domains is not None:
        cleaned: list[str] = []
        for raw in body.domains:
            d = (raw or "").strip().lower().lstrip("@").strip(".")
            if not d:
                continue
            if len(d) > MAX_DOMAIN_LEN or not _DOMAIN_RE.fullmatch(d):
                raise BizException(R.GENERIC_PARAM, f"域名后缀不合法：{d}")
            if d not in cleaned:
                cleaned.append(d)
        if len(cleaned) > MAX_DOMAINS:
            raise BizException(R.GENERIC_PARAM, f"最多配置 {MAX_DOMAINS} 个域名后缀")
        set_value(db, KEY_DOMAINS, ",".join(cleaned), user_id, "邮箱验证码登录允许的域名后缀")
    db.flush()
    if enabled(db) and not domains(db):
        raise BizException(R.GENERIC_PARAM, "启用邮箱验证码登录前必须至少配置一个企业邮箱域名后缀")
    return out(db)
