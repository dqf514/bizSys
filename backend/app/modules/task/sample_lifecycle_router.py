"""样品全生命周期路由（F02，0.110.0）：挂在 `/task` 前缀下（`/samples/{sid}/lifecycle...`）。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.task import sample_lifecycle as svc
from app.modules.task.models import TaskSample

router = APIRouter(prefix="/task", tags=["样品生命周期"], route_class=EnvelopeRoute)


def _load_sample(db: Session, sid: int) -> TaskSample:
    row = db.get(TaskSample, sid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "样品记录不存在")
    return row


@router.get("/samples/{sid}/lifecycle")
def get_sample_lifecycle(
    sid: int,
    current: User = Depends(require_perm("task:sample:list")),
    db: Session = Depends(get_db),
):
    s = _load_sample(db, sid)
    return {"sampleId": s.id, **svc.sample_ext_fields(s), "inStock": s.in_stock}


@router.put("/samples/{sid}/lifecycle")
def put_sample_lifecycle(
    sid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    s = _load_sample(db, sid)
    svc.update_lifecycle_attrs(db, s, payload, current)
    audit(
        db,
        user_id=current.id,
        module="task",
        action="sample_lifecycle_update",
        biz_type="task_sample",
        biz_id=s.id,
        detail={"sampleNo": s.sample_no, **svc.sample_ext_fields(s)},
    )
    db.commit()
    return {"sampleId": s.id, **svc.sample_ext_fields(s)}


@router.post("/samples/{sid}/dispose")
def dispose_sample_endpoint(
    sid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    s = _load_sample(db, sid)
    res = svc.dispose_sample(db, s, payload, current)
    detail: dict = {"mode": payload.get("mode"), "sampleDisposed": res["sampleDisposed"]}
    if res.get("destroyDraft"):
        detail["destroyNo"] = res["destroyDraft"]["destroyNo"]
    audit(
        db,
        user_id=current.id,
        module="task",
        action="sample_dispose",
        biz_type="task_sample",
        biz_id=s.id,
        detail=detail,
        strict=True,
        reason=str(payload.get("note") or "")[:400],
    )
    db.commit()
    return res


@router.post("/samples/{sid}/destructive-check")
def destructive_check_endpoint(
    sid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("task:edit")),
    db: Session = Depends(get_db),
):
    s = _load_sample(db, sid)
    res = svc.check_destructive_authorization(db, s, str(payload.get("note") or ""), current)
    audit(
        db,
        user_id=current.id,
        module="task",
        action="sample_destructive_check",
        biz_type="task_sample",
        biz_id=s.id,
        detail={"mode": res["mode"], "destructiveAllowed": s.destructive_allowed},
        strict=True,
        reason=str(payload.get("note") or "样品已具备破坏性试验授权标记")[:400],
    )
    db.commit()
    return res
