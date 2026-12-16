"""用户反馈与产品建议 BBS（B13）路由，前缀 /api/v1/feedback。

- 提交 / 查看 / 附议 / 补充说明：**仅需登录**（全员可反馈）；
- 定级 / 流转 / 指派：`feedback:triage:edit`；
- 开发者答复：`feedback:reply:create`；内部备注：`feedback:internal:view`；
- 删除任意反馈：`feedback:item:delete`（提交人可删自己的未结案反馈）。

**路由顺序**：`/feedbacks/counts` 必须声明在 `/feedbacks/{fid}` 之前，
否则 FastAPI 会把 `counts` 当路径参数解析成 422。
"""

from datetime import date, datetime

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.client_ip import client_ip
from app.core.db import get_db
from app.core.deps import get_current_user, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.feedback import attachments as att
from app.modules.feedback import schemas as S
from app.modules.feedback import service as svc
from app.modules.feedback.models import (
    Feedback,
    FeedbackRead,
    FeedbackReply,
    FeedbackVote,
)

router = APIRouter(prefix="/feedback", tags=["feedback"], route_class=EnvelopeRoute)

# 兼容变量名：主程序按 `feedback_router` 引入
feedback_router = router


# ---------------- 序列化 ----------------


def _t(v) -> str:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    return v or ""


def _out_feedback(fb: Feedback, *, voted: bool = False, read: bool = False) -> dict:
    return {
        "id": fb.id,
        "caseNo": fb.case_no,
        "category": fb.category,
        "categoryText": svc.category_text(fb.category),
        "title": fb.title,
        "content": fb.content or "",
        "status": fb.status,
        "statusText": svc.status_text(fb.status),
        "severity": fb.severity or "",
        "moduleName": fb.module_name or "",
        "pagePath": fb.page_path or "",
        "pageUrl": fb.page_url or "",
        "userAgent": fb.user_agent or "",
        "clientIp": fb.client_ip or "",
        "appVersion": fb.app_version or "",
        "reporterId": fb.reporter_id,
        "reporterName": fb.reporter_name or "",
        "reporterDept": fb.reporter_dept or "",
        "assigneeId": fb.assignee_id,
        "assigneeName": fb.assignee_name or "",
        "duplicateOf": fb.duplicate_of or "",
        "resolution": fb.resolution or "",
        "tags": fb.tags or "",
        "isPublic": bool(fb.is_public),
        "voteCount": int(fb.vote_count or 0),
        "replyCount": int(fb.reply_count or 0),
        "viewCount": int(fb.view_count or 0),
        "firstReadAt": _t(fb.first_read_at),
        "firstReplyAt": _t(fb.first_reply_at),
        "resolvedAt": _t(fb.resolved_at),
        "resolvedByName": fb.resolved_by_name or "",
        "closedAt": _t(fb.closed_at),
        "lastActivityAt": _t(fb.last_activity_at),
        "voted": voted,
        "read": read,
        "createTime": _t(fb.create_time),
        "updateTime": _t(fb.update_time),
    }


def _out_reply(row: FeedbackReply, attachments: list[dict]) -> dict:
    return {
        "id": row.id,
        "feedbackId": row.feedback_id,
        "kind": row.kind,
        "content": row.content or "",
        "authorId": row.author_id,
        "authorName": row.author_name or "",
        "isDeveloper": bool(row.is_developer),
        "isInternal": bool(row.is_internal),
        "statusFrom": row.status_from or "",
        "statusTo": row.status_to or "",
        "attachments": attachments,
        "createTime": _t(row.create_time),
    }


def _load(db: Session, fid: int, user: User) -> Feedback:
    fb = svc.load(db, fid)
    svc.assert_can_view(db, fb, user)
    return fb


# ---------------- 截图 ----------------


@router.get("/attachment-policy")
def attachment_policy(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return att.attachment_policy(db)


@router.post("/attachments")
def upload_attachment(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = att.save_screenshot(db, file, user)
    db.commit()
    return att.attachment_out(row)


@router.get("/attachments/{aid}")
def download_attachment(
    aid: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return att.attachment_response(db, aid, user)


@router.delete("/attachments/{aid}")
def delete_attachment(
    aid: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    att.remove_unbound(db, aid, user)
    db.commit()
    return {"id": aid}


# ---------------- 反馈单 ----------------


@router.get("/feedbacks/counts")
def feedback_counts(
    scope: str = Query("all"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.counts(db, user, scope if scope in svc.SCOPES else "all")


@router.get("/feedbacks")
def list_feedbacks(
    request: Request,
    scope: str = Query("all"),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(Feedback),
        Feedback,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["case_no", "title", "content", "reporter_name", "module_name", "tags"],
        filter_cols={"category", "severity", "reporter_id", "assignee_id", "is_public"},
        range_cols={"create_time", "last_activity_at"},
        sort_cols={"id", "case_no", "create_time", "update_time", "last_activity_at", "vote_count", "status"},
        default_sort=("create_time", "desc"),
        extra_where=[*svc.visible_where(db, user), *svc.scope_where(db, user, scope)],
    )
    rows = list(db.scalars(stmt).all())
    ids = [r.id for r in rows]
    voted_ids = _voted_ids(db, user, ids)
    read_ids = _read_ids(db, user, ids)
    return {
        "items": [_out_feedback(r, voted=r.id in voted_ids, read=r.id in read_ids) for r in rows],
        "total": total,
        "page": page,
        "size": size,
    }


def _voted_ids(db: Session, user: User, ids: list[int]) -> set[int]:
    if not ids:
        return set()
    rows = db.scalars(
        select(FeedbackVote.feedback_id).where(
            FeedbackVote.user_id == user.id, FeedbackVote.deleted == 0, FeedbackVote.feedback_id.in_(ids)
        )
    ).all()
    return set(rows)


def _read_ids(db: Session, user: User, ids: list[int]) -> set[int]:
    if not ids:
        return set()
    rows = db.scalars(
        select(FeedbackRead.feedback_id).where(
            FeedbackRead.user_id == user.id, FeedbackRead.deleted == 0, FeedbackRead.feedback_id.in_(ids)
        )
    ).all()
    return set(rows)


@router.post("/feedbacks")
def create_feedback(
    payload: S.FeedbackIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fb = svc.create(
        db,
        user,
        category=payload.category,
        title=payload.title,
        content=payload.content,
        module_name=payload.module_name,
        page_path=payload.page_path,
        page_url=payload.page_url,
        user_agent=payload.user_agent or (request.headers.get("user-agent") or "")[:500],
        client_ip=client_ip(request),
        is_public=payload.is_public,
        attachment_ids=payload.attachment_ids,
    )
    audit(
        db,
        user_id=user.id,
        module="feedback",
        action="feedback_create",
        biz_type="feedback",
        biz_id=fb.id,
        detail={"caseNo": fb.case_no, "category": fb.category, "title": fb.title},
    )
    db.commit()
    return _out_feedback(fb)


@router.get("/feedbacks/{fid}")
def get_feedback(
    fid: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fb = _load(db, fid, user)
    fb.view_count = int(fb.view_count or 0) + 1
    svc.mark_read(db, fb, user)

    replies = list(
        db.scalars(
            select(FeedbackReply)
            .where(FeedbackReply.feedback_id == fid, FeedbackReply.deleted == 0)
            .order_by(FeedbackReply.id)
        ).all()
    )
    if not svc.can_view_internal(db, user):
        replies = [r for r in replies if not r.is_internal]
    reply_ids = [r.id for r in replies]
    attachments = att.attachments_of_feedback(db, fid, reply_ids)
    by_reply: dict[int, list[dict]] = {}
    own: list[dict] = []
    for row in attachments:
        out = att.attachment_out(row)
        if row.ref_type == att.REF_REPLY and row.ref_id:
            by_reply.setdefault(int(row.ref_id), []).append(out)
        else:
            own.append(out)
    db.commit()
    data = _out_feedback(fb, voted=svc.has_voted(db, fb, user), read=svc.has_read(db, fb, user))
    data["attachments"] = own
    data["replies"] = [_out_reply(r, by_reply.get(r.id, [])) for r in replies]
    data["canTriage"] = svc.is_developer(db, user)
    data["canReplyAsDev"] = svc.can_reply_as_dev(db, user)
    data["canViewInternal"] = svc.can_view_internal(db, user)
    data["canConfirm"] = fb.reporter_id == user.id and fb.status == "resolved"
    data["canReopen"] = fb.reporter_id == user.id and fb.status in ("resolved", "closed")
    return data


@router.put("/feedbacks/{fid}")
def update_feedback(
    fid: int,
    payload: S.FeedbackUpdateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fb = _load(db, fid, user)
    if fb.reporter_id != user.id:
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "仅提交人可编辑反馈", http_status=403)
    if fb.status not in ("open", "in_progress"):
        raise BizException(R.FEEDBACK_INVALID_STATE, "反馈已进入处理流程，不能再编辑")
    if payload.category is not None:
        fb.category = payload.category
    if payload.title is not None:
        fb.title = payload.title.strip() or fb.title
    if payload.content is not None:
        fb.content = payload.content
    if payload.is_public is not None:
        fb.is_public = 1 if payload.is_public else 0
    if payload.attachment_ids is not None:
        # 只允许追加本人未绑定的截图；已绑定的截图不因编辑而解绑
        svc.bind_attachments(db, user, payload.attachment_ids, feedback_id=fb.id)
    fb.update_by = user.id
    audit(db, user_id=user.id, module="feedback", action="feedback_update", biz_type="feedback", biz_id=fb.id)
    db.commit()
    return _out_feedback(fb)


@router.delete("/feedbacks/{fid}")
def delete_feedback(
    fid: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fb = _load(db, fid, user)
    is_owner = fb.reporter_id == user.id
    if not is_owner and not svc.has_perm(db, user, svc.PERM_DELETE):
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "无权删除该反馈", http_status=403)
    if is_owner and not svc.has_perm(db, user, svc.PERM_DELETE) and fb.status not in ("open", "in_progress"):
        raise BizException(R.FEEDBACK_INVALID_STATE, "反馈已进入处理流程，请联系开发者删除")
    reply_ids = list(
        db.scalars(select(FeedbackReply.id).where(FeedbackReply.feedback_id == fid, FeedbackReply.deleted == 0)).all()
    )
    recycle.soft_delete(
        db,
        Feedback,
        fb,
        user=user,
        module="feedback",
        resource="Feedback",
        title=f"{fb.case_no} {fb.title}",
        cascade=[(FeedbackReply, reply_ids)],
    )
    audit(
        db,
        user_id=user.id,
        module="feedback",
        action="feedback_delete",
        biz_type="feedback",
        biz_id=fb.id,
        detail={"caseNo": fb.case_no},
    )
    db.commit()
    return {"id": fid}


@router.post("/feedbacks/{fid}/vote")
def vote_feedback(
    fid: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fb = _load(db, fid, user)
    voted = svc.toggle_vote(db, fb, user)
    db.commit()
    return {"id": fid, "voted": voted, "voteCount": int(fb.vote_count or 0)}


@router.post("/feedbacks/{fid}/read")
def read_feedback(
    fid: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fb = _load(db, fid, user)
    marked = svc.mark_read(db, fb, user)
    db.commit()
    return {"id": fid, "read": marked, "firstReadAt": _t(fb.first_read_at)}


@router.post("/feedbacks/{fid}/triage")
def triage_feedback(
    fid: int,
    payload: S.TriageIn,
    user: User = Depends(require_perm(svc.PERM_TRIAGE)),
    db: Session = Depends(get_db),
):
    fb = svc.load(db, fid)
    # 只提交「请求里真正带了」的字段 —— 没带的字段传 `UNSET`（不改），显式传空 = 清空
    sent = payload.model_fields_set
    changes = svc.triage(
        db,
        fb,
        user,
        severity=payload.severity if "severity" in sent else svc.UNSET,
        status=payload.status if "status" in sent else svc.UNSET,
        assignee_id=payload.assignee_id if "assignee_id" in sent else svc.UNSET,
        duplicate_of=payload.duplicate_of if "duplicate_of" in sent else svc.UNSET,
        tags=payload.tags if "tags" in sent else svc.UNSET,
        comment=payload.comment,
    )
    audit(
        db,
        user_id=user.id,
        module="feedback",
        action="feedback_triage",
        biz_type="feedback",
        biz_id=fb.id,
        detail=changes or {"noop": True},
    )
    db.commit()
    return {"id": fid, "changes": changes, "feedback": _out_feedback(fb)}


@router.post("/feedbacks/{fid}/replies")
def reply_feedback(
    fid: int,
    payload: S.ReplyIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fb = _load(db, fid, user)
    reply = svc.add_reply(
        db,
        fb,
        user,
        kind=payload.kind,
        content=payload.content,
        attachment_ids=payload.attachment_ids,
        next_status=payload.next_status,
    )
    audit(
        db,
        user_id=user.id,
        module="feedback",
        action="feedback_reply",
        biz_type="feedback",
        biz_id=fb.id,
        detail={"kind": reply.kind, "statusTo": reply.status_to},
    )
    reply_atts = att.attachments_of_reply(db, reply.id)
    db.commit()
    return {
        "reply": _out_reply(reply, [att.attachment_out(a) for a in reply_atts]),
        "feedback": _out_feedback(fb, voted=svc.has_voted(db, fb, user), read=svc.has_read(db, fb, user)),
    }


@router.post("/feedbacks/{fid}/confirm")
def confirm_feedback_resolved(
    fid: int,
    payload: S.FeedbackConfirmIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """提交人确认已解决：resolved（已处理）→ closed（已关闭）。"""
    fb = _load(db, fid, user)
    reply = svc.confirm_resolved(db, fb, user, content=payload.content)
    audit(
        db,
        user_id=user.id,
        module="feedback",
        action="feedback_confirm",
        biz_type="feedback",
        biz_id=fb.id,
        detail={"caseNo": fb.case_no, "statusTo": "closed"},
    )
    db.commit()
    return {
        "reply": _out_reply(reply, []),
        "feedback": _out_feedback(fb, voted=svc.has_voted(db, fb, user), read=svc.has_read(db, fb, user)),
    }


@router.post("/feedbacks/{fid}/reopen")
def reopen_feedback(
    fid: int,
    payload: S.FeedbackReopenIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """提交人复议 / 未解决：resolved 或 closed → open，退回待处理队列。"""
    fb = _load(db, fid, user)
    reply = svc.reopen_by_reporter(db, fb, user, content=payload.content)
    audit(
        db,
        user_id=user.id,
        module="feedback",
        action="feedback_reopen",
        biz_type="feedback",
        biz_id=fb.id,
        detail={"caseNo": fb.case_no, "statusTo": "open", "reason": payload.content[:200]},
    )
    db.commit()
    return {
        "reply": _out_reply(reply, []),
        "feedback": _out_feedback(fb, voted=svc.has_voted(db, fb, user), read=svc.has_read(db, fb, user)),
    }


@router.delete("/replies/{rid}")
def delete_reply(
    rid: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.get(FeedbackReply, rid)
    if not row or row.deleted:
        raise BizException(R.FEEDBACK_NOT_FOUND, "回复不存在")
    if row.author_id != user.id and not svc.has_perm(db, user, svc.PERM_TRIAGE):
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "仅回复人本人或开发者可删除", http_status=403)
    fb = svc.load(db, row.feedback_id)
    recycle.soft_delete(db, FeedbackReply, row, user=user, module="feedback", resource="FeedbackReply")
    if not row.is_internal:
        fb.reply_count = max(0, int(fb.reply_count or 0) - 1)
    audit(db, user_id=user.id, module="feedback", action="feedback_reply_delete", biz_type="feedback", biz_id=fb.id)
    db.commit()
    return {"id": rid}
