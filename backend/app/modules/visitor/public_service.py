"""对外免登录的访客自助预约（0.44.0）。

与门户侧（`app/modules/portal/visit_service.py`）的关系：

- **同一张 `vis_visit` 表、同一套审批绑定（`biz_type=visitor_visit`）、同一套凭证/二维码**；
- 区别只在**入口鉴权**：这里没有任何账号，单据靠 `public_token`（bearer 凭证）回查，
  提交时用「手填被访人姓名 + 服务端校验」替代门户的账号身份。

**对外不暴露（硬口径）**：员工名单、审批人、审批意见、内部单据 id、`flowInstanceId`、
`hostUserId`、`customerId`、完整证件号、`vis_credential.code`、内部陪同人 `escortNames`。
出参一律走本模块的显式白名单，**不要**把 `visitor/router.py::_out_visit` 直接拿来用。

**不做**：自助签到/签离（由门岗签）、黑名单预检（门岗签到时才拦并留痕）、短信验证码
（通道未配置时静默跳过，不能当前置条件）。
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.hr.employee import mask_id_no
from app.modules.visitor import service as vsvc
from app.modules.visitor.models import VisitorCredential, VisitorVisit, VisitorZone
from app.services.numbering import next_no

BIZ_TYPE = "visitor_visit"
#: 同行人数上限（防止把「一行文本」当成无限名单）
MAX_COMPANIONS = 20
_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")

#: 取消时撤回审批实例用的「系统 actor」。外部发起单 `approval_instance.initiator_id == 0`，
#: `engine.withdraw` 的发起人校验（`instance.initiator_id != user.id`）天然通过；
#: `_record` 只读 `operator.id / name / username`，不需要真实 `sys_user` 行。
SYSTEM_ACTOR = SimpleNamespace(id=0, name="访客本人", username="访客本人", role_codes=[])


def _t(v) -> str:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return v or ""


# ---------------- 被访人 / 区域 ----------------


def _resolve_host(db: Session, host_name: str, host_dept: str = "") -> User:
    """来访者手填被访人姓名 → 服务端解析成启用中的 `sys_user`。

    **刻意不做独立的「校验被访人」端点**：那等于一个员工存在性探测接口。
    只有带完整表单的提交才走到这里，且受 router 层的 5 次/10 分钟限流约束。
    """
    name = (host_name or "").strip()
    if not name:
        raise BizException(R.GENERIC_PARAM, "请填写被访人姓名")
    stmt = select(User).where(User.deleted == 0, User.status == "enabled", User.name == name)
    rows = list(db.scalars(stmt).all())
    if not rows:
        raise BizException(R.VISITOR_HOST_NOT_FOUND, "未找到该被访人，请确认姓名")
    if len(rows) > 1:
        dept = (host_dept or "").strip()
        if dept:
            rows = [u for u in rows if (u.dept_name or "") == dept]
        if len(rows) != 1:
            raise BizException(R.VISITOR_HOST_AMBIGUOUS, "存在同名被访人，请补充被访人部门")
    return rows[0]


def _load_zones(db: Session, zone_ids: list[int]) -> list[VisitorZone]:
    if not zone_ids:
        raise BizException(R.GENERIC_PARAM, "请至少选择一个来访区域")
    rows = list(
        db.scalars(
            select(VisitorZone).where(
                VisitorZone.id.in_(zone_ids), VisitorZone.deleted == 0, VisitorZone.status == "enabled"
            )
        ).all()
    )
    if len(rows) != len(set(zone_ids)):
        raise BizException(R.VISITOR_ZONE_NOT_FOUND, "存在不可申请的区域")
    return rows


def zone_options(db: Session) -> list[dict]:
    """可申请区域（仅启用）。出参比门户版更窄：不暴露 needExtraApproval / needEscort。"""
    rows = db.scalars(
        select(VisitorZone).where(VisitorZone.deleted == 0, VisitorZone.status == "enabled").order_by(VisitorZone.id)
    ).all()
    return [
        {
            "id": z.id,
            "name": z.name,
            "zoneType": z.zone_type,
            "zoneTypeText": vsvc.ZONE_TYPE_CN.get(z.zone_type, z.zone_type),
            "securityLevel": z.security_level,
            "needNda": bool(z.need_nda),
        }
        for z in rows
    ]


def company_options(db: Session, q: str) -> list[dict]:
    """往来单位联想 —— **只回名称**。

    内部 `GET /crm/customers/options` 的出参含 `contactPerson / contactPhone / taxNo / payOrg`，
    对外一个都不能给。这里也不分页、不给总数（防遍历）。
    """
    from app.modules.crm.models import Customer

    keyword = (q or "").strip()
    if len(keyword) < 2:
        return []
    rows = db.scalars(
        select(Customer.name)
        .where(
            Customer.deleted == 0,
            Customer.status == "enabled",
            or_(Customer.name.like(f"%{keyword}%"), Customer.code.like(f"%{keyword}%")),
        )
        .order_by(Customer.name)
        .limit(10)
    ).all()
    return [{"name": n} for n in rows]


# ---------------- 提交 ----------------


def _new_public_token(db: Session) -> str:
    for _ in range(5):
        token = secrets.token_urlsafe(24)
        if not db.scalar(select(VisitorVisit.id).where(VisitorVisit.public_token == token)):
            return token
    raise BizException(R.GENERIC_PARAM, "生成预约查询令牌失败，请重试")


def apply(db: Session, body, ip: str = "") -> dict:
    """对外提交预约 → 发起审批（被访人在线审批）。"""
    if not _PHONE_RE.match((body.phone or "").strip()):
        raise BizException(R.GENERIC_PARAM, "请填写正确的手机号")
    plan_start, plan_end = body.plan_start, body.plan_end
    if not plan_start or not plan_end or plan_end <= plan_start:
        raise BizException(R.GENERIC_PARAM, "请填写正确的来访时间")
    if plan_end - plan_start > timedelta(hours=vsvc.MAX_CREDENTIAL_HOURS):
        raise BizException(R.GENERIC_PARAM, f"单次来访时长不得超过 {vsvc.MAX_CREDENTIAL_HOURS} 小时")
    if plan_start < vsvc._now() - timedelta(minutes=30):
        raise BizException(R.GENERIC_PARAM, "来访时间不能早于当前时间")
    if body.companion_count > MAX_COMPANIONS:
        raise BizException(R.GENERIC_PARAM, f"同行人数不得超过 {MAX_COMPANIONS} 人")

    source = "wechat"
    host = None
    if body.invite_token:
        from app.modules.visitor import invite

        host = invite.resolve_host(db, body.invite_token)
        if host is None:
            raise BizException(R.VISITOR_INVITE_INVALID, "邀请链接无效或已过期")
        source = "invite"
    else:
        host = _resolve_host(db, body.host_name, body.host_dept)

    zones = _load_zones(db, body.zone_ids)
    if any(z.need_nda for z in zones) and not body.nda_signed:
        raise BizException(R.VISITOR_NDA_REQUIRED, "该区域要求先签署保密协议")

    # 0.85.0：预约人资格校验（按角色）—— 开车访客的预约人资格更严（如商务岗不可）
    vsvc.assert_host_can_book(db, host, bool((body.plate_no or "").strip()))

    zone_ids = ",".join(str(z.id) for z in zones)
    levels = vsvc.required_levels(db, [z.id for z in zones])
    security_level = max((z.security_level or 1) for z in zones)

    visit = VisitorVisit(
        visit_no="",
        visitor_name=body.visitor_name,
        visitor_company=body.visitor_company,
        visitor_type=body.visitor_type,
        id_type=body.id_type,
        id_no=body.id_no,
        phone=body.phone.strip(),
        plate_no=body.plate_no,
        companion_count=body.companion_count,
        companion_names=body.companion_names,
        host_user_id=host.id,
        host_name=host.name or host.username,
        host_dept_id=host.dept_id,
        host_dept_name=host.dept_name or "",
        purpose=body.purpose,
        source=source,
        zone_ids=zone_ids,
        plan_start=plan_start,
        plan_end=plan_end,
        status="pending",
        required_levels=",".join(levels),
        public_token=_new_public_token(db),
        remark=body.remark,
    )
    db.add(visit)
    db.flush()  # SessionLocal(autoflush=False)：不 flush 后续 SELECT 看不到本行
    visit.visit_no = next_no(db, "visit")

    # detail 刻意不含证件号 / 手机号（审计表会长期留存）
    audit(
        db,
        user_id=None,
        module="visitor",
        action="visit_public_apply",
        biz_type=BIZ_TYPE,
        biz_id=visit.id,
        detail={"visitor": visit.visitor_name, "host": visit.host_name, "source": source},
        ip=ip,
    )

    from app.modules.approval import registry
    from app.modules.approval.engine import FlowInitiator

    if registry.flow_enabled(db, BIZ_TYPE):
        registry.submit_flow(
            db,
            BIZ_TYPE,
            visit.id,
            title=f"访客预约 {visit.visit_no} · {visit.visitor_name}",
            initiator=FlowInitiator(0, f"访客·{visit.visitor_name}"),
            variables={
                "hostUserId": host.id,
                "hostDeptId": host.dept_id or 0,
                "hostName": visit.host_name,
                "securityLevel": security_level,
                "zoneIds": zone_ids,
                "customerId": 0,
            },
            form_snapshot={
                "visitNo": visit.visit_no,
                "visitorName": visit.visitor_name,
                "visitorCompany": visit.visitor_company,
                "hostName": visit.host_name,
                "hostDeptName": visit.host_dept_name,
                "purpose": visit.purpose,
                "planStart": _t(visit.plan_start),
                "planEnd": _t(visit.plan_end),
                "zoneNames": ",".join(z.name for z in zones),
            },
        )
    # 流程停用时保持 pending —— 落回访客域人工审批链（与门户同口径）

    return {
        "visitNo": visit.visit_no,
        "token": visit.public_token,
        "status": visit.status,
        "statusText": vsvc.VISIT_STATUS_CN.get(visit.status, visit.status),
    }


# ---------------- 查询 ----------------


def _visit_by_token(db: Session, token: str) -> VisitorVisit:
    raw = (token or "").strip()
    stmt = select(VisitorVisit).where(VisitorVisit.public_token == raw, VisitorVisit.deleted == 0)
    visit = db.scalar(stmt) if raw else None
    if visit is None:
        raise BizException(R.VISITOR_PUBLIC_TOKEN_INVALID, "预约查询链接无效或已失效，请用「单号 + 手机号」重新查询")
    return visit


def _timeline(db: Session, visit: VisitorVisit) -> list[dict]:
    """审批时间线 —— 只回 `action / nodeName / at`，**不暴露审批人与审批意见**。

    口径与门户口径同源（`portal/visit_service.py::timeline`），函数内导入避开模块循环。
    """
    if not visit.flow_instance_id:
        return []
    from app.modules.portal.visit_service import timeline

    return timeline(db, visit)


def visit_out(db: Session, visit: VisitorVisit) -> dict:
    """对外单据出参（显式白名单）。"""
    cred = db.get(VisitorCredential, visit.credential_id) if visit.credential_id else None
    return {
        "visitNo": visit.visit_no,
        "visitorName": visit.visitor_name,
        "visitorCompany": visit.visitor_company,
        "visitorType": visit.visitor_type,
        "idType": visit.id_type,
        "idNo": mask_id_no(visit.id_no),
        "phone": visit.phone,
        "plateNo": visit.plate_no,
        "companionCount": visit.companion_count,
        "companionNames": visit.companion_names,
        "hostName": visit.host_name,
        "hostDeptName": visit.host_dept_name,
        "purpose": visit.purpose,
        "zoneNames": vsvc.zone_names(db, vsvc._split_ids(visit.zone_ids)),
        "planStart": _t(visit.plan_start),
        "planEnd": _t(visit.plan_end),
        "checkinAt": _t(visit.checkin_at),
        "checkoutAt": _t(visit.checkout_at),
        "status": visit.status,
        "statusText": vsvc.VISIT_STATUS_CN.get(visit.status, visit.status),
        "credentialNo": visit.credential_no,
        "credentialStatus": cred.status if cred else "",
        "credentialValidFrom": _t(cred.valid_from) if cred else "",
        "credentialValidTo": _t(cred.valid_to) if cred else "",
        "createTime": _t(visit.create_time),
        "canCancel": visit.status in ("pending", "approving"),
    }


def my(db: Session, token: str) -> dict:
    visit = _visit_by_token(db, token)
    data = visit_out(db, visit)
    data["timeline"] = _timeline(db, visit)
    return data


def lookup(db: Session, visit_no: str, phone: str) -> dict:
    """凭「单号 + 手机号」换令牌。**未命中与手机号不符一律同一个错误**（防单号枚举）。"""
    no = (visit_no or "").strip()
    ph = (phone or "").strip()
    visit = (
        db.scalar(
            select(VisitorVisit).where(
                VisitorVisit.visit_no == no,
                VisitorVisit.phone == ph,
                VisitorVisit.deleted == 0,
            )
        )
        if no and ph
        else None
    )
    if visit is None:
        raise BizException(R.VISITOR_PUBLIC_TOKEN_INVALID, "单号或手机号不正确，请核对后重试")
    if not visit.public_token:
        # 内部录入 / 存量单据没有令牌 → 就地补一个（幂等，只写一次）
        visit.public_token = _new_public_token(db)
        db.flush()
    return {"visitNo": visit.visit_no, "token": visit.public_token}


def invite_info(db: Session, token: str) -> dict:
    """邀请链接预填数据 —— **只回姓名与部门**（不回工号 / 手机 / 邮箱）。"""
    from app.modules.visitor import invite

    host = invite.resolve_host(db, token)
    if host is None:
        raise BizException(R.VISITOR_INVITE_INVALID, "邀请链接无效或已过期")
    return {"hostName": host.name or host.username, "hostDeptName": host.dept_name or ""}


# ---------------- 凭证二维码 ----------------


def credential_qr(db: Session, token: str, base_url: str) -> str:
    """通行凭证二维码（SVG）。仅审批通过后才有凭证。"""
    from app.modules.visitor import qr as vqr

    visit = _visit_by_token(db, token)
    cred = db.get(VisitorCredential, visit.credential_id) if visit.credential_id else None
    if not cred or cred.deleted or cred.status == "expired":
        raise BizException(R.VISITOR_CREDENTIAL_INVALID, "尚未下发通行凭证")
    return vqr.qr_svg(vqr.credential_payload(base_url, visit.id, cred.code))


# ---------------- 取消 ----------------


def cancel_row(db: Session, visit: VisitorVisit, *, remark: str = "", actor_name: str = "访客本人") -> None:
    """把单据置为 cancelled，**并先撤回审批实例**（否则被访人待办永远挂着）。

    门户侧 `portal/visit_service.py::cancel_visit` 同步改走本函数。

    撤回会发 `ApprovalWithdrawn` → `registry.apply_result(..., "withdrawn")` 把单据回到
    `withdrawn_status`（`pending`），**随后**这里再置 `cancelled` —— 顺序不能反。
    """
    if visit.status not in ("pending", "approving"):
        raise BizException(R.VISITOR_INVALID_STATE, "当前状态不允许取消")

    if visit.flow_instance_id:
        from app.modules.approval import engine

        actor = (
            SYSTEM_ACTOR
            if actor_name == SYSTEM_ACTOR.name
            else SimpleNamespace(id=0, name=actor_name, username=actor_name, role_codes=[])
        )
        try:
            engine.withdraw(
                db,
                visit.flow_instance_id,
                actor,
                f"访客取消：{remark}" if remark else "访客取消",
                system=True,  # 单据持有人自助取消：内部代客录入的单 initiator 不是 0
            )
        except BizException as exc:
            if exc.code == R.APPROVAL_INVALID_STATE:
                raise BizException(R.VISITOR_INVALID_STATE, "已有审批人处理，无法取消，请联系被访人") from exc
            if exc.code != R.GENERIC_NOT_FOUND:
                raise
            # 实例已不存在（历史脏数据）→ 没有待办要撤，直接置 cancelled

    visit.status = "cancelled"
    if remark:
        visit.remark = (visit.remark + "\n" if visit.remark else "") + f"[取消] {remark}"
    vsvc.revoke_credential(db, visit)


def cancel(db: Session, token: str, remark: str = "", ip: str = "") -> dict:
    visit = _visit_by_token(db, token)
    cancel_row(db, visit, remark=remark)
    audit(
        db,
        user_id=None,
        module="visitor",
        action="visit_public_cancel",
        biz_type=BIZ_TYPE,
        biz_id=visit.id,
        detail={"visitNo": visit.visit_no},
        ip=ip,
    )
    return {"status": visit.status, "statusText": vsvc.VISIT_STATUS_CN.get(visit.status, visit.status)}


__all__ = [
    "BIZ_TYPE",
    "MAX_COMPANIONS",
    "SYSTEM_ACTOR",
    "apply",
    "cancel",
    "cancel_row",
    "company_options",
    "credential_qr",
    "invite_info",
    "lookup",
    "my",
    "visit_out",
    "zone_options",
]
