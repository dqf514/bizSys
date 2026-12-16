"""合作方门户业务：独立注册/登录（审核制）+ 招投标白名单能力。

安全边界：本模块只允许访问「已发布及以上」的招标项目公告口径字段、
本人的报名/投标记录；任何内部单据数据不经由此暴露。
"""

import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import response as R
from app.core.config import settings
from app.core.exceptions import BizException
from app.core.redis import get_redis
from app.core.security import (
    create_portal_refresh_token,
    create_portal_token,
    decode_portal_refresh_token,
    decode_portal_token,
    hash_password,
    verify_password,
)
from app.core.upload import max_upload_bytes, read_upload_limited
from app.modules.admin.models import LoginLog
from app.modules.portal.models import PartnerUser
from app.modules.portal.schemas import PortalRegisterIn
from app.modules.procurement.models import TenderBid, TenderProject, TenderRegistration

FAIL_KEY = "portal_login_fail:{username}"
FAIL_LIMIT = 5
FAIL_WINDOW_SEC = 15 * 60

# refresh token 存 Redis：portal_refresh:{jti} → partner_id（登出即删，支持吊销）
REFRESH_KEY = "portal_refresh:{jti}"
# 门户账号的 refresh token 索引（登出时一并清理）
REFRESH_IDX = "portal_refresh_idx:{partner_id}"
# access token 采用短生命周期吊销清单：登出、改密、管理员重置时可即时失效
ACCESS_KEY = "portal_access:{jti}"
ACCESS_IDX = "portal_access_idx:{partner_id}"

# 门户可见的项目状态（draft/terminated 对外不可见）
PORTAL_VISIBLE = ("published", "evaluating", "awarding", "awarded")


def _fail_guard(username: str) -> None:
    n = int(get_redis().get(FAIL_KEY.format(username=username)) or 0)
    if n >= FAIL_LIMIT:
        raise BizException(R.AUTH_LOCKED, http_status=401)


def _record_fail(username: str) -> None:
    r = get_redis()
    key = FAIL_KEY.format(username=username)
    n = r.incr(key)
    if n == 1:
        r.expire(key, FAIL_WINDOW_SEC)


def partner_out(p: PartnerUser) -> dict:
    return {
        "id": p.id,
        "username": p.username,
        "companyName": p.company_name,
        "contactName": p.contact_name,
        "phone": p.phone,
        "email": p.email,
        "status": p.status,
        "customerId": p.customer_id,
        "accountType": p.account_type,
        "permScope": p.perm_scope or "",
    }


def register(db: Session, body: PortalRegisterIn, ip: str = "") -> dict:
    exists = db.scalar(select(PartnerUser).where(PartnerUser.username == body.username, PartnerUser.deleted == 0))
    if exists:
        raise BizException(R.PORTAL_ACCOUNT_EXISTS)
    p = PartnerUser(
        username=body.username,
        password_hash=hash_password(body.password),
        company_name=body.company_name,
        contact_name=body.contact_name,
        phone=body.phone,
        email=body.email,
        status="pending",
        account_type=body.company_type or "supplier",
        # 客户自助账号默认开通「在线委托 + 人员备案」；供应商账号只开通招投标；
        # 两类账号都默认开通「访客预约」（F6）
        perm_scope="entrust,staff,visit" if body.company_type == "customer" else "tender,visit",
    )
    db.add(p)
    db.flush()
    audit(
        db, user_id=None, module="portal", action="partner_register",
        biz_type="partner_user", biz_id=p.id,
        detail={"username": p.username, "companyName": p.company_name}, ip=ip,
    )
    db.commit()
    return partner_out(p)


def _issue_tokens(p: PartnerUser) -> dict:
    """签发门户 access + refresh token（refresh 的 jti 存 Redis，可吊销）。"""
    token = create_portal_token(p.id)
    refresh, jti = create_portal_refresh_token(p.id)
    r = get_redis()
    access_jti = decode_portal_token(token)["jti"]
    access_ttl = settings.portal_token_expire_minutes * 60
    access_idx = ACCESS_IDX.format(partner_id=p.id)
    r.sadd(access_idx, access_jti)
    r.expire(access_idx, access_ttl)
    r.set(REFRESH_KEY.format(jti=jti), str(p.id), ex=settings.portal_refresh_expire_days * 24 * 3600)
    idx = REFRESH_IDX.format(partner_id=p.id)
    r.sadd(idx, jti)
    r.expire(idx, settings.portal_refresh_expire_days * 24 * 3600)
    return {
        "access_token": token,
        "refresh_token": refresh,
        "token_type": "Bearer",
        "expires_in": settings.portal_token_expire_minutes * 60,
        "partner": partner_out(p),
    }


def refresh(db: Session, refresh_token: str, ip: str = "") -> dict:
    """刷新门户 access token：refresh token 一次性轮换（旧 jti 立即作废）。"""
    if not refresh_token:
        raise BizException(R.AUTH_UNAUTHORIZED, "缺少刷新令牌", http_status=401)
    try:
        payload = decode_portal_refresh_token(refresh_token)
    except Exception as exc:  # noqa: BLE001 — 任何解码异常都按"令牌无效"处理
        raise BizException(R.AUTH_UNAUTHORIZED, "刷新令牌无效或已过期", http_status=401) from exc

    jti = payload.get("jti") or ""
    partner_id = payload.get("sub") or ""
    r = get_redis()
    stored = r.getdel(REFRESH_KEY.format(jti=jti))
    if not stored or str(stored) != str(partner_id):
        raise BizException(R.AUTH_UNAUTHORIZED, "刷新令牌已失效", http_status=401)

    p = db.get(PartnerUser, int(partner_id))
    if not p or p.deleted or p.status != "enabled":
        raise BizException(R.AUTH_UNAUTHORIZED, "账号不可用", http_status=401)

    r.srem(REFRESH_IDX.format(partner_id=p.id), jti)
    audit(db, user_id=None, module="portal", action="portal_refresh",
          detail={"username": p.username}, ip=ip)
    db.commit()
    return _issue_tokens(p)


def revoke_refresh_tokens(partner_id: int) -> None:
    """吊销某账号的全部 refresh token（登出 / 停用账号时调用）。"""
    r = get_redis()
    idx_key = REFRESH_IDX.format(partner_id=partner_id)
    for jti in r.smembers(idx_key) or []:
        r.delete(REFRESH_KEY.format(jti=jti))
    r.delete(idx_key)


def revoke_access_tokens(partner_id: int) -> None:
    r = get_redis()
    idx_key = ACCESS_IDX.format(partner_id=partner_id)
    for jti in r.smembers(idx_key) or []:
        r.set(ACCESS_KEY.format(jti=jti), "1", ex=settings.portal_token_expire_minutes * 60)
    r.delete(idx_key)


def revoke_sessions(partner_id: int) -> None:
    revoke_refresh_tokens(partner_id)
    revoke_access_tokens(partner_id)


def branding(db: Session) -> dict:
    """门户站点信息（公开）：站点名 / 联系方式 / 备案号 / 公告。"""
    from app.modules.settings import service as settings_svc

    site_name = settings_svc.get_value(db, "portal.site_name") or ""
    company = settings_svc.get_value(db, "portal.company_name") or ""
    phone = settings_svc.get_value(db, "portal.phone") or ""
    email = settings_svc.get_value(db, "portal.email") or ""
    address = settings_svc.get_value(db, "portal.address") or ""
    icp = settings_svc.get_value(db, "portal.icp") or ""
    notice = settings_svc.get_value(db, "portal.notice") or ""
    return {
        "siteName": site_name or "合作方服务门户",
        "companyName": company,
        "phone": phone,
        "email": email,
        "address": address,
        "icp": icp,
        "notice": notice,
    }


def login(db: Session, username: str, password: str, ip: str = "", ua: str = "") -> dict:
    _fail_guard(username)
    p = db.scalar(select(PartnerUser).where(PartnerUser.username == username, PartnerUser.deleted == 0))
    ok = bool(p) and verify_password(password, p.password_hash)
    if ok and p.status == "enabled":
        get_redis().delete(FAIL_KEY.format(username=username))
        p.last_login_at = datetime.now()
        audit(db, user_id=None, module="portal", action="portal_login",
              detail={"username": username, "companyName": p.company_name}, ip=ip)
        db.add(LoginLog(username=f"portal:{username}", success=1, ip=ip or "", ua=(ua or "")[:255]))
        db.commit()
        return _issue_tokens(p)

    if p and p.status in ("pending", "rejected", "disabled"):
        audit(db, user_id=None, module="portal", action="portal_login_denied",
              detail={"username": username, "status": p.status}, ip=ip)
        db.add(LoginLog(username=f"portal:{username}", success=0, reason=p.status, ip=ip or "", ua=(ua or "")[:255]))
        db.commit()
        raise BizException(R.PORTAL_ACCOUNT_PENDING, http_status=401)

    _record_fail(username)
    audit(db, user_id=None, module="portal", action="portal_login_failed", detail={"username": username}, ip=ip)
    db.add(
        LoginLog(username=f"portal:{username}", success=0, reason="用户名或密码错误", ip=ip or "", ua=(ua or "")[:255])
    )
    db.commit()
    raise BizException(R.AUTH_UNAUTHORIZED, "用户名或密码错误", http_status=401)


# ---------------- 附件（校验同内部：扩展名白名单 + 大小上限 + UUID 存储名） ----------------


def save_upload(db: Session, filename: str, data: bytes) -> tuple[str, str]:
    """0.58.0 起白名单/大小走全站上传设置中心（portal 模块）。"""
    from app.common import upload_policy

    p = upload_policy.resolve(db, "portal")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in p.allowed_ext:
        raise BizException(R.GENERIC_PARAM, f"不支持的文件类型：{ext or '无扩展名'}")
    if not data:
        raise BizException(R.GENERIC_PARAM, "文件为空")
    if len(data) > p.max_mb * 1024 * 1024:
        raise BizException(R.GENERIC_PARAM, f"文件超过大小上限 {p.max_mb}MB")
    rel = Path("portal") / f"{uuid.uuid4().hex}.{ext}"
    dest = Path(settings.upload_dir) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return str(rel), filename


def _read_portal_upload(db: Session, file) -> bytes:
    """按 portal 模块的生效上限流式读取上传文件。"""
    from app.common import upload_policy

    p = upload_policy.resolve(db, "portal")
    return read_upload_limited(file, max_upload_bytes(p.max_mb))


def file_bytes(rel_path: str) -> tuple[Path, str]:
    """读取 uploads 下文件；防目录穿越。"""
    root = Path(settings.upload_dir).resolve()
    dest = (root / rel_path).resolve()
    if root not in dest.parents or not dest.exists():
        raise BizException(R.GENERIC_NOT_FOUND, "文件已丢失")
    return dest, dest.suffix.lstrip(".").lower()


# ---------------- 招投标（门户白名单） ----------------


def _tender_public_out(t: TenderProject) -> dict:
    """公告口径：不含任何内部评标/他人投标信息。"""
    return {
        "id": t.id,
        "tenderNo": t.tender_no or "",
        "name": t.name,
        "tenderMethod": t.tender_method,
        "budgetAmount": float(t.budget_amount) if t.budget_amount is not None else None,
        "regDeadline": t.reg_deadline.strftime("%Y-%m-%d %H:%M:%S") if t.reg_deadline else "",
        "bidDeadline": t.bid_deadline.strftime("%Y-%m-%d %H:%M:%S") if t.bid_deadline else "",
        "openTime": t.open_time.strftime("%Y-%m-%d %H:%M:%S") if t.open_time else "",
        "announcement": t.announcement or "",
        "status": t.status,
        # 中标公示：已定标项目公开中标单位与金额（公告口径）
        "winnerName": t.winner_name if t.status == "awarded" else "",
        "winnerAmount": (
            float(t.winner_amount) if t.winner_amount is not None and t.status == "awarded" else None
        ),
    }


def _get_visible_tender(db: Session, tender_id: int) -> TenderProject:
    t = db.get(TenderProject, tender_id)
    if not t or t.deleted or t.status not in PORTAL_VISIBLE:
        raise BizException(R.GENERIC_NOT_FOUND)
    return t


def _my_registration(db: Session, tender_id: int, partner_id: int) -> TenderRegistration | None:
    return db.scalar(
        select(TenderRegistration).where(
            TenderRegistration.tender_id == tender_id,
            TenderRegistration.partner_user_id == partner_id,
            TenderRegistration.deleted == 0,
        )
    )


def _my_bid(db: Session, tender_id: int, partner_id: int) -> TenderBid | None:
    return db.scalar(
        select(TenderBid).where(
            TenderBid.tender_id == tender_id,
            TenderBid.partner_user_id == partner_id,
            TenderBid.deleted == 0,
        )
    )


def _tender_brief(tender: TenderProject | None) -> dict:
    return {
        "tenderNo": (tender.tender_no or "") if tender else "",
        "tenderName": tender.name if tender else "",
        "tenderStatus": tender.status if tender else "",
        "regDeadline": (
            tender.reg_deadline.strftime("%Y-%m-%d %H:%M:%S") if tender and tender.reg_deadline else ""
        ),
        "bidDeadline": (
            tender.bid_deadline.strftime("%Y-%m-%d %H:%M:%S") if tender and tender.bid_deadline else ""
        ),
    }


def _reg_out(r: TenderRegistration, tender: TenderProject | None = None) -> dict:
    return {
        **_tender_brief(tender),
        "id": r.id,
        "tenderId": r.tender_id,
        "companyName": r.company_name,
        "contactName": r.contact_name,
        "contactPhone": r.contact_phone,
        "qualificationName": r.qualification_name,
        "status": r.status,
        "reviewComment": r.review_comment,
        "createTime": r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
    }


def _bid_out(b: TenderBid, tender: TenderProject | None = None) -> dict:
    return {
        **_tender_brief(tender),
        "id": b.id,
        "tenderId": b.tender_id,
        "price": float(b.price),
        "comment": b.comment or "",
        "proposalName": b.proposal_name,
        "submitAt": b.submit_at.strftime("%Y-%m-%d %H:%M:%S") if b.submit_at else "",
        "isWinner": bool(tender and tender.winner_bid_id == b.id and tender.status == "awarded"),
    }


def list_tenders(
    db: Session, partner: PartnerUser | None, page: int = 1, size: int = 20
) -> tuple[list[dict], int]:
    """公告列表（分页）：免登录可见已发布及以上的公告。"""
    base = select(TenderProject).where(
        TenderProject.deleted == 0, TenderProject.status.in_(PORTAL_VISIBLE)
    )
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(
        base.order_by(TenderProject.id.desc()).offset((page - 1) * size).limit(size)
    ).all()
    out = []
    for t in rows:
        item = _tender_public_out(t)
        reg = _my_registration(db, t.id, partner.id) if partner else None
        item["myRegistrationStatus"] = reg.status if reg else ""
        bid = _my_bid(db, t.id, partner.id) if partner else None
        item["myBidId"] = bid.id if bid else None
        item["isWinner"] = bool(t.status == "awarded" and bid and t.winner_bid_id == bid.id)
        out.append(item)
    return out, int(total)


def tender_detail(db: Session, tender_id: int, partner: PartnerUser | None) -> dict:
    t = _get_visible_tender(db, tender_id)
    data = _tender_public_out(t)
    reg = _my_registration(db, t.id, partner.id) if partner else None
    data["myRegistration"] = _reg_out(reg, t) if reg else None
    bid = _my_bid(db, t.id, partner.id) if partner else None
    data["myBid"] = _bid_out(bid, t) if bid else None
    return data


def _require_tender_scope(partner: PartnerUser) -> None:
    """招投标能力必须在 `perm_scope` 里显式开通（局部导入避免循环依赖）。"""
    from app.modules.portal.selfservice import SCOPE_TENDER, require_scope

    require_scope(partner, SCOPE_TENDER)


def register_tender(
    db: Session, tender_id: int, partner: PartnerUser,
    contact_name: str, contact_phone: str, file=None, ip: str = "",
) -> dict:
    _require_tender_scope(partner)
    t = _get_visible_tender(db, tender_id)
    if t.status != "published":
        raise BizException(R.TENDER_INVALID_STATE, "当前不在报名阶段")
    if t.reg_deadline and datetime.now() > t.reg_deadline:
        raise BizException(R.TENDER_DEADLINE_PASSED, "报名已截止")
    if _my_registration(db, t.id, partner.id):
        raise BizException(R.GENERIC_PARAM, "已报名，请勿重复提交")
    path, name = ("", "")
    if file is not None:
        path, name = save_upload(db, file.filename or "", _read_portal_upload(db, file))
    r = TenderRegistration(
        tender_id=t.id,
        partner_user_id=partner.id,
        company_name=partner.company_name,
        contact_name=contact_name or partner.contact_name,
        contact_phone=contact_phone or partner.phone,
        qualification_path=path,
        qualification_name=name,
        status="pending",
    )
    db.add(r)
    db.flush()
    audit(db, user_id=None, module="portal", action="tender_register",
          biz_type="tender_registration", biz_id=r.id,
          detail={"tenderId": t.id, "tenderNo": t.tender_no, "partner": partner.username}, ip=ip)
    db.commit()
    return _reg_out(r, t)


def my_registrations(db: Session, partner: PartnerUser) -> list[dict]:
    _require_tender_scope(partner)
    rows = db.scalars(
        select(TenderRegistration)
        .where(TenderRegistration.partner_user_id == partner.id, TenderRegistration.deleted == 0)
        .order_by(TenderRegistration.id.desc())
    ).all()
    tenders = {t.id: t for t in db.scalars(select(TenderProject)).all()}
    return [_reg_out(r, tenders.get(r.tender_id)) for r in rows]


def submit_bid(
    db: Session, tender_id: int, partner: PartnerUser,
    price: float, comment: str, file=None, ip: str = "",
) -> dict:
    _require_tender_scope(partner)
    t = db.get(TenderProject, tender_id, with_for_update=True)  # 行锁：截止/状态判定与写入原子
    if not t or t.deleted or t.status not in PORTAL_VISIBLE:
        raise BizException(R.GENERIC_NOT_FOUND)
    if t.status != "published":
        raise BizException(R.TENDER_INVALID_STATE, "当前不在投标阶段")
    if t.bid_deadline and datetime.now() > t.bid_deadline:
        raise BizException(R.TENDER_DEADLINE_PASSED, "投标已截止")
    reg = _my_registration(db, t.id, partner.id)
    if not reg or reg.status != "approved":
        raise BizException(R.TENDER_REGISTRATION_NOT_APPROVED)
    if price <= 0:
        raise BizException(R.GENERIC_PARAM, "报价必须大于 0")
    path, name = ("", "")
    if file is not None:
        path, name = save_upload(db, file.filename or "", _read_portal_upload(db, file))
    bid = _my_bid(db, t.id, partner.id)
    if bid:
        bid.price = price
        bid.comment = comment
        if path:
            bid.proposal_path, bid.proposal_name = path, name
        bid.submit_at = datetime.now()
        bid.update_time = datetime.now()
    else:
        bid = TenderBid(
            tender_id=t.id,
            partner_user_id=partner.id,
            registration_id=reg.id,
            company_name=partner.company_name,
            price=price,
            proposal_path=path,
            proposal_name=name,
            comment=comment,
            submit_at=datetime.now(),
        )
        db.add(bid)
    db.flush()
    audit(db, user_id=None, module="portal", action="tender_bid",
          biz_type="tender_bid", biz_id=bid.id,
          detail={"tenderId": t.id, "tenderNo": t.tender_no, "partner": partner.username}, ip=ip)
    db.commit()
    return _bid_out(bid, t)


def my_bids(db: Session, partner: PartnerUser) -> list[dict]:
    _require_tender_scope(partner)
    rows = db.scalars(
        select(TenderBid)
        .where(TenderBid.partner_user_id == partner.id, TenderBid.deleted == 0)
        .order_by(TenderBid.id.desc())
    ).all()
    tenders = {t.id: t for t in db.scalars(select(TenderProject)).all()}
    return [_bid_out(b, tenders.get(b.tender_id)) for b in rows]
