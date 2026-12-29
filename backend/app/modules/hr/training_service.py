"""员工培训（F04）与学习园地学时记录（F05）业务逻辑（0.110.0）。

核心边界：
- **能力上岗唯一凭证仍是 `hr_authorization`**：培训合格只触发「一键生成授权申请草稿」，不直接建有效授权、
  不自动提交审批；后续照常走既有 `hr_authorization` 审批（`pass_through=False`）。授权记录回填 `auth_id` 防重复建草稿。
- **培训与学习资源分开管理**：培训课程/记录是 `hr_training_course`/`hr_training_record`；学习记录薄表
  `hr_learning_record` 只记学时自报与管理员认定，文件实体全部复用 `kb_document` 与统一 ACL（`kb_permission`）。
- 培训记录 `status` 只有 `draft`（可改）/ `confirmed`（确认锁定）；学习记录 `draft/confirmed/rejected`。
- 全部函数**不 commit**，事务边界在 router。
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.hr.models import LearningRecord, TrainingCourse, TrainingRecord
from app.modules.modelcenter.numbers import next_unique_no


def add_months(d: date, months: int) -> date:
    m = d.month - 1 + int(months)
    y = d.year + m // 12
    m = m % 12 + 1
    last_day = [
        31,
        29 if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) else 28,
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ][m - 1]
    return date(y, m, min(d.day, last_day))


# ---------------- 培训课程 ----------------


def course_out(c: TrainingCourse) -> dict:
    return {
        "id": c.id,
        "courseNo": c.course_no or "",
        "title": c.title or "",
        "category": c.category or "",
        "stdCodes": c.std_codes or "",
        "deviceId": c.device_id,
        "authType": c.auth_type or "",
        "hours": float(c.hours) if c.hours is not None else None,
        "validMonths": c.valid_months,
        "passScore": float(c.pass_score) if c.pass_score is not None else None,
        "status": c.status,
        "remark": c.remark or "",
        "createTime": c.create_time.strftime("%Y-%m-%d %H:%M:%S") if c.create_time else "",
    }


def get_course(db: Session, cid: int) -> TrainingCourse:
    c = db.get(TrainingCourse, cid)
    if c is None or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "培训课程不存在或已删除")
    return c


def validate_course_payload(data: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    str_fields = {
        "title": ("title", 200),
        "category": ("category", 32),
        "stdCodes": ("std_codes", 500),
        "authType": ("auth_type", 20),
        "remark": ("remark", 500),
    }
    for k, (col, ln) in str_fields.items():
        if k in data:
            v = str(data[k] or "")[:ln]
            if k == "title" and not v.strip():
                raise BizException(R.GENERIC_PARAM, "课程名称不能为空")
            out[col] = v
    if not partial and not str(data.get("title") or "").strip():
        raise BizException(R.GENERIC_PARAM, "课程名称不能为空")
    if "authType" in out and out["auth_type"] not in ("", "test_item", "device", "report_role", "signer"):
        raise BizException(R.GENERIC_PARAM, "建议授权类型只能是 test_item / device / report_role / signer 或留空")
    for k, col in (("deviceId", "device_id"),):
        if k in data:
            out[col] = int(data[k]) if data[k] not in (None, "", 0) else None
    for k, col in (("validMonths", "valid_months"),):
        if k in data:
            v = data[k]
            out[col] = int(v) if v not in (None, "") else None
            if out[col] is not None and (out[col] < 1 or out[col] > 120):
                raise BizException(R.GENERIC_PARAM, "有效期月数必须在 1~120 之间")
    for k, col in (("hours", "hours"), ("passScore", "pass_score")):
        if k in data:
            v = data[k]
            out[col] = float(v) if v not in (None, "") else None
    if "pass_score" in out and out["pass_score"] is not None and (out["pass_score"] < 0 or out["pass_score"] > 100):
        raise BizException(R.GENERIC_PARAM, "合格分数线必须在 0~100 之间")
    if "status" in data and data["status"] in ("enabled", "disabled"):
        out["status"] = data["status"]
    return out


def create_course(db: Session, data: dict[str, Any], user: User) -> TrainingCourse:
    vals = validate_course_payload(data)
    vals.pop("course_no", None)
    row = TrainingCourse(
        course_no=next_unique_no(db, "training_course", TrainingCourse, "course_no"),
        create_by=user.id,
        update_by=user.id,
        **vals,
    )
    db.add(row)
    db.flush()
    return row


def update_course(db: Session, row: TrainingCourse, data: dict[str, Any], user: User) -> TrainingCourse:
    vals = validate_course_payload(data, partial=True)
    for col, val in vals.items():
        setattr(row, col, val)
    row.update_by = user.id
    db.flush()
    return row


# ---------------- 培训记录 ----------------


def get_course_map(db: Session, course_ids: list[int]) -> dict[int, TrainingCourse]:
    ids = [int(x) for x in course_ids if x]
    if not ids:
        return {}
    return {int(c.id): c for c in db.scalars(select(TrainingCourse).where(TrainingCourse.id.in_(ids))).all()}


def record_out(r: TrainingRecord, course: TrainingCourse | None = None) -> dict:
    return {
        "id": r.id,
        "recordNo": r.record_no or "",
        "courseId": r.course_id,
        "courseTitle": course.title if course else "",
        "courseNo": course.course_no if course else "",
        "authType": (course.auth_type or "") if course else "",
        "userId": r.user_id,
        "userName": r.user_name or "",
        "deptId": r.dept_id,
        "deptName": r.dept_name or "",
        "trainDate": r.train_date.isoformat() if r.train_date else "",
        "examScore": float(r.exam_score) if r.exam_score is not None else None,
        "result": r.result,
        "certNo": r.cert_no or "",
        "expireDate": r.expire_date.isoformat() if r.expire_date else "",
        "authId": r.auth_id,
        "status": r.status,
        "remark": r.remark or "",
        "createTime": r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
    }


def _calc_expire(db: Session, course: TrainingCourse, train_date: date | None) -> date | None:
    if course.valid_months and train_date:
        return add_months(train_date, course.valid_months)
    return None


def create_training_record(db: Session, data: dict[str, Any], user: User) -> TrainingRecord:
    from app.modules.auth.models import User as SysUser

    course = get_course(db, int(data.get("courseId") or 0))
    if course.status != "enabled":
        raise BizException(R.GENERIC_PARAM, "课程已停用，不能登记新培训记录")
    uid = int(data.get("userId") or 0)
    u = db.get(SysUser, uid)
    if u is None or u.deleted or u.status != "enabled":
        raise BizException(R.GENERIC_PARAM, "参训员工不存在、已删除或已停用")
    train_date = date.fromisoformat(str(data["trainDate"])[:10]) if data.get("trainDate") else date.today()
    expire = (
        date.fromisoformat(str(data["expireDate"])[:10])
        if data.get("expireDate")
        else _calc_expire(db, course, train_date)
    )
    result = str(data.get("result") or "pending")
    if result not in ("pending", "pass", "fail", "absent"):
        raise BizException(R.GENERIC_PARAM, "考核结果只能是 pending / pass / fail / absent")
    score = float(data["examScore"]) if data.get("examScore") not in (None, "") else None
    _check_pass_score(course, result, score)
    row = TrainingRecord(
        record_no=next_unique_no(db, "training_record", TrainingRecord, "record_no"),
        course_id=course.id,
        user_id=u.id,
        user_name=u.name or u.username or "",
        dept_id=u.dept_id,
        dept_name=u.dept_name or "",
        train_date=train_date,
        exam_score=score,
        result=result,
        cert_no=str(data.get("certNo") or "")[:64],
        expire_date=expire,
        auth_id=None,
        status="draft",
        remark=str(data.get("remark") or "")[:500],
        create_by=user.id,
        update_by=user.id,
    )
    db.add(row)
    db.flush()
    return row


def _check_pass_score(course: TrainingCourse, result: str, score: float | None) -> None:
    if result == "pass" and course.pass_score is not None and score is not None and score < float(course.pass_score):
        raise BizException(
            R.GENERIC_PARAM,
            f"考核分数 {score:g} 低于课程合格分数线 {float(course.pass_score):g}，不能判定为合格",
        )


def update_training_record(db: Session, row: TrainingRecord, data: dict[str, Any], user: User) -> TrainingRecord:
    if row.status != "draft":
        raise BizException(R.GENERIC_PARAM, "已确认的培训记录已锁定，不可修改考核成绩（如需更正请新增更正说明记录）")
    course = get_course(db, row.course_id)
    result = str(data.get("result", row.result) or "pending")
    if result not in ("pending", "pass", "fail", "absent"):
        raise BizException(R.GENERIC_PARAM, "考核结果只能是 pending / pass / fail / absent")
    score = float(data["examScore"]) if data.get("examScore") not in (None, "") else row.exam_score
    if "examScore" in data and data.get("examScore") in (None, ""):
        score = None
    _check_pass_score(course, result, score)
    row.result = result
    row.exam_score = score
    for k, col, ln in (("certNo", "cert_no", 64), ("remark", "remark", 500)):
        if k in data:
            setattr(row, col, str(data[k] or "")[:ln])
    if "trainDate" in data and data["trainDate"]:
        row.train_date = date.fromisoformat(str(data["trainDate"])[:10])
        if course.valid_months:
            row.expire_date = _calc_expire(db, course, row.train_date)
    if "expireDate" in data:
        row.expire_date = date.fromisoformat(str(data["expireDate"])[:10]) if data["expireDate"] else None
    row.update_by = user.id
    db.flush()
    return row


def confirm_training_record(db: Session, row: TrainingRecord, user: User) -> TrainingRecord:
    if row.status == "confirmed":
        return row
    if row.result == "pending":
        raise BizException(R.GENERIC_PARAM, "考核结果仍是「待考核(pending)」，不能确认归档（请先填写考核结果）")
    course = get_course(db, row.course_id)
    _check_pass_score(course, row.result, float(row.exam_score) if row.exam_score is not None else None)
    row.status = "confirmed"
    row.update_by = user.id
    db.flush()
    if row.result == "pass" and (course.auth_type or "").strip():
        from app.modules.modelcenter.recipients import notify_by_perm

        notify_by_perm(
            db,
            "hr:authorization:create",
            f"员工培训合格可申请授权：{row.user_name}",
            f"{row.user_name} 完成课程「{course.title}」考核合格（记录 "
            f"{row.record_no}），可在培训记录页一键发起「{course.auth_type}」上岗授权申请。",
            biz_type="hr_training_record",
            biz_id=row.id,
            link="/hr/training-records",
            exclude_user_id=user.id,
        )
    return row


def create_auth_draft_from_record(db: Session, row: TrainingRecord, user: User):
    """培训合格后「一键生成授权申请草稿」（不自动提交、不直接生效，回填 auth_id 幂等）。"""
    from app.modules.hr import authorization as auth_svc
    from app.modules.hr.models import HrAuthorization

    if row.status != "confirmed" or row.result != "pass":
        raise BizException(R.GENERIC_PARAM, "只有已确认（confirmed）且考核合格（pass）的培训记录才能发起授权申请")
    course = get_course(db, row.course_id)
    if not (course.auth_type or "").strip():
        raise BizException(
            R.GENERIC_PARAM, "该课程未配置建议授权类型（authType 为空 = 纯培训不发授权），不能转授权申请"
        )
    if row.auth_id:
        existing = db.get(HrAuthorization, row.auth_id)
        if existing is not None and not existing.deleted:
            return existing

    valid_to = datetime.combine(row.expire_date, time(23, 59, 59)) if row.expire_date else None
    a = HrAuthorization(
        auth_no=next_unique_no(db, "hr_authorization", HrAuthorization, "auth_no"),
        user_id=row.user_id,
        user_name=row.user_name,
        dept_id=row.dept_id,
        dept_name=row.dept_name or "",
        auth_type=course.auth_type,
        role_code="",
        scope_method=(course.std_codes or "")[:64],
        scope_params="",
        scope_device_id=course.device_id if course.auth_type == "device" else None,
        scope_device_name="",
        scope_domain="",
        scope_json="",
        valid_from=datetime.now(),
        valid_to=valid_to,
        status=auth_svc.STATUS_DRAFT,
        remark=f"由培训记录 {row.record_no}（{course.title}）合格一键预填生成草稿，须提交授权审批后生效",
        create_by=user.id,
        update_by=user.id,
    )
    db.add(a)
    db.flush()
    auth_svc.write_event(
        db,
        a,
        event_type="create",
        from_status="",
        to_status=auth_svc.STATUS_DRAFT,
        operator_id=user.id,
        operator_name=user.name or "",
        reason=f"培训记录 {row.record_no} 考核合格预填授权草稿",
    )
    row.auth_id = a.id
    row.update_by = user.id
    db.flush()
    return a


# ---------------- 学习园地薄记录 ----------------


def learning_out(r: LearningRecord) -> dict:
    return {
        "id": r.id,
        "userId": r.user_id,
        "userName": r.user_name or "",
        "resourceType": r.resource_type or "kb_doc",
        "resourceId": r.resource_id,
        "resourceTitle": r.resource_title or "",
        "learnDate": r.learn_date.isoformat() if r.learn_date else "",
        "durationMinutes": r.duration_minutes or 0,
        "progressPct": r.progress_pct or 0,
        "note": r.note or "",
        "confirmedHours": float(r.confirmed_hours) if r.confirmed_hours is not None else None,
        "status": r.status,
        "confirmedBy": r.confirmed_by or "",
        "confirmedAt": r.confirmed_at.strftime("%Y-%m-%d %H:%M:%S") if r.confirmed_at else "",
    }


def create_learning_record(db: Session, data: dict[str, Any], user: User) -> LearningRecord:
    from app.modules.knowledge.models import Document

    doc_id = int(data.get("resourceId") or 0)
    doc = db.get(Document, doc_id)
    if doc is None or doc.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "学习资料文档不存在")
    dur = int(data.get("durationMinutes") or 0)
    pct = int(data.get("progressPct") or 0)
    if dur < 1 or dur > 1440:
        raise BizException(R.GENERIC_PARAM, "自报学习时长分钟须在 1~1440 之间")
    if pct < 0 or pct > 100:
        raise BizException(R.GENERIC_PARAM, "学习进度百分比须在 0~100 之间")
    row = LearningRecord(
        user_id=user.id,
        user_name=user.name or user.username or "",
        resource_type="kb_doc",
        resource_id=doc.id,
        resource_title=(doc.title or "")[:255],
        learn_date=date.fromisoformat(str(data["learnDate"])[:10]) if data.get("learnDate") else date.today(),
        duration_minutes=dur,
        progress_pct=pct,
        note=str(data.get("note") or "")[:500],
        confirmed_hours=None,
        status="draft",
        confirmed_by="",
        create_by=user.id,
        update_by=user.id,
    )
    db.add(row)
    db.flush()
    return row


def review_learning_record(db: Session, row: LearningRecord, data: dict[str, Any], user: User) -> LearningRecord:
    act = str(data.get("action") or "")
    if act == "confirm":
        hrs = float(data.get("confirmedHours") or 0)
        if hrs <= 0 or hrs > 100:
            raise BizException(R.GENERIC_PARAM, "认定学时必须是大于 0 且不超过 100 的数字")
        row.confirmed_hours = hrs
        row.status = "confirmed"
    elif act == "reject":
        row.status = "rejected"
        if data.get("note"):
            row.note = f"{row.note or ''} [驳回:{str(data['note'])[:200]}]"[:500]
    else:
        raise BizException(R.GENERIC_PARAM, "认定动作只能是 confirm 或 reject")
    row.confirmed_by = (user.name or user.username or "")[:64]
    row.confirmed_at = datetime.now()
    row.update_by = user.id
    db.flush()
    return row


# ---------------- 扫描提醒 ----------------


def scan_training_expiry(db: Session) -> dict[str, int]:
    """培训合格证书/复训到期提醒：只生成提醒事项与通知，不自动暂停 hr_authorization。"""
    from app.modules.opsitem import service as ops_svc
    from app.modules.settings import service as settings_svc

    warn_days = int(settings_svc.get_value(db, "hr.training.expire_warn_days") or 30)
    limit_day = date.today() + timedelta(days=warn_days)
    rows = list(
        db.scalars(
            select(TrainingRecord).where(
                TrainingRecord.deleted == 0,
                TrainingRecord.status == "confirmed",
                TrainingRecord.result == "pass",
                TrainingRecord.expire_date.is_not(None),
                TrainingRecord.expire_date <= limit_day,
            )
        ).all()
    )
    for r in rows:
        days = (r.expire_date - date.today()).days if r.expire_date else 0
        ops_svc.ensure_item(
            db,
            item_type="training_expire",
            dedupe_key=f"training_expire:{r.id}:{r.expire_date.isoformat() if r.expire_date else ''}",
            title=f"培训/复训资格{'已到期' if days < 0 else '临期'}：{r.user_name} {r.record_no}",
            content=f"培训考核合格有效期至 {r.expire_date}（剩余 "
            f"{days} 天）。请安排复训评估；逾期未复训是否暂停上岗授权由授权管理员人工决定（不自动暂停）。",
            biz_type="hr_training_record",
            biz_id=r.id,
            biz_no=r.record_no or "",
            priority="high" if days < 0 else "normal",
            assignee_id=r.user_id,
            link="/hr/training-records",
        )
    return {"count": len(rows)}


def preview_text_of(res: dict[str, Any]) -> str:
    txt = str(res.get("text") or "").strip()
    if not txt and res.get("html"):
        txt = re.sub(r"<[^>]+>", " ", str(res["html"]))
        txt = re.sub(r"\s+", " ", txt).strip()
    return txt[:18000]
