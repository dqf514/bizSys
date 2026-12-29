"""分包协同路由（P4-D / F11，0.108.0）：挂在既有 `/task` 前缀下（同前缀分文件惯例）。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, UploadFile
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.common.audit import record as audit
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.task import subcontract_service as svc
from app.modules.task.models import Task

router = APIRouter(prefix="/task", tags=["任务分包协同"], route_class=EnvelopeRoute)


def _load(db: Session, tid: int) -> Task:
    return svc.get_task_or_404(db, tid)


@router.get("/tasks/{tid}/subcontract")
def get_subcontract(
    tid: int,
    current: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    return svc.subcontract_out(db, t)


@router.put("/tasks/{tid}/subcontract")
def put_subcontract(
    tid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("task:subcontract:edit")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    old_no = t.subcontract_agreement_no
    svc.set_subcontract_config(db, t, payload, current)
    audit(
        db,
        user_id=current.id,
        module="task",
        action="task_subcontract_config",
        biz_type="task",
        biz_id=t.id,
        field_name="subcontract_supplier_id",
        old_value=str(old_no or ""),
        new_value=t.subcontract_agreement_no,
        detail={"supplierId": t.subcontract_supplier_id, "agreementNo": t.subcontract_agreement_no},
    )
    db.commit()
    return svc.subcontract_out(db, t)


@router.post("/tasks/{tid}/subcontract/consent-attachment")
def upload_consent_file(
    tid: int,
    file: UploadFile = File(...),
    current: User = Depends(require_perm("task:subcontract:consent")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    row = svc.upload_consent_attachment(db, t, file, current)
    audit(
        db,
        user_id=current.id,
        module="task",
        action="task_subcontract_consent_file_upload",
        biz_type="task",
        biz_id=t.id,
        detail={"attachmentId": row.id, "fileName": row.file_name},
    )
    db.commit()
    return att.base_out(row, f"/api/v1/task/tasks/{t.id}/subcontract/consent-attachment/{row.id}/download")


@router.get("/tasks/{tid}/subcontract/consent-attachment/{aid}/download")
def download_consent_file(
    tid: int,
    aid: int,
    current: User = Depends(require_perm("task:list")),
    db: Session = Depends(get_db),
):
    row = att.get(db, svc.CONSENT_DOMAIN, aid)
    if row is None or row.deleted or row.owner_type != "task" or row.owner_id != tid:
        raise BizException(R.GENERIC_NOT_FOUND, "同意凭证附件不存在")
    return att.file_response(row, inline=False)


@router.post("/tasks/{tid}/subcontract/consent")
def record_consent(
    tid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("task:subcontract:consent")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    svc.record_consent(db, t, payload, current)
    old, new, note, by = getattr(t, "_consent_audit", ("", t.client_consent_status, "", ""))
    audit(
        db,
        user_id=current.id,
        module="task",
        action="task_subcontract_consent",
        biz_type="task",
        biz_id=t.id,
        field_name="client_consent_status",
        old_value=old,
        new_value=new,
        detail={"clientConsentBy": by},
        strict=True,
        reason=note,
    )
    db.commit()
    return svc.subcontract_out(db, t)


@router.post("/tasks/{tid}/subcontract/confirm")
def confirm_subcontract(
    tid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("task:subcontract:edit")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    t_out, missing = svc.confirm_subcontract(db, t, payload, current)
    audit(
        db,
        user_id=current.id,
        module="task",
        action="task_subcontract_confirm",
        biz_type="task",
        biz_id=t.id,
        field_name="subcontract_result_status",
        old_value="",
        new_value=t_out.subcontract_result_status,
        detail={"missingItems": missing, "gateSoftOverride": bool(missing)},
        strict=True,
        reason=getattr(t_out, "_confirm_audit_note", ""),
    )
    db.commit()
    return svc.subcontract_out(db, t_out)


@router.post("/tasks/{tid}/subcontract/result")
def set_result(
    tid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("task:subcontract:edit")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    old_rs = t.subcontract_result_status or ""
    t = svc.set_result_status(db, t, payload, current)
    audit(
        db,
        user_id=current.id,
        module="task",
        action="task_subcontract_result",
        biz_type="task",
        biz_id=t.id,
        field_name="subcontract_result_status",
        old_value=old_rs,
        new_value=t.subcontract_result_status,
        strict=True,
        reason=getattr(t, "_result_audit_note", ""),
    )
    db.commit()
    return svc.subcontract_out(db, t)


@router.post("/tasks/{tid}/subcontract/sample-out")
def sample_out(
    tid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("task:subcontract:edit")),
    db: Session = Depends(get_db),
):
    t = _load(db, tid)
    raw_ids = payload.get("sampleIds") or []
    if not isinstance(raw_ids, list):
        raise BizException(R.GENERIC_PARAM, "sampleIds 必须是数组")
    n = svc.sample_out_to_supplier(db, t, [int(x) for x in raw_ids], str(payload.get("note") or ""), current)
    audit(
        db,
        user_id=current.id,
        module="task",
        action="task_subcontract_sample_out",
        biz_type="task",
        biz_id=t.id,
        detail={"sampleIds": [int(x) for x in raw_ids], "count": n},
        strict=True,
        reason=str(payload.get("note") or "样品发往分包方"),
    )
    db.commit()
    return {"outCount": n, "taskId": tid}
