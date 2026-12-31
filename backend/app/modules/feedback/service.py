"""用户反馈与产品建议 BBS（B13）业务规则。

约定：
- 本模块只接收同步 `Session`，**不自行 commit**（事务边界在 router）。
- 状态机、可见性、已读回执、附议、通知都在这里；router 只做依赖注入与序列化。
- **不 import `schemas`**（`schemas` 反过来 import 本模块取枚举），入参一律用关键字参数。
"""

import logging
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.notify import notify, users_with_perm
from app.core import response as R
from app.core.config import settings
from app.core.deps import SUPER_ROLE, user_perms, user_roles
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.feedback.models import (
    Feedback,
    FeedbackRead,
    FeedbackReply,
    FeedbackVote,
)
from app.modules.settings.service import get_value
from app.services.numbering import next_no

logger = logging.getLogger("bizsys")

#: 「没传这个字段」的哨兵 —— 定级接口要能区分「不改」与「显式清空」（见 `triage`）。
UNSET = object()

# ---------------- 权限码（必须登记进 init_data.MENU_TREE） ----------------

PERM_TRIAGE = "feedback:triage:edit"  # 定级 / 流转 / 指派 / 标记重复 / 关闭
PERM_REPLY = "feedback:reply:create"  # 以开发者身份答复（修复说明 / 排期 / 不予处理）
PERM_INTERNAL = "feedback:internal:view"  # 查看内部备注
PERM_DELETE = "feedback:item:delete"  # 删除任意反馈

# ---------------- 枚举 ----------------

CATEGORIES = ("bug", "suggestion", "feature", "other")
SEVERITIES = ("p0", "p1", "p2", "p3")
STATUSES = ("open", "in_progress", "resolved", "closed", "rejected", "duplicate")
REPLY_KINDS = (
    "comment",
    "fix",
    "plan",
    "release",
    "needmore",
    "wontfix",
    "duplicate",
    "internal",
    "verify",
    "reopen",
)

#: 处理状态机：key = 当前状态，value = 允许流转到的状态。
#: `resolved` 之后只能关闭或重新打开（提交人「没解决」），终态可由开发者重开。
TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"in_progress", "resolved", "rejected", "duplicate"}),
    "in_progress": frozenset({"open", "resolved", "rejected", "duplicate"}),
    "resolved": frozenset({"open", "in_progress", "closed"}),
    "closed": frozenset({"open", "in_progress"}),
    "rejected": frozenset({"open", "in_progress"}),
    "duplicate": frozenset({"open", "in_progress"}),
}

#: 回复类型 → 建议的下一状态（回复时顺带流转；`comment` 不流转）
KIND_NEXT_STATUS = {
    "fix": "resolved",
    "release": "resolved",
    "plan": "in_progress",
    "needmore": "in_progress",
    "wontfix": "rejected",
    "duplicate": "duplicate",
}

#: 回复类型 → 结案方式
KIND_RESOLUTION = {
    "fix": "fixed",
    "release": "fixed",
    "plan": "planned",
    "needmore": "planned",
    "wontfix": "wontfix",
    "duplicate": "duplicate",
}

#: 只有开发者能用的回复类型（提交人只能「补充说明」）
DEVELOPER_KINDS = frozenset({"fix", "plan", "release", "needmore", "wontfix", "duplicate", "internal"})

#: 尚未结案的状态（「未读」与「待处理」都只看这些）
OPEN_STATUSES = ("open", "in_progress")

#: 单人每小时最多提交条数（防刷屏；命中抛 66004）
MAX_PER_HOUR = 20

SCOPES = ("all", "mine", "assigned", "unread", "voted")


# ---------------- 身份判定 ----------------


def _has(db: Session, user: User, perm: str) -> bool:
    if SUPER_ROLE in user_roles(user, db):
        return True
    return perm in user_perms(user, db)


def has_perm(db: Session, user: User, perm: str) -> bool:
    """是否有某权限点（超管绕过）—— router 里的细粒度判定用。"""
    return _has(db, user, perm)


def is_developer(db: Session, user: User) -> bool:
    """有定级权限即视为开发者（反馈受理人）。"""
    return _has(db, user, PERM_TRIAGE)


def can_reply_as_dev(db: Session, user: User) -> bool:
    return _has(db, user, PERM_REPLY) or _has(db, user, PERM_TRIAGE)


def can_view_internal(db: Session, user: User) -> bool:
    return _has(db, user, PERM_INTERNAL) or _has(db, user, PERM_TRIAGE)


# ---------------- 可见性 ----------------


def visible_where(db: Session, user: User) -> list:
    """列表 / 计数的可见性条件。

    开发者（定级权限）看得到全部反馈 —— 这是他们受理工作的前提；
    其他用户只看得到公开反馈与自己提交的（含 `is_public=0` 的私密反馈）。
    """
    if is_developer(db, user):
        return []
    return [or_(Feedback.is_public == 1, Feedback.reporter_id == user.id)]


def can_view(db: Session, fb: Feedback, user: User) -> bool:
    if is_developer(db, user):
        return True
    return bool(fb.is_public) or fb.reporter_id == user.id


def assert_can_view(db: Session, fb: Feedback, user: User) -> None:
    if not can_view(db, fb, user):
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "无权查看该反馈", http_status=403)


def load(db: Session, fid: int) -> Feedback:
    fb = db.get(Feedback, fid)
    if not fb or fb.deleted:
        raise BizException(R.FEEDBACK_NOT_FOUND)
    return fb


def scope_where(db: Session, user: User, scope: str) -> list:
    """视图筛选：全部 / 我提交的 / 指派给我的 / 未读 / 我附议的。"""
    if scope == "mine":
        return [Feedback.reporter_id == user.id]
    if scope == "assigned":
        return [Feedback.assignee_id == user.id]
    if scope == "voted":
        return [
            exists(
                select(FeedbackVote.id).where(
                    FeedbackVote.feedback_id == Feedback.id,
                    FeedbackVote.user_id == user.id,
                    FeedbackVote.deleted == 0,
                )
            )
        ]
    if scope == "unread":
        if not is_developer(db, user):
            return [Feedback.id == 0]  # 非开发者没有「未读」概念 → 空集
        return [
            Feedback.status.in_(OPEN_STATUSES),
            ~exists(
                select(FeedbackRead.id).where(
                    FeedbackRead.feedback_id == Feedback.id,
                    FeedbackRead.user_id == user.id,
                    FeedbackRead.deleted == 0,
                )
            ),
        ]
    return []


# ---------------- 单号 ----------------


def next_case_no(db: Session) -> str:
    """反馈单号：走可配编号规则 `feedback_post`；规则缺失时回落时间戳 + 随机后缀。"""
    try:
        return next_no(db, "feedback_post")
    except BizException:
        now = datetime.now()
        return f"FB{now:%Y%m%d%H%M%S}{uuid4().hex[:4].upper()}"


# ---------------- 创建 ----------------


def assert_rate_limit(db: Session, user: User) -> None:
    since = datetime.now() - timedelta(hours=1)
    count = db.scalar(
        select(func.count(Feedback.id)).where(
            Feedback.reporter_id == user.id, Feedback.deleted == 0, Feedback.create_time >= since
        )
    )
    if int(count or 0) >= MAX_PER_HOUR:
        raise BizException(R.FEEDBACK_RATE_LIMITED, f"提交过于频繁，每小时最多 {MAX_PER_HOUR} 条")


def create(
    db: Session,
    user: User,
    *,
    category: str,
    title: str,
    content: str,
    module_name: str = "",
    page_path: str = "",
    page_url: str = "",
    user_agent: str = "",
    client_ip: str = "",
    is_public: bool = True,
    attachment_ids: list[int] | None = None,
) -> Feedback:
    assert_rate_limit(db, user)
    now = datetime.now()
    fb = Feedback(
        case_no=next_case_no(db),
        category=category,
        title=title,
        content=content,
        status="open",
        severity="",
        module_name=module_name,
        page_path=page_path,
        page_url=page_url,
        user_agent=user_agent,
        client_ip=client_ip,
        app_version=_app_version(),
        reporter_id=user.id,
        reporter_name=getattr(user, "name", "") or "",
        reporter_dept=getattr(user, "dept_name", "") or "",
        is_public=1 if is_public else 0,
        last_activity_at=now,
        create_by=user.id,
    )
    db.add(fb)
    db.flush()
    bind_attachments(db, user, attachment_ids or [], feedback_id=fb.id)
    db.flush()
    _notify_developers(
        db,
        fb,
        user,
        f"新反馈：{fb.title}",
        f"{fb.case_no} · {_CATEGORY_CN.get(fb.category, fb.category)} · 提交人 {fb.reporter_name}",
    )
    return fb


def _app_version() -> str:
    from app.core.config import settings

    return getattr(settings, "app_version", "") or ""


_CATEGORY_CN = {"bug": "缺陷", "suggestion": "建议", "feature": "新功能", "other": "其他"}
_STATUS_CN = {
    "open": "待处理",
    "in_progress": "处理中",
    "resolved": "已处理",
    "closed": "已关闭",
    "rejected": "不予处理",
    "duplicate": "重复",
}


def status_text(status: str) -> str:
    return _STATUS_CN.get(status, status)


def category_text(category: str) -> str:
    return _CATEGORY_CN.get(category, category)


# ---------------- 附件绑定 ----------------


def bind_attachments(
    db: Session,
    user: User,
    attachment_ids: list[int],
    *,
    feedback_id: int,
    reply_id: int | None = None,
) -> int:
    """把本人刚上传、尚未绑定的截图绑到反馈单（`reply_id` 非空时同时绑到回复）。

    只允许绑定**本人上传且尚未使用**的附件 —— 阻止把别人的附件 ID 塞进来
    （`allow_same_owner=False`：连"已绑到本单"的重放也拒绝）。
    回复截图**同时写 `owner_id=feedback_id`**：下载鉴权按反馈单的可见性判定，
    只写 `ref` 的话回复里的截图对提交人不可见。返回绑定条数。
    """
    from app.common import attachments as common_att
    from app.modules.feedback.attachments import DOMAIN, OWNER_FEEDBACK, REF_REPLY

    rows: list[common_att.Attachment] = []
    for aid in attachment_ids or []:
        row = common_att.get(db, DOMAIN, int(aid))
        if row is None or row.uploader_id != user.id or row.owner_id is not None or row.ref_id is not None:
            raise BizException(R.FEEDBACK_PERMISSION_DENIED, "含无权使用或已绑定的截图", http_status=403)
        rows.append(row)
    for index, row in enumerate(rows):
        row.sort_no = index
    common_att.bind(
        db,
        rows,
        owner_type=OWNER_FEEDBACK,
        owner_id=feedback_id,
        user=user,
        ref_type=REF_REPLY if reply_id else "",
        ref_id=reply_id,
        require_uploader=True,
        allow_same_owner=False,
        code=R.FEEDBACK_PERMISSION_DENIED,
        label="截图",
    )
    return len(rows)


# ---------------- 已读 ----------------


def mark_read(db: Session, fb: Feedback, user: User) -> bool:
    """开发者打开 case → 写已读回执；首次被开发者阅读时记 `first_read_at`。

    非开发者不写回执（提交人看自己的反馈不算「已受理」）。
    """
    if not is_developer(db, user):
        return False
    now = datetime.now()
    row = db.scalar(
        select(FeedbackRead).where(
            FeedbackRead.feedback_id == fb.id,
            FeedbackRead.user_id == user.id,
            FeedbackRead.deleted == 0,
        )
    )
    if row is None:
        db.add(FeedbackRead(feedback_id=fb.id, user_id=user.id, read_at=now, create_by=user.id))
    if fb.first_read_at is None and fb.reporter_id != user.id:
        fb.first_read_at = now
        fb.first_read_by = user.id
    db.flush()
    return True


def has_read(db: Session, fb: Feedback, user: User) -> bool:
    return bool(
        db.scalar(
            select(FeedbackRead.id).where(
                FeedbackRead.feedback_id == fb.id,
                FeedbackRead.user_id == user.id,
                FeedbackRead.deleted == 0,
            )
        )
    )


# ---------------- 附议 ----------------


def toggle_vote(db: Session, fb: Feedback, user: User) -> bool:
    """「我也遇到」：已附议则取消，未附议则附议。返回操作后是否处于已附议。"""
    row = db.scalar(
        select(FeedbackVote).where(
            FeedbackVote.feedback_id == fb.id,
            FeedbackVote.user_id == user.id,
            FeedbackVote.deleted == 0,
        )
    )
    if row is not None:
        recycle.soft_delete(db, FeedbackVote, row, user=user, module="feedback", resource="FeedbackVote")
        fb.vote_count = max(0, int(fb.vote_count or 0) - 1)
        voted = False
    else:
        db.add(FeedbackVote(feedback_id=fb.id, user_id=user.id, create_by=user.id))
        fb.vote_count = int(fb.vote_count or 0) + 1
        voted = True
    db.flush()
    return voted


def has_voted(db: Session, fb: Feedback, user: User) -> bool:
    return bool(
        db.scalar(
            select(FeedbackVote.id).where(
                FeedbackVote.feedback_id == fb.id,
                FeedbackVote.user_id == user.id,
                FeedbackVote.deleted == 0,
            )
        )
    )


# ---------------- 状态流转 ----------------


def assert_transition(fb: Feedback, status: str) -> None:
    if status == fb.status:
        return
    allowed = TRANSITIONS.get(fb.status, frozenset())
    if status not in allowed:
        raise BizException(
            R.FEEDBACK_INVALID_STATE,
            f"状态不允许从「{status_text(fb.status)}」流转到「{status_text(status)}」",
        )


def _apply_status(db: Session, fb: Feedback, user: User, status: str) -> bool:
    """执行状态流转（不含校验），返回是否真的变了。"""
    if not status or status == fb.status:
        return False
    assert_transition(fb, status)
    now = datetime.now()
    fb.status = status
    if status == "resolved":
        fb.resolved_at = now
        fb.resolved_by = user.id
        fb.resolved_by_name = getattr(user, "name", "") or ""
    if status == "closed":
        fb.closed_at = now
    if status in ("open", "in_progress"):
        fb.resolved_at = None
        fb.resolved_by = None
        fb.resolved_by_name = ""
        fb.closed_at = None
        if status == "open":
            fb.resolution = ""
    fb.last_activity_at = now
    return True


def triage(
    db: Session,
    fb: Feedback,
    user: User,
    *,
    severity=UNSET,
    status=UNSET,
    assignee_id=UNSET,
    duplicate_of=UNSET,
    tags=UNSET,
    comment: str = "",
) -> dict:
    """开发者定级 / 流转 / 指派 / 标记重复。返回变更摘要（供审计与前端提示）。

    五个可空字段用 `UNSET` 区分「没传」与「显式传空」：显式传空 = **清空**
    （取消指派 / 取消定级 / 清标签 / 取消重复指向），没传 = 不动。router 按
    `payload.model_fields_set` 决定传 `UNSET` 还是实际值。
    """
    changes: dict = {}
    now = datetime.now()

    if assignee_id is not UNSET:
        if assignee_id is None:
            if fb.assignee_id is not None:
                fb.assignee_id = None
                fb.assignee_name = ""
                changes["assigneeName"] = ""
        else:
            target = db.get(User, int(assignee_id))
            if not target or target.deleted:
                raise BizException(R.GENERIC_PARAM, "指派人不存在")
            fb.assignee_id = target.id
            fb.assignee_name = getattr(target, "name", "") or ""
            changes["assigneeName"] = fb.assignee_name

    if severity is not UNSET and severity != fb.severity:
        fb.severity = severity or ""
        changes["severity"] = fb.severity

    if tags is not UNSET and tags != fb.tags:
        fb.tags = tags or ""
        changes["tags"] = fb.tags

    if duplicate_of is not UNSET:
        value = (duplicate_of or "").strip()
        if value:
            other = db.scalar(select(Feedback).where(Feedback.case_no == value, Feedback.deleted == 0))
            if not other or other.id == fb.id:
                raise BizException(R.GENERIC_PARAM, f"重复指向的反馈单不存在：{value}")
        if value != fb.duplicate_of:
            fb.duplicate_of = value
            changes["duplicateOf"] = value

    if status is not UNSET and status and status != fb.status:
        if status == "closed":
            raise BizException(R.FEEDBACK_INVALID_STATE, "请先标记为已处理，由提交人确认后关闭（或提交人复议重开）")
        if status == "duplicate" and not fb.duplicate_of:
            raise BizException(R.FEEDBACK_INVALID_STATE, "标记为重复时必须填写重复的反馈单号")
        if _apply_status(db, fb, user, status):
            changes["status"] = status
            if status == "duplicate":
                fb.resolution = "duplicate"
            elif status == "rejected" and not fb.resolution:
                fb.resolution = "wontfix"
            elif status == "resolved" and not fb.resolution:
                fb.resolution = "fixed"

    if comment:
        _append_reply(
            db,
            fb,
            user,
            kind="comment",
            content=comment,
            is_developer=True,
            is_internal=False,
            status_from="",
            status_to="",
        )
        changes["comment"] = True

    if changes:
        fb.last_activity_at = now
        fb.update_by = user.id
        db.flush()
        if changes.get("status") or changes.get("severity"):
            _notify_reporter(
                db,
                fb,
                user,
                f"反馈已更新：{fb.title}",
                f"{fb.case_no} · 状态「{status_text(fb.status)}」"
                + (f" · 等级 {fb.severity.upper()}" if fb.severity else ""),
                email_summary=(f"状态更新为「{status_text(fb.status)}」" + (f"\n{comment}" if comment else "")),
            )
        if changes.get("assigneeName"):
            notify(
                db,
                [fb.assignee_id],
                f"反馈已指派给你：{fb.title}",
                f"{fb.case_no} · 等级 {fb.severity.upper() or '未定级'}",
                biz_type="feedback",
                biz_id=fb.id,
                link=f"/feedback/{fb.id}",
                exclude_user_id=user.id,
            )
    return changes


# ---------------- 回复 ----------------


def _append_reply(
    db: Session,
    fb: Feedback,
    user: User,
    *,
    kind: str,
    content: str,
    is_developer: bool,
    is_internal: bool,
    status_from: str,
    status_to: str,
    attachment_ids: list[int] | None = None,
) -> FeedbackReply:
    reply = FeedbackReply(
        feedback_id=fb.id,
        kind=kind,
        content=content,
        author_id=user.id,
        author_name=getattr(user, "name", "") or "",
        is_developer=1 if is_developer else 0,
        is_internal=1 if is_internal else 0,
        status_from=status_from,
        status_to=status_to,
        attachment_count=len(attachment_ids or []),
        create_by=user.id,
    )
    db.add(reply)
    db.flush()
    bind_attachments(db, user, attachment_ids or [], feedback_id=fb.id, reply_id=reply.id)
    return reply


def add_reply(
    db: Session,
    fb: Feedback,
    user: User,
    *,
    kind: str,
    content: str,
    attachment_ids: list[int] | None = None,
    next_status: str = "",
) -> FeedbackReply:
    """追加一条处理轨迹；开发者回复可顺带推进状态并通知提交人。"""
    if kind not in REPLY_KINDS:
        raise BizException(R.GENERIC_PARAM, f"未知的回复类型：{kind}")
    if kind in ("verify", "reopen"):
        raise BizException(R.GENERIC_PARAM, "确认/复议请使用对应操作")
    dev = can_reply_as_dev(db, user)
    if kind in DEVELOPER_KINDS and not dev:
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "仅开发者可发布该类型的答复", http_status=403)
    if kind == "internal" and not can_view_internal(db, user):
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "无权发布内部备注", http_status=403)
    if fb.reporter_id != user.id and not dev:
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "仅提交人或开发者可回复", http_status=403)

    is_internal = kind == "internal"
    status_from = fb.status
    status_to = ""
    if dev and kind != "internal":
        if next_status == "none":
            target = ""
        elif next_status:
            target = next_status
        else:
            target = KIND_NEXT_STATUS.get(kind, "")
        if target and target != fb.status:
            if target == "closed":
                raise BizException(R.FEEDBACK_INVALID_STATE, "请先标记为已处理，等待提交人确认后关闭")
            if target == "duplicate" and not fb.duplicate_of:
                raise BizException(R.FEEDBACK_INVALID_STATE, "标记为重复时必须先填写重复的反馈单号")
            if _apply_status(db, fb, user, target):
                status_to = target
                resolution = KIND_RESOLUTION.get(kind, "")
                if resolution:
                    fb.resolution = resolution

    now = datetime.now()
    reply = _append_reply(
        db,
        fb,
        user,
        kind=kind,
        content=content,
        is_developer=dev,
        is_internal=is_internal,
        status_from=status_from if status_to else "",
        status_to=status_to,
        attachment_ids=attachment_ids,
    )
    if not is_internal:
        fb.reply_count = int(fb.reply_count or 0) + 1
        if dev and fb.first_reply_at is None and fb.reporter_id != user.id:
            fb.first_reply_at = now
    fb.last_activity_at = now
    fb.update_by = user.id
    db.flush()

    if not is_internal:
        if dev:
            _notify_reporter(
                db,
                fb,
                user,
                f"反馈有新答复：{fb.title}",
                f"{fb.case_no} · {reply.author_name}：{reply.content[:60]}",
                email_summary=reply.content,
            )
        else:
            _notify_developers(
                db,
                fb,
                user,
                f"反馈有新补充：{fb.title}",
                f"{fb.case_no} · {reply.author_name}：{reply.content[:60]}",
            )
    return reply


# ---------------- 通知 ----------------


def _notify_developers(db: Session, fb: Feedback, actor: User, title: str, content: str) -> None:
    ids = list(users_with_perm(db, PERM_TRIAGE))
    if fb.assignee_id:
        ids.append(int(fb.assignee_id))
    if not ids:
        return
    notify(
        db,
        ids,
        title,
        content,
        biz_type="feedback",
        biz_id=fb.id,
        link=f"/feedback/{fb.id}",
        exclude_user_id=actor.id,
    )


def _notify_reporter(
    db: Session,
    fb: Feedback,
    actor: User,
    title: str,
    content: str,
    email_summary: str = "",
) -> None:
    if not fb.reporter_id or fb.reporter_id == actor.id:
        return
    notify(
        db,
        [int(fb.reporter_id)],
        title,
        content,
        biz_type="feedback",
        biz_id=fb.id,
        link=f"/feedback/{fb.id}",
        exclude_user_id=actor.id,
    )
    _send_feedback_email(db, fb, email_summary or content, strict=False)


#: 反馈通知邮件开关（sys_config，默认开启；设 false/0/off 可关闭）与详情链接对外基址
KEY_EMAIL_NOTIFY_ENABLED = "feedback.email_notify.enabled"
KEY_FEEDBACK_PUBLIC_BASE = "feedback.public_base_url"


def build_feedback_notice_email(db: Session, fb: Feedback, summary: str) -> tuple[str, str, str] | None:
    """构造反馈处理通知邮件 `(to, subject, body)`；开关关闭或提出者未填邮箱时返回 None。"""
    enabled = (get_value(db, KEY_EMAIL_NOTIFY_ENABLED, "true") or "true").strip().lower()
    if enabled in ("false", "0", "off", "no"):
        return None
    reporter = db.get(User, int(fb.reporter_id or 0))
    to = (getattr(reporter, "email", "") or "").strip() if reporter else ""
    if not to or "@" not in to:
        return None
    base = (
        get_value(db, KEY_FEEDBACK_PUBLIC_BASE, "") or settings.portal_base_url or "https://portal.hmvic.cn"
    ).rstrip("/")
    link = f"{base}/feedback/{int(fb.id)}"
    brief = (summary or "").strip()
    if len(brief) > 800:
        brief = brief[:800].rstrip() + "…"
    subject = f"【意见反馈处理通知】{fb.case_no} · {(fb.title or '')[:40]}"
    body = (
        f"{fb.reporter_name or (reporter.name if reporter else '') or '同事'}，您好：\n\n"
        f"您提交的反馈「{fb.title}」有新的处理进展。\n\n"
        f"反馈单号：{fb.case_no}\n"
        f"当前状态：{status_text(fb.status)}\n"
        f"处理说明：\n{brief or '详见链接中的处理记录'}\n\n"
        f"查看详情：{link}\n\n"
        f"—— HMVIC System 自动通知"
    )
    return to, subject, body


def _send_feedback_email(db: Session, fb: Feedback, summary: str, *, strict: bool) -> str:
    """发送反馈邮件（站内 _notify_reporter 调用 strict=False，SMTP 异常只记日志不回滚反馈）。

    返回 `send_email` 的结果（`real` / `debug`）或 `skipped` / `error`。
    """
    built = build_feedback_notice_email(db, fb, summary)
    if built is None:
        return "skipped"
    to, subject, body = built
    try:
        from app.modules.settings.notify import send_email

        return send_email(db, to, subject, body)
    except Exception as exc:  # noqa: BLE001 - 非严格模式下邮件故障不影响反馈业务
        if strict:
            raise
        logger.warning("反馈通知邮件发送失败（已忽略不影响反馈单）：fb=%s err=%s", fb.case_no, type(exc).__name__)
        return "error"


# ---------------- 提交人确认 / 复议重开（0.56.0，简单 CI 闭环） ----------------


def confirm_resolved(db: Session, fb: Feedback, user: User, *, content: str = "") -> FeedbackReply:
    """提交人确认已解决：resolved（已处理）→ closed（已关闭）。"""
    if fb.reporter_id != user.id:
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "仅反馈提交人可确认解决", http_status=403)
    if fb.status != "resolved":
        raise BizException(R.FEEDBACK_INVALID_STATE, "仅「已处理」状态可确认解决")
    status_from = fb.status
    if not _apply_status(db, fb, user, "closed"):
        raise BizException(R.FEEDBACK_INVALID_STATE, "当前状态不允许确认关闭")
    fb.resolution = fb.resolution or "fixed"
    now = datetime.now()
    reply = _append_reply(
        db,
        fb,
        user,
        kind="verify",
        content=(content or "").strip() or "提交人确认问题已解决",
        is_developer=False,
        is_internal=False,
        status_from=status_from,
        status_to="closed",
    )
    fb.reply_count = int(fb.reply_count or 0) + 1
    fb.last_activity_at = now
    fb.update_by = user.id
    db.flush()
    _notify_developers(
        db,
        fb,
        user,
        f"反馈已确认关闭：{fb.title}",
        f"{fb.case_no} · {getattr(user, 'name', '') or user.username} 已确认解决",
    )
    return reply


def reopen_by_reporter(db: Session, fb: Feedback, user: User, *, content: str) -> FeedbackReply:
    """提交人复议 / 未解决：resolved 或 closed → open，退回开发者待处理队列。"""
    if fb.reporter_id != user.id:
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "仅反馈提交人可复议重开", http_status=403)
    text = (content or "").strip()
    if not text:
        raise BizException(R.GENERIC_PARAM, "请填写复议说明")
    if fb.status not in ("resolved", "closed"):
        raise BizException(R.FEEDBACK_INVALID_STATE, "仅「已处理」或「已关闭」的反馈可复议重开")
    status_from = fb.status
    _apply_status(db, fb, user, "open")
    now = datetime.now()
    reply = _append_reply(
        db,
        fb,
        user,
        kind="reopen",
        content=text,
        is_developer=False,
        is_internal=False,
        status_from=status_from,
        status_to="open",
    )
    fb.reply_count = int(fb.reply_count or 0) + 1
    fb.last_activity_at = now
    fb.update_by = user.id
    db.flush()
    _notify_developers(
        db,
        fb,
        user,
        f"反馈被提交人复议重开：{fb.title}",
        f"{fb.case_no} · {getattr(user, 'name', '') or user.username}：{text[:60]}",
    )
    return reply


# ---------------- 计数 ----------------


def counts(db: Session, user: User, scope: str = "all") -> dict:
    """状态页签计数（`all` + 各状态）+ 视图计数（mine/assigned/unread/voted）。

    `all` 覆盖**全部状态**，与 `useListPage.loadCounts` 的「以后端为准」口径一致。
    """
    out: dict = dict.fromkeys(STATUSES, 0)
    rows = db.execute(
        select(Feedback.status, func.count(Feedback.id))
        .where(Feedback.deleted == 0, *visible_where(db, user), *scope_where(db, user, scope))
        .group_by(Feedback.status)
    ).all()
    for status, n in rows:
        if status in out:
            out[status] = int(n or 0)
    out["all"] = sum(out[s] for s in STATUSES)

    base = [Feedback.deleted == 0, *visible_where(db, user)]
    for name in ("mine", "assigned", "voted", "unread"):
        conds = scope_where(db, user, name)
        if name == "unread" and not is_developer(db, user):
            out[name] = 0
            continue
        out[name] = int(db.scalar(select(func.count(Feedback.id)).where(*base, *conds)) or 0)
    return out
