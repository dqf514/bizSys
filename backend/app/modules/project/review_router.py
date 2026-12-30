"""项目评审 / 评审意见路由（模型中心 0.35.0，prefix `/project`）。

与 `project/router.py`、`project/quote_router.py` **同前缀分文件**。

端点：

- 评审轮次：`GET /project/reviews` · `GET /project/reviews/counts` · `GET /project/reviews/{rid}` ·
  `POST /project/reviews` · `PUT /project/reviews/{rid}` · `DELETE /project/reviews/{rid}` ·
  `GET /project/reviews/{rid}/transitions` · `POST /project/reviews/{rid}/transition`
- 评审意见：`POST /project/reviews/{rid}/items` · `PUT /project/review-items/{iid}` ·
  `DELETE /project/review-items/{iid}` · `POST /project/review-items/{iid}/close` ·
  `POST /project/review-items/{iid}/reopen`

**`/reviews/counts` 必须声明在 `/reviews/{rid}` 之前**（FastAPI 按声明顺序匹配）。

闭环口径（两处共用同一个判定）：
① 关闭意见必须填关闭证据；② **意见未全部关闭不得关闭评审轮次**（`REVIEW_FLOW` 的 `close` 边守卫）；
③ 结项门禁 `review_closed` 读同一张表（`project/gates.py`）。
"""

from __future__ import annotations

import re
from datetime import date, datetime

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.common import recycle
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.common.transitions import apply_transition, flow_states, transitions_out
from app.common.upload_policy import resolve as resolve_upload_policy
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_any_perm, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.modelcenter.schemas import TransitionIn
from app.modules.modelcenter.status_canon import label_of
from app.modules.project import schemas as S
from app.modules.project import service as svc
from app.modules.project.flows import REVIEW_FLOW, open_review_items
from app.modules.project.models import Project, ProjectReview, ProjectReviewItem

router = APIRouter(prefix="/project", tags=["project"], route_class=EnvelopeRoute)

#: 流转端点的入口权限：任一边权限或 `project:review:transition` 即可调用；
#: **具体那条边的权限仍由 `apply_transition` 单独校验**（入口宽、边严）。
REVIEW_TRANSITION_PERMS: tuple[str, ...] = tuple(
    sorted({e.perm for e in REVIEW_FLOW.edges if e.perm} | {"project:review:transition"})
)
require_review_transition = require_any_perm(*REVIEW_TRANSITION_PERMS)


def _d(v) -> str:
    return v.strftime("%Y-%m-%d") if isinstance(v, date) else (v or "")


def _t(v) -> str:
    return v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else (v or "")


def _load_review(db: Session, rid: int) -> ProjectReview:
    row = db.get(ProjectReview, rid)
    if not row or row.deleted:
        raise BizException(R.PROJECT_REVIEW_NOT_FOUND)
    return row


def _load_item(db: Session, iid: int) -> ProjectReviewItem:
    row = db.get(ProjectReviewItem, iid)
    if not row or row.deleted:
        raise BizException(R.PROJECT_REVIEW_ITEM_NOT_FOUND)
    return row


def _load_project(db: Session, pid: int) -> Project:
    project = db.get(Project, pid)
    if not project or project.deleted:
        raise BizException(R.PROJECT_NOT_FOUND)
    return project


def _item_out(row: ProjectReviewItem) -> dict:
    return {
        "id": row.id,
        "reviewId": row.review_id,
        "projectId": row.project_id,
        "partLocation": row.part_location or "",
        "viewName": row.view_name or "",
        "description": row.description or "",
        "ownerId": row.owner_id,
        "ownerName": row.owner_name or "",
        "dueDate": _d(row.due_date),
        "status": row.status,
        "closeEvidence": row.close_evidence or "",
        "closedAt": _t(row.closed_at),
        "closedBy": row.closed_by,
        "closedByName": row.closed_by_name or "",
        "createTime": _t(row.create_time),
    }


def _csv_ints(raw: str | None) -> list[int]:
    out: list[int] = []
    for part in (raw or "").split(","):
        p = part.strip()
        if p.isdigit():
            n = int(p)
            if n > 0 and n not in out:
                out.append(n)
    return out


def _review_out(row: ProjectReview, item_count: int = 0, open_count: int = 0) -> dict:
    return {
        "id": row.id,
        "projectId": row.project_id,
        "projectNo": row.project_no or "",
        "roundNo": row.round_no,
        "revision": row.revision or "",
        "title": row.title or "",
        "wbsCode": row.wbs_code or "",
        "reviewDate": _d(row.review_date),
        "participants": row.participants or "",
        "customerParticipants": row.customer_participants or "",
        "internalParticipantIds": _csv_ints(row.internal_participant_ids),
        "conclusion": row.conclusion or "",
        "status": row.status,
        "statusText": label_of(REVIEW_FLOW.code, row.status),
        "remark": row.remark or "",
        "closedAt": _t(row.closed_at),
        "closedBy": row.closed_by,
        "closedByName": row.closed_by_name or "",
        "itemCount": item_count,
        "openItemCount": open_count,
        "version": row.version,
        "createTime": _t(row.create_time),
        "updateTime": _t(row.update_time),
    }


def _review_attachment_out(row: att.Attachment) -> dict:
    return {
        **att.base_out(row, f"/project/review-attachments/{row.id}/download"),
        "ownerType": row.owner_type or "",
        "ownerId": row.owner_id,
    }


def _apply_review_people(db: Session, row: ProjectReview, body: S.ReviewIn) -> None:
    ids: list[int] = []
    for uid in body.internal_participant_ids:
        if uid and uid not in ids:
            ids.append(uid)
    users_by_id: dict[int, User] = {}
    if ids:
        users_by_id = {
            u.id: u
            for u in db.scalars(
                select(User).where(User.id.in_(ids), User.deleted == 0, User.status == "enabled")
            ).all()
        }
        missing = [i for i in ids if i not in users_by_id]
        if missing:
            raise BizException(R.GENERIC_PARAM, f"HMVIC 参与人包含不存在或已停用的人员：{missing[:5]}")
    cust_names: list[str] = []
    for name in re.split(r"[,，、]", body.customer_participants or ""):
        clean = name.strip()
        if clean and clean not in cust_names:
            cust_names.append(clean[:64])
    cust_names = cust_names[:30]
    row.customer_participants = ",".join(cust_names)[:500]
    row.internal_participant_ids = ",".join(str(i) for i in ids)
    internal_names = [(users_by_id[i].name or users_by_id[i].username) for i in ids]
    if body.customer_participants.strip() or ids:
        row.participants = ", ".join(cust_names + internal_names)[:500]
    else:
        row.participants = (body.participants or "")[:500]


def _bind_review_attachments(db: Session, row: ProjectReview, attachment_ids: list[int], current: User) -> None:
    ids: list[int] = []
    for aid in attachment_ids or []:
        if aid and aid not in ids:
            ids.append(aid)
    if not ids:
        return
    found = list(
        db.scalars(
            select(att.Attachment).where(
                att.Attachment.domain == "project_review",
                att.Attachment.id.in_(ids),
                att.Attachment.deleted == 0,
            )
        ).all()
    )
    found_ids = {a.id for a in found}
    if any(aid not in found_ids for aid in ids):
        raise BizException(R.GENERIC_NOT_FOUND, "评审附件不存在或已删除")
    att.bind(db, found, owner_type="project_review", owner_id=row.id, user=current, allow_same_owner=True)


def _attach_review_meta(db: Session, rows: list[ProjectReview], items: list[dict]) -> list[dict]:
    uid_set: set[int] = set()
    for r in rows:
        uid_set.update(_csv_ints(r.internal_participant_ids))
    name_map: dict[int, str] = {}
    if uid_set:
        for u in db.scalars(select(User).where(User.id.in_(list(uid_set)), User.deleted == 0)).all():
            name_map[u.id] = u.name or u.username
    by_id = {r.id: r for r in rows}
    a_map = att.map_of(db, "project_review", "project_review", [r.id for r in rows])
    for item in items:
        r = by_id.get(int(item["id"]))
        ids = _csv_ints(r.internal_participant_ids) if r else []
        item["internalParticipantNames"] = [name_map.get(i, str(i)) for i in ids]
        item["attachments"] = [_review_attachment_out(a) for a in a_map.get(int(item["id"]), [])]
    return items


def _item_counts(db: Session, review_ids: list[int]) -> dict[int, tuple[int, int]]:
    """每个评审轮次的（意见总数，未关闭数）。"""
    if not review_ids:
        return {}
    rows = db.execute(
        select(ProjectReviewItem.review_id, ProjectReviewItem.status, func.count())
        .where(ProjectReviewItem.review_id.in_(review_ids), ProjectReviewItem.deleted == 0)
        .group_by(ProjectReviewItem.review_id, ProjectReviewItem.status)
    ).all()
    out: dict[int, list[int]] = {}
    for review_id, status, cnt in rows:
        acc = out.setdefault(int(review_id), [0, 0])
        acc[0] += int(cnt)
        if status != "closed":
            acc[1] += int(cnt)
    return {k: (v[0], v[1]) for k, v in out.items()}


# ---------------- 评审轮次 ----------------


@router.get("/reviews")
def list_reviews(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("project:review:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(ProjectReview),
        ProjectReview,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["project_no", "title", "participants", "revision"],
        filter_cols={"status", "conclusion", "project_id", "wbs_code"},
        range_cols={"review_date", "create_time"},
        sort_cols={"id", "round_no", "review_date", "status", "create_time", "update_time"},
    )
    rows = list(db.scalars(stmt).all())
    counts = _item_counts(db, [r.id for r in rows])
    items = [_review_out(r, *counts.get(r.id, (0, 0))) for r in rows]
    items = _attach_review_meta(db, rows, items)
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/reviews/counts")
def review_counts(
    user: User = Depends(require_perm("project:review:list")),
    db: Session = Depends(get_db),
):
    """状态页签计数（`all` 永远在最左，其余按状态机顺序）。"""
    rows = db.execute(
        select(ProjectReview.status, func.count()).where(ProjectReview.deleted == 0).group_by(ProjectReview.status)
    ).all()
    counts = {status: cnt for status, cnt in rows}
    out = {"all": sum(counts.values())}
    for state in flow_states(REVIEW_FLOW):
        out[state] = counts.get(state, 0)
    return out


@router.get("/reviews/{rid}")
def get_review(
    rid: int,
    user: User = Depends(require_perm("project:review:list")),
    db: Session = Depends(get_db),
):
    row = _load_review(db, rid)
    items = [i for i in row.items if not i.deleted]
    data = _review_out(row, len(items), sum(1 for i in items if i.status != "closed"))
    data["items"] = [_item_out(i) for i in items]
    return _attach_review_meta(db, [row], [data])[0]


@router.post("/review-attachments/upload", status_code=201)
def upload_review_attachment(
    request: Request,
    file: UploadFile = File(...),
    current: User = Depends(require_any_perm("project:review:create", "project:review:edit")),
    db: Session = Depends(get_db),
):
    """上传评审附件（先归上传人未绑定，保存评审时按 attachmentIds 绑定；走统一附件魔数校验与上传设置中心）。"""
    pol = resolve_upload_policy(db, "project_review")
    row = att.save_upload(
        db,
        file,
        domain="project_review",
        allowed_ext=pol.allowed_ext,
        max_bytes=pol.max_mb * 1024 * 1024,
        uploader=current,
        storage_dir="project_review",
    )
    audit(
        db, user_id=current.id, module="project", action="project_review_attachment_upload",
        biz_type="project_review", biz_id=row.id, detail={"fileName": row.file_name, "size": row.size},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _review_attachment_out(row)


def _load_review_attachment(db: Session, aid: int) -> att.Attachment:
    row = att.get(db, "project_review", aid)
    if not row:
        raise BizException(R.GENERIC_NOT_FOUND, "附件不存在或已删除")
    if row.owner_type == "project_review" and row.owner_id:
        parent = db.get(ProjectReview, int(row.owner_id))
        if not parent or parent.deleted:
            raise BizException(R.GENERIC_NOT_FOUND, "附件所属评审已删除")
    return row


@router.get("/review-attachments/{aid}/download")
def download_review_attachment(
    aid: int,
    current: User = Depends(require_perm("project:review:list")),
    db: Session = Depends(get_db),
):
    row = _load_review_attachment(db, aid)
    if not row.owner_id and row.uploader_id != current.id:
        if "project:review:edit" not in (current.perm_codes or set()) and "super" not in (current.role_codes or set()):
            raise BizException(R.AUTH_FORBIDDEN, http_status=403)
    return att.file_response(row, inline=True)


@router.delete("/review-attachments/{aid}")
def delete_review_attachment(
    aid: int,
    request: Request,
    current: User = Depends(require_any_perm("project:review:edit", "project:review:create")),
    db: Session = Depends(get_db),
):
    row = _load_review_attachment(db, aid)
    can_edit = "project:review:edit" in (current.perm_codes or set()) or "super" in (current.role_codes or set())
    if not can_edit and row.uploader_id != current.id:
        raise BizException(R.AUTH_FORBIDDEN, http_status=403)
    if row.owner_type == "project_review" and row.owner_id:
        parent = db.get(ProjectReview, int(row.owner_id))
        if parent and parent.status != "open":
            raise BizException(R.PROJECT_REVIEW_INVALID_STATE, "评审已关闭，附件不允许删除")
    att.soft_delete(db, row, user=current, module="project")
    audit(
        db, user_id=current.id, module="project", action="project_review_attachment_delete",
        biz_type="project_review", biz_id=row.owner_id or aid, detail={"attachmentId": aid, "fileName": row.file_name},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": aid, "deleted": True}


@router.post("/reviews", status_code=201)
def create_review(
    body: S.ReviewIn,
    request: Request,
    current: User = Depends(require_perm("project:review:create")),
    db: Session = Depends(get_db),
):
    project = _load_project(db, body.project_id)
    exists = db.scalar(
        select(ProjectReview.id).where(
            ProjectReview.project_id == project.id,
            ProjectReview.round_no == body.round_no,
            ProjectReview.deleted == 0,
        )
    )
    if exists:
        raise BizException(R.PROJECT_REVIEW_INVALID_STATE, f"该项目已存在第 {body.round_no} 轮评审")
    row = ProjectReview(
        project_id=project.id,
        project_no=project.project_no,
        round_no=body.round_no,
        revision=body.revision,
        title=body.title,
        wbs_code=body.wbs_code,
        review_date=body.review_date,
        participants=body.participants,
        conclusion=body.conclusion,
        status="open",
        remark=body.remark,
        create_by=current.id,
    )
    _apply_review_people(db, row, body)
    db.add(row)
    db.flush()
    _bind_review_attachments(db, row, body.attachment_ids, current)
    audit(
        db, user_id=current.id, module="project", action="project_review_create",
        biz_type="prj_review", biz_id=row.id,
        detail={"projectNo": project.project_no, "roundNo": row.round_no, "revision": row.revision},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _attach_review_meta(db, [row], [_review_out(row)])[0]


@router.put("/reviews/{rid}")
def update_review(
    rid: int,
    body: S.ReviewIn,
    request: Request,
    current: User = Depends(require_perm("project:review:edit")),
    db: Session = Depends(get_db),
):
    """改评审轮次（**已关闭的轮次是证据，不允许改**）。"""
    row = _load_review(db, rid)
    if row.status != "open":
        raise BizException(R.PROJECT_REVIEW_INVALID_STATE, "评审已关闭，不允许修改")
    if body.version is not None and body.version != row.version:
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK)
    if body.project_id != row.project_id:
        project = _load_project(db, body.project_id)
        row.project_id = project.id
        row.project_no = project.project_no
    dup = db.scalar(
        select(ProjectReview.id).where(
            ProjectReview.project_id == row.project_id,
            ProjectReview.round_no == body.round_no,
            ProjectReview.deleted == 0,
            ProjectReview.id != row.id,
        )
    )
    if dup:
        raise BizException(R.PROJECT_REVIEW_INVALID_STATE, f"该项目已存在第 {body.round_no} 轮评审")
    row.round_no = body.round_no
    row.revision = body.revision
    row.title = body.title
    row.wbs_code = body.wbs_code
    row.review_date = body.review_date
    _apply_review_people(db, row, body)
    row.conclusion = body.conclusion
    row.remark = body.remark
    row.update_by = current.id
    _bind_review_attachments(db, row, body.attachment_ids, current)
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_review_update",
        biz_type="prj_review", biz_id=row.id,
        detail={"projectNo": row.project_no, "roundNo": row.round_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _attach_review_meta(db, [row], [_review_out(row)])[0]


@router.delete("/reviews/{rid}")
def delete_review(
    rid: int,
    request: Request,
    current: User = Depends(require_perm("project:review:delete")),
    db: Session = Depends(get_db),
):
    """删除评审轮次（**仅未关闭的**；级联带意见一起进回收站）。"""
    row = _load_review(db, rid)
    if row.status != "open":
        raise BizException(R.PROJECT_REVIEW_INVALID_STATE, "评审已关闭，不允许删除")
    item_ids = [i.id for i in row.items if not i.deleted]
    recycle.soft_delete(
        db,
        ProjectReview,
        row,
        user=current,
        module="project",
        resource="ProjectReview",
        cascade=[(ProjectReviewItem, item_ids)],
    )
    audit(
        db, user_id=current.id, module="project", action="project_review_delete",
        biz_type="prj_review", biz_id=row.id,
        detail={"projectNo": row.project_no, "roundNo": row.round_no, "items": len(item_ids)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": rid, "deleted": True}


@router.get("/reviews/{rid}/transitions")
def review_transitions(
    rid: int,
    current: User = Depends(require_review_transition),
    db: Session = Depends(get_db),
):
    """当前可走的边（前端 `TransitionBar.vue` 的数据源；只读、不写库、不发事件）。"""
    row = _load_review(db, rid)
    return {
        "id": row.id,
        "status": row.status,
        "statusText": label_of(REVIEW_FLOW.code, row.status),
        "items": transitions_out(db, row, current, REVIEW_FLOW),
    }


@router.post("/reviews/{rid}/transition")
def review_transition(
    rid: int,
    body: TransitionIn,
    request: Request,
    current: User = Depends(require_review_transition),
    db: Session = Depends(get_db),
):
    """执行一次状态流转（统一状态机；事务边界与审计在本 router）。

    `close` 边带守卫「无未关闭意见」，不满足报 99113。
    """
    row = _load_review(db, rid)
    edge = apply_transition(db, row, body.action, current, body.values, flow=REVIEW_FLOW)
    if edge.action == "close":
        row.closed_at = svc.now()
        row.closed_by = current.id
        row.closed_by_name = current.name or ""
        db.flush()
    audit(
        db, user_id=current.id, module="project", action=f"project_review_{edge.action}",
        biz_type="prj_review", biz_id=row.id,
        detail={"projectNo": row.project_no, "roundNo": row.round_no, "from": edge.src, "to": edge.dst},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _attach_review_meta(db, [row], [_review_out(row)])[0]


# ---------------- 评审意见 ----------------


@router.post("/reviews/{rid}/items", status_code=201)
def create_review_item(
    rid: int,
    body: S.ReviewItemIn,
    request: Request,
    current: User = Depends(require_perm("project:reviewItem:create")),
    db: Session = Depends(get_db),
):
    """登记一条评审意见（评审关闭后不再接受新意见）。"""
    review = _load_review(db, rid)
    if review.status != "open":
        raise BizException(R.PROJECT_REVIEW_INVALID_STATE, "评审已关闭，不允许新增意见")
    if not body.description.strip():
        raise BizException(R.GENERIC_PARAM, "意见描述不能为空")
    row = ProjectReviewItem(
        review_id=review.id,
        project_id=review.project_id,
        part_location=body.part_location,
        view_name=body.view_name,
        description=body.description,
        owner_id=body.owner_id,
        owner_name=body.owner_name,
        due_date=body.due_date,
        status="open",
        create_by=current.id,
    )
    db.add(row)
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_review_item_create",
        biz_type="prj_review_item", biz_id=row.id,
        detail={"reviewId": review.id, "projectNo": review.project_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _item_out(row)


@router.put("/review-items/{iid}")
def update_review_item(
    iid: int,
    body: S.ReviewItemIn,
    request: Request,
    current: User = Depends(require_perm("project:reviewItem:edit")),
    db: Session = Depends(get_db),
):
    """改意见（**已关闭的意见是闭环证据，不允许改**）。"""
    row = _load_item(db, iid)
    if row.status == "closed":
        raise BizException(R.PROJECT_REVIEW_INVALID_STATE, "意见已关闭，不允许修改（先重新打开）")
    if not body.description.strip():
        raise BizException(R.GENERIC_PARAM, "意见描述不能为空")
    row.part_location = body.part_location
    row.view_name = body.view_name
    row.description = body.description
    row.owner_id = body.owner_id
    row.owner_name = body.owner_name
    row.due_date = body.due_date
    row.update_by = current.id
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_review_item_update",
        biz_type="prj_review_item", biz_id=row.id, detail={"reviewId": row.review_id},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _item_out(row)


@router.delete("/review-items/{iid}")
def delete_review_item(
    iid: int,
    request: Request,
    current: User = Depends(require_perm("project:reviewItem:delete")),
    db: Session = Depends(get_db),
):
    row = _load_item(db, iid)
    if row.status == "closed":
        raise BizException(R.PROJECT_REVIEW_INVALID_STATE, "意见已关闭，不允许删除（先重新打开）")
    recycle.soft_delete(db, ProjectReviewItem, row, user=current, module="project", resource="ProjectReviewItem")
    audit(
        db, user_id=current.id, module="project", action="project_review_item_delete",
        biz_type="prj_review_item", biz_id=row.id, detail={"reviewId": row.review_id},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": iid, "deleted": True}


@router.post("/review-items/{iid}/close")
def close_review_item(
    iid: int,
    body: S.ReviewItemCloseIn,
    request: Request,
    current: User = Depends(require_perm("project:reviewItem:close")),
    db: Session = Depends(get_db),
):
    """关闭意见（**必须填关闭证据** —— 这是评审闭环的判定依据）。"""
    row = _load_item(db, iid)
    if row.status == "closed":
        raise BizException(R.PROJECT_REVIEW_INVALID_STATE, "意见已关闭")
    row.status = "closed"
    row.close_evidence = body.close_evidence.strip()
    row.closed_at = svc.now()
    row.closed_by = current.id
    row.closed_by_name = current.name or ""
    row.update_by = current.id
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_review_item_close",
        biz_type="prj_review_item", biz_id=row.id,
        detail={"reviewId": row.review_id, "evidence": row.close_evidence},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _item_out(row)


@router.post("/review-items/{iid}/reopen")
def reopen_review_item(
    iid: int,
    request: Request,
    current: User = Depends(require_perm("project:reviewItem:close")),
    db: Session = Depends(get_db),
):
    """重新打开意见（关闭错了 / 整改不到位时用；历史关闭证据保留在轨迹里）。"""
    row = _load_item(db, iid)
    if row.status != "closed":
        raise BizException(R.PROJECT_REVIEW_INVALID_STATE, "意见未关闭")
    review = _load_review(db, row.review_id)
    if review.status != "open":
        raise BizException(R.PROJECT_REVIEW_INVALID_STATE, "评审已关闭，不允许重新打开意见")
    row.status = "open"
    row.closed_at = None
    row.closed_by = None
    row.closed_by_name = ""
    row.update_by = current.id
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_review_item_reopen",
        biz_type="prj_review_item", biz_id=row.id, detail={"reviewId": row.review_id},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _item_out(row)


def open_item_count(db: Session, rid: int) -> int:
    """该轮评审未关闭的意见数（出参与门禁共用；`flows.open_review_items` 是同一口径）。"""
    return open_review_items(db, _load_review(db, rid))
