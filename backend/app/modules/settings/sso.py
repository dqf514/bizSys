"""SSO 联合认证配置（bizSys → MeetingRoom）：sys_config 键 ``sso.meetingroom.*``。

开关与地址落 sys_config（运行期生效、带审计），与邮箱验证码登录 / 流程开关同惯例；
**API Key 不落这里** —— 凭证走 0.54.0 的 API Key 管理页（明文只返回一次）。
"""

from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.settings import service as svc
from app.modules.settings.schemas import SsoIn

KEY_ENABLED = "sso.meetingroom.enabled"
KEY_BASE_URL = "sso.meetingroom.base_url"
KEY_TICKET_TTL = "sso.meetingroom.ticket_ttl"

TTL_MIN, TTL_MAX = 10, 300


def out(db: Session) -> dict:
    return {
        "enabled": svc.flag(db, KEY_ENABLED, False),
        "baseUrl": svc.text(db, KEY_BASE_URL, ""),
        "ticketTtl": int(svc.number(db, KEY_TICKET_TTL, 60)),
    }


def update(db: Session, body: SsoIn, user_id: int) -> dict:
    base = (body.base_url or "").strip().rstrip("/")
    if base and not base.startswith(("http://", "https://")):
        raise BizException(R.GENERIC_PARAM, "会议系统地址须以 http:// 或 https:// 开头")
    ttl = int(body.ticket_ttl or 60)
    if not (TTL_MIN <= ttl <= TTL_MAX):
        raise BizException(R.GENERIC_PARAM, f"票据有效期须在 {TTL_MIN}–{TTL_MAX} 秒之间")
    svc.set_value(db, KEY_ENABLED, "1" if body.enabled else "0", user_id, remark="SSO 会议系统开关")
    svc.set_value(db, KEY_BASE_URL, base, user_id, remark="SSO 会议系统地址（服务端拼装跳转链接）")
    svc.set_value(db, KEY_TICKET_TTL, str(ttl), user_id, remark="SSO 票据有效期（秒）")
    return out(db)