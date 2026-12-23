"""鉴权路由 /api/v1/auth。"""

from fastapi import APIRouter, Depends, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core import ratelimit
from app.core import response as R
from app.core.client_ip import client_ip
from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.admin import api_keys
from app.modules.auth import email_login, service, sso
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    BankAccountIn,
    ContactIn,
    EmailCodeIn,
    EmailLoginIn,
    LoginIn,
    MfaSendIn,
    MfaToggleIn,
    MfaVerifyIn,
    PasswordIn,
    ProfilePatchIn,
    RefreshIn,
    SsoVerifyIn,
    StepUpIn,
)

router = APIRouter(prefix="/auth", tags=["auth"], route_class=EnvelopeRoute)


@router.get("/captcha")
def captcha(_: None = Depends(ratelimit.limit_by_ip("auth_captcha", limit=30, window_sec=60, fail_closed=True))):
    """图形验证码（免登录）：4 位随机字符 SVG，5 分钟有效、一次性。

    **必须限流（P1-7）**：每次调用都在 Redis 里 `SETEX captcha:{uuid}` 一个 5 分钟
    有效期的 key，无限调用 = 无限 key 洪泛（内存打满 + 清理压力）。按真实客户端 IP
    限制 30 次 / 分钟。
    """
    return service.create_captcha()


@router.post("/login")
def login(
    body: LoginIn,
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(ratelimit.limit_by_ip("auth_login", limit=20, window_sec=60, fail_closed=True)),
):
    ip = client_ip(request)
    ua = request.headers.get("user-agent", "")
    return service.login(db, body.username, body.password, body.captcha_id, body.captcha_text, ip, ua,
                         body.remember)


@router.post("/sso/ticket")
def sso_issue_ticket(
    request: Request,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """签发一次性 SSO 票据（仅登录，不另设权限码 —— 目标系统权限自治）。

    票据 60 秒一次性、``aud`` 绑定会议系统；``ssoUrl`` 服务端拼装。详见
    ``docs/sso-meetingroom-design.md``。
    """
    return sso.issue_ticket(db, current, client_ip(request))


@router.post("/sso/verify")
def sso_verify(
    body: SsoVerifyIn,
    request: Request,
    db: Session = Depends(get_db),
):
    """票据换身份（**仅服务间**）：X-API-Key 鉴权 + 权限点 ``auth:sso:verify``。

    不认用户登录态：Bearer 与票据在本端点互斥；权限检查失败 20025 / HTTP 403。
    """
    try:
        principal = api_keys.authenticate(db, request.headers.get("X-API-Key", ""))
    except BizException as exc:
        if exc.code == R.API_KEY_INVALID:
            # 本端点上 Key 类失败（缺失/无效/停用/过期/归属账号不可用）统一归为
            # 「服务间鉴权失败」20025：relying party 据此提示检查 SSO 配置（fail-closed），
            # 不与 API Key 管理自身的 20021 语义混用。
            raise BizException(R.SSO_VERIFY_UNAUTHORIZED, http_status=401) from exc
        raise
    if "*" not in principal.perm_codes and "auth:sso:verify" not in principal.perm_codes:
        raise BizException(R.SSO_VERIFY_UNAUTHORIZED, "API Key 未授予 SSO 票据校验权限", http_status=403)
    api_keys.check_rate_limit(principal)
    return sso.verify_ticket(db, body.ticket, principal.api_key_name, client_ip(request))


@router.post("/email-code")
def email_code(
    body: EmailCodeIn,
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(ratelimit.limit_by_ip("auth_email_code_ip", limit=10, window_sec=60, fail_closed=True)),
):
    """邮箱验证码登录（B14）：发送 6 位登录验证码，5 分钟有效、60 秒冷却。

    仅**白名单域名**可发；未启用总开关时一律 20016。IP 维限流之外，服务层再按邮箱维限流。
    """
    return email_login.send_code(db, body.email, client_ip(request))


@router.post("/email-login")
def email_login_submit(
    body: EmailLoginIn,
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(ratelimit.limit_by_ip("auth_email_login_ip", limit=20, window_sec=60, fail_closed=True)),
):
    """邮箱验证码登录（B14）：未登记的白名单邮箱在开启自动注册时**登录即注册**（待开通账号）。"""
    ip = client_ip(request)
    ua = request.headers.get("user-agent", "")
    return email_login.login(db, body.email, body.code, ip, ua, body.remember)


@router.post("/mfa/send")
def mfa_send(
    body: MfaSendIn,
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(ratelimit.limit_by_ip("auth_mfa_send", limit=10, window_sec=60, fail_closed=True)),
):
    """MFA 第二步：发送验证码（短信/邮件），60 秒冷却。"""
    ip = client_ip(request)
    return service.mfa_send(db, body.mfa_token, body.channel, ip)


@router.post("/mfa/verify")
def mfa_verify(
    body: MfaVerifyIn,
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(ratelimit.limit_by_ip("auth_mfa_verify", limit=20, window_sec=60, fail_closed=True)),
):
    """MFA 第二步：校验验证码，通过即发正式 token。"""
    ip = client_ip(request)
    ua = request.headers.get("user-agent", "")
    return service.mfa_verify(db, body.mfa_token, body.code, ip, ua)


@router.post("/mfa/toggle")
def mfa_toggle(
    body: MfaToggleIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """开关本人二步验证：需 X-Step-Up-Token 二次验证。"""
    ip = client_ip(request)
    return service.mfa_toggle(db, user, body.enabled, request.headers.get("x-step-up-token", ""), ip)


@router.post("/refresh")
def refresh(
    body: RefreshIn,
    db: Session = Depends(get_db),
    _: None = Depends(ratelimit.limit_by_ip("auth_refresh", limit=30, window_sec=60, fail_closed=True)),
):
    return service.refresh(db, body.refresh_token)


@router.post("/logout")
def logout(
    body: RefreshIn | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service.logout(db, body.refresh_token if body else None, user)
    return None


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return service.me(db, user)


@router.post("/password")
def change_password(
    body: PasswordIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """改密：保留当前设备会话，其余登录会话全部吊销。"""
    service.change_password(db, user, body.old_password, body.new_password, body.refresh_token)
    return None


# ---------------- 批次B 个人档案 / 二次验证 ----------------


@router.get("/profile")
def get_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """本人完整档案（登录即可读，仅本人数据）。"""
    return service.get_profile(db, user)


@router.patch("/profile")
def update_profile(
    body: ProfilePatchIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """修改电话/邮箱：字段有变化时要求 X-Step-Up-Token（敏感变更）。"""
    token = request.headers.get("x-step-up-token", "")
    return service.update_profile(db, user, body.mobile.strip(), body.email.strip(), token)


@router.post("/step-up")
def step_up(
    body: StepUpIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """二次身份验证：密码重验 → 5 分钟 step-up token（method 预留 sms/email）。"""
    ip = client_ip(request)
    return service.step_up(db, user, body.password, body.method, ip)


@router.post("/profile/avatar")
def upload_avatar(
    file: UploadFile,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """头像上传：扩展名 + 大小 + 魔数校验，UUID 存储名（0.58.0：策略走全站上传设置中心 avatar 模块）。"""
    from app.common import upload_policy
    from app.core.upload import read_upload_limited

    _av_p = upload_policy.resolve(db, "avatar")
    data = read_upload_limited(
        file, _av_p.max_mb * 1024 * 1024, message=f"图片超过 {_av_p.max_mb}MB"
    )
    url = service.save_avatar(db, user, file.filename or "", data)
    return {"avatarUrl": url}


@router.get("/avatar/{uid}")
def avatar(
    uid: int,
    request: Request,
    db: Session = Depends(get_db),
    _rl: None = Depends(ratelimit.limit_by_ip("auth:avatar", 120, 60)),
):
    """头像读取（免鉴权 —— `<img>` 标签无法携带 Authorization 头）。

    **P2 加固**：本端点 `uid` 可枚举且免鉴权，攻击者可以批量抓取全站头像、并用
    「200 vs 404」做用户存在性枚举。这里加**按真实客户端 IP 的限流**（120 次/分钟）
    阻断批量抓取。

    彻底修复需要「要求登录」+ 前端改成 axios blob + `URL.createObjectURL`（与访客
    二维码同一口径）—— 属清单外改动，见报告。直接在此处挂 `get_current_user`
    会让全站头像立刻 401（`TopBar.vue` / `Profile.vue` 用的是裸 `<img :src>`）。
    """
    dest, content_type = service.avatar_file(db, uid)
    return FileResponse(dest, media_type=content_type)


def _require_step_up(request: Request, user: User) -> None:
    service.verify_step_up(user, request.headers.get("x-step-up-token", ""))


# ---- 紧急联系人 ----


@router.get("/profile/contacts")
def list_contacts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return service.list_contacts(db, user)


@router.post("/profile/contacts", status_code=201)
def create_contact(
    body: ContactIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.create_contact(db, user, body.name, body.relation, body.phone, body.remark)


@router.put("/profile/contacts/{cid}")
def update_contact(
    cid: int,
    body: ContactIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.update_contact(db, user, cid, body.name, body.relation, body.phone, body.remark)


@router.delete("/profile/contacts/{cid}")
def delete_contact(
    cid: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service.delete_contact(db, user, cid)
    return None


# ---- 银行卡（增删改/查看完整卡号均需 step-up） ----


@router.get("/profile/bank-accounts")
def list_bank_accounts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return service.list_bank_accounts(db, user)


@router.post("/profile/bank-accounts", status_code=201)
def create_bank_account(
    body: BankAccountIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_step_up(request, user)
    return service.create_bank_account(db, user, body.bank_name, body.card_no, body.holder_name)


@router.put("/profile/bank-accounts/{bid}")
def update_bank_account(
    bid: int,
    body: BankAccountIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_step_up(request, user)
    return service.update_bank_account(db, user, bid, body.bank_name, body.card_no, body.holder_name)


@router.delete("/profile/bank-accounts/{bid}")
def delete_bank_account(
    bid: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_step_up(request, user)
    service.delete_bank_account(db, user, bid)
    return None


@router.get("/profile/bank-accounts/{bid}/reveal")
def reveal_bank_account(
    bid: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_step_up(request, user)
    return service.reveal_bank_account(db, user, bid)
