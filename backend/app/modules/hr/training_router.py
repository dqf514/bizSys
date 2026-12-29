"""员工培训（F04）与学习园地（F05）路由（0.110.0，前缀 `/hr` 同前缀分文件）。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams, page_result
from app.core import response as R
from app.core.db import get_db
from app.core.deps import get_current_user, require_any_perm, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.hr import training_service as svc
from app.modules.hr.models import LearningRecord, TrainingCourse, TrainingRecord

router = APIRouter(prefix="/hr", tags=["培训与学习园地"], route_class=EnvelopeRoute)


# ---------------- 培训课程 ----------------


@router.get("/training-courses")
def list_courses(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_any_perm("hr:trainingCourse:list", "hr:trainingRecord:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(TrainingCourse),
        TrainingCourse,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["course_no", "title", "std_codes"],
        filter_cols={"status", "category", "auth_type"},
        sort_cols={"id", "course_no", "create_time"},
    )
    rows = list(db.scalars(stmt).all())
    return page_result([svc.course_out(r) for r in rows], total, page, size)


@router.post("/training-courses", status_code=201)
def create_course_endpoint(
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("hr:trainingCourse:create")),
    db: Session = Depends(get_db),
):
    row = svc.create_course(db, payload, current)
    audit(
        db,
        user_id=current.id,
        module="hr",
        action="training_course_create",
        biz_type="hr_training_course",
        biz_id=row.id,
        detail={"courseNo": row.course_no},
    )
    db.commit()
    return svc.course_out(row)


@router.get("/training-courses/{cid}")
def get_course_endpoint(
    cid: int,
    current: User = Depends(require_any_perm("hr:trainingCourse:list", "hr:trainingRecord:list")),
    db: Session = Depends(get_db),
):
    return svc.course_out(svc.get_course(db, cid))


@router.put("/training-courses/{cid}")
def update_course_endpoint(
    cid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("hr:trainingCourse:edit")),
    db: Session = Depends(get_db),
):
    row = svc.update_course(db, svc.get_course(db, cid), payload, current)
    audit(
        db,
        user_id=current.id,
        module="hr",
        action="training_course_update",
        biz_type="hr_training_course",
        biz_id=row.id,
        detail={"courseNo": row.course_no},
    )
    db.commit()
    return svc.course_out(row)


@router.delete("/training-courses/{cid}")
def delete_course_endpoint(
    cid: int,
    current: User = Depends(require_perm("hr:trainingCourse:delete")),
    db: Session = Depends(get_db),
):
    from app.common import recycle

    row = svc.get_course(db, cid)
    used = (
        db.scalar(
            select(func.count())
            .select_from(TrainingRecord)
            .where(TrainingRecord.course_id == cid, TrainingRecord.deleted == 0)
        )
        or 0
    )
    if used:
        raise BizException(R.GENERIC_PARAM, f"该课程下已有 {used} 条培训记录，不可删除（可将课程状态改为停用）")
    recycle.soft_delete(db, TrainingCourse, row, user=current, module="hr", resource="training_course", title=row.title)
    audit(
        db, user_id=current.id, module="hr", action="training_course_delete", biz_type="hr_training_course", biz_id=cid
    )
    db.commit()
    return None


# ---------------- 培训记录 ----------------


@router.get("/training-records/mine")
def my_training_records(
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = list(
        db.scalars(
            select(TrainingRecord)
            .where(TrainingRecord.user_id == current.id, TrainingRecord.deleted == 0)
            .order_by(TrainingRecord.id.desc())
            .limit(100)
        ).all()
    )
    cmap = svc.get_course_map(db, [r.course_id for r in rows])
    return {"items": [svc.record_out(r, cmap.get(r.course_id)) for r in rows], "total": len(rows)}


@router.get("/training-records/counts")
def training_record_counts(
    current: User = Depends(require_perm("hr:trainingRecord:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(TrainingRecord.status, func.count())
        .where(TrainingRecord.deleted == 0)
        .group_by(TrainingRecord.status)
    ).all()
    data = {s: int(n) for s, n in rows if s}
    data["all"] = sum(data.values())
    return data


@router.get("/training-records")
def list_training_records(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user_id: int = Query(0, alias="userId"),
    current: User = Depends(require_perm("hr:trainingRecord:list")),
    db: Session = Depends(get_db),
):
    extra = [TrainingRecord.user_id == user_id] if user_id else []
    stmt, total = apply_list_filters(
        select(TrainingRecord),
        TrainingRecord,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["record_no", "user_name", "cert_no"],
        filter_cols={"user_id", "course_id", "result", "status"},
        sort_cols={"id", "train_date", "create_time"},
        extra_where=extra or None,
    )
    rows = list(db.scalars(stmt).all())
    cmap = svc.get_course_map(db, [r.course_id for r in rows])
    return page_result([svc.record_out(r, cmap.get(r.course_id)) for r in rows], total, page, size)


@router.post("/training-records", status_code=201)
def create_training_record_endpoint(
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("hr:trainingRecord:create")),
    db: Session = Depends(get_db),
):
    row = svc.create_training_record(db, payload, current)
    audit(
        db,
        user_id=current.id,
        module="hr",
        action="training_record_create",
        biz_type="hr_training_record",
        biz_id=row.id,
        detail={"recordNo": row.record_no, "userId": row.user_id, "courseId": row.course_id},
    )
    db.commit()
    cmap = svc.get_course_map(db, [row.course_id])
    return svc.record_out(row, cmap.get(row.course_id))


@router.get("/training-records/{rid}")
def get_training_record_endpoint(
    rid: int,
    current: User = Depends(require_any_perm("hr:trainingRecord:list", "hr:trainingRecord:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(TrainingRecord, rid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "培训记录不存在")
    return svc.record_out(row, svc.get_course_map(db, [row.course_id]).get(row.course_id))


@router.put("/training-records/{rid}")
def update_training_record_endpoint(
    rid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("hr:trainingRecord:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(TrainingRecord, rid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "培训记录不存在")
    svc.update_training_record(db, row, payload, current)
    audit(
        db,
        user_id=current.id,
        module="hr",
        action="training_record_update",
        biz_type="hr_training_record",
        biz_id=row.id,
    )
    db.commit()
    return svc.record_out(row)


@router.post("/training-records/{rid}/confirm")
def confirm_training_record_endpoint(
    rid: int,
    current: User = Depends(require_perm("hr:trainingRecord:confirm")),
    db: Session = Depends(get_db),
):
    row = db.get(TrainingRecord, rid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "培训记录不存在")
    svc.confirm_training_record(db, row, current)
    audit(
        db,
        user_id=current.id,
        module="hr",
        action="training_record_confirm",
        biz_type="hr_training_record",
        biz_id=row.id,
        field_name="status",
        old_value="draft",
        new_value="confirmed",
        strict=True,
        reason=f"确认培训考核记录 {row.record_no}（结果 {row.result}）",
    )
    db.commit()
    return svc.record_out(row, svc.get_course_map(db, [row.course_id]).get(row.course_id))


@router.post("/training-records/{rid}/apply-authorization")
def apply_authorization_endpoint(
    rid: int,
    current: User = Depends(require_perm("hr:trainingRecord:auth")),
    db: Session = Depends(get_db),
):
    """一键生成上岗授权申请草稿（`status='draft'`，须再到人员授权提交审批走 hr_authorization 审批流）。"""
    row = db.get(TrainingRecord, rid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "培训记录不存在")
    a = svc.create_auth_draft_from_record(db, row, current)
    audit(
        db,
        user_id=current.id,
        module="hr",
        action="training_apply_authorization",
        biz_type="hr_training_record",
        biz_id=row.id,
        detail={"recordNo": row.record_no, "authId": a.id, "authNo": a.auth_no, "authStatus": a.status},
        strict=True,
        reason=f"培训合格预填授权草稿 {a.auth_no}（未自动提交、未生效）",
    )
    db.commit()
    return {"authId": a.id, "authNo": a.auth_no, "authStatus": a.status, "recordId": row.id}


# ---------------- 学习园地（ACL 由知识库统一权限层校验） ----------------


def _doc_can_preview(db: Session, user: User, row) -> bool:
    from app.modules.knowledge import service as ks

    try:
        ks.assert_doc_cap(db, user, row, "preview", any_of=True)
        return True
    except BizException:  # 无预览能力则不出现在学习园地
        return False


@router.get("/learning/materials")
def learning_materials(
    q: str = Query("", max_length=80),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=100),
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """员工可见且有预览权限的学习资料（复用知识库统一 ACL，不另写权限判断）。"""
    from app.modules.knowledge import service as ks
    from app.modules.knowledge.models import Document

    where, _scope = ks.visible_document_where(db, current)
    stmt = select(Document).where(Document.deleted == 0, where)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Document.title.like(like), Document.tags.like(like), Document.code.like(like)))
    candidates = list(db.scalars(stmt.order_by(Document.update_time.desc()).limit(500)).all())
    allowed = [d for d in candidates if _doc_can_preview(db, current, d)]
    total = len(allowed)
    chunk = allowed[(page - 1) * size : page * size]
    return {
        "items": [
            {
                "id": d.id,
                "title": d.title or "",
                "code": d.code or "",
                "ext": d.ext or "",
                "size": d.size or 0,
                "summary": (d.summary or "")[:200],
                "ownerName": d.owner_name or "",
                "updateTime": d.update_time.strftime("%Y-%m-%d %H:%M:%S") if d.update_time else "",
            }
            for d in chunk
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/learning/preview/{doc_id}")
def learning_preview(
    doc_id: int,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.modules.knowledge import service as ks
    from app.modules.knowledge.models import Document

    row = db.get(Document, doc_id)
    if row is None or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    ks.assert_doc_cap(db, current, row, "preview", any_of=True)
    return ks.document_preview(db, row)


@router.get("/learning/records")
def learning_records(
    user_id: int = Query(0, alias="userId"),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    can_review = ("hr:learning:review" in (current.perm_codes or [])) or ("super" in (current.role_codes or []))
    stmt = select(LearningRecord).where(LearningRecord.deleted == 0)
    if not can_review:
        stmt = stmt.where(LearningRecord.user_id == current.id)
    elif user_id:
        stmt = stmt.where(LearningRecord.user_id == user_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(LearningRecord.id.desc()).offset((page - 1) * size).limit(size)).all())
    return page_result([svc.learning_out(r) for r in rows], total, page, size)


@router.post("/learning/records", status_code=201)
def create_learning_record_endpoint(
    payload: dict = Body(default_factory=dict),
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.modules.knowledge import service as ks
    from app.modules.knowledge.models import Document

    doc_id = int(payload.get("resourceId") or 0)
    doc = db.get(Document, doc_id)
    if doc is None or doc.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "文档不存在")
    ks.assert_doc_cap(db, current, doc, "preview", any_of=True)
    row = svc.create_learning_record(db, payload, current)
    db.commit()
    return svc.learning_out(row)


@router.post("/learning/records/{lid}/review")
def review_learning_record_endpoint(
    lid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("hr:learning:review")),
    db: Session = Depends(get_db),
):
    row = db.get(LearningRecord, lid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "学习记录不存在")
    old_status = row.status
    svc.review_learning_record(db, row, payload, current)
    audit(
        db,
        user_id=current.id,
        module="hr",
        action="learning_record_review",
        biz_type="hr_learning_record",
        biz_id=row.id,
        field_name="status",
        old_value=old_status,
        new_value=row.status,
        detail={"confirmedHours": float(row.confirmed_hours) if row.confirmed_hours is not None else None},
    )
    db.commit()
    return svc.learning_out(row)


@router.post("/learning/ai-sync")
def sync_learning_to_ai(
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("admin:ai:knowledge")),
    db: Session = Depends(get_db),
):
    """显式把学习资料收录进 AI 知识库，并**强制指定可见范围**（批复 6：不得默认全员公开）。"""
    from app.modules.aicenter.models import KnowledgeEntry
    from app.modules.knowledge import service as ks
    from app.modules.knowledge.models import Document

    doc_id = int(payload.get("documentId") or 0)
    doc = db.get(Document, doc_id)
    if doc is None or doc.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "文档不存在")
    ks.assert_doc_cap(db, current, doc, "preview", any_of=True)
    raw_roles = payload.get("visibleRoles") or []
    if isinstance(raw_roles, str):
        role_codes = [x.strip() for x in raw_roles.split(",") if x.strip()]
    else:
        role_codes = [str(x).strip() for x in raw_roles if str(x).strip()]
    visibility = str(payload.get("visibility") or ("role" if role_codes else "creator"))
    if visibility not in ("creator", "role"):
        # 不允许通过此快捷同步直接设为全员公开（要全员公开请管理员去 AI 知识库管理页明确设置 all）
        visibility = "creator"
    if visibility == "role" and not role_codes:
        visibility = "creator"

    res = ks.document_preview(db, doc)
    text = svc.preview_text_of(res)
    if not text:
        raise BizException(R.GENERIC_PARAM, "该文档格式不支持服务端文本抽取，无法收录进 AI 知识库")
    marker = f"[来源 kb_doc:{doc.id}]"
    existing = db.scalar(
        select(KnowledgeEntry).where(
            KnowledgeEntry.deleted == 0,
            KnowledgeEntry.category == "learning_sync",
            KnowledgeEntry.content.like(f"{marker}%"),
        )
    )
    entry = existing or KnowledgeEntry(title=doc.title[:128], category="learning_sync", create_by=current.id)
    entry.title = (doc.title or f"文档{doc.id}")[:128]
    entry.content = f"{marker}\n{text}"[:19500]
    entry.visibility = visibility
    entry.visible_roles = ",".join(role_codes) if visibility == "role" else ""
    entry.update_by = current.id
    if existing is None:
        db.add(entry)
    db.flush()
    audit(
        db,
        user_id=current.id,
        module="hr",
        action="learning_ai_sync",
        biz_type="ai_knowledge",
        biz_id=entry.id,
        detail={"documentId": doc.id, "visibility": entry.visibility, "visibleRoles": entry.visible_roles},
        strict=True,
        reason="学习资料显式收录 AI 知识库并绑定可见范围",
    )
    db.commit()
    return {"id": entry.id, "visibility": entry.visibility, "visibleRoles": entry.visible_roles}


@router.post("/learning/scan-training-expiry")
def trigger_training_scan(
    current: User = Depends(require_perm("hr:trainingRecord:edit")),
    db: Session = Depends(get_db),
):
    res = svc.scan_training_expiry(db)
    db.commit()
    return res
