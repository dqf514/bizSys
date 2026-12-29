"""齐套自动核算与人工确认解锁专用接口（prefix /mes，与 MES 台账同前缀分文件）。"""

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core.db import get_db
from app.core.deps import require_any_perm, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.core.schemas import CamelModel
from app.modules.auth.models import User
from app.modules.mes import kitting_service as ksvc
from app.modules.mes import service as mes_svc
from app.modules.mes.models import Kitting, KittingLine

router = APIRouter(prefix="/mes", tags=["齐套自动核算"], route_class=EnvelopeRoute)


class KitConfirmIn(CamelModel):
    acknowledge_unknown: bool = False
    note: str = Field("", max_length=500)


class KitContextIn(CamelModel):
    task_id: int | None = None
    manual_note: str = Field("", max_length=500)


class KitLineIn(CamelModel):
    check_dim: str = Field("material", max_length=20)
    ref_id: int | None = None
    ref_name: str = Field("", max_length=255)
    required_qty: float | None = None
    manual_note: str = Field("", max_length=500)


def _load_kit(db: Session, kid: int, lock: bool = False) -> Kitting:
    stmt = select(Kitting).where(Kitting.id == kid, Kitting.deleted == 0)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if not row:
        raise BizException(10002, "齐套单不存在")
    return row


@router.get("/kittings/{kid}/lines")
def kit_lines(
    kid: int,
    user: User = Depends(require_perm("mes:kitting:list")),
    db: Session = Depends(get_db),
):
    _load_kit(db, kid)
    rows = list(db.scalars(select(KittingLine).where(KittingLine.kitting_id == kid, KittingLine.deleted == 0)).all())
    return {"items": [ksvc.line_out(r) for r in rows]}


@router.post("/kittings/{kid}/recalc")
def kit_recalc(
    kid: int,
    current: User = Depends(require_any_perm("mes:kitting:recalc", "mes:kitting:edit")),
    db: Session = Depends(get_db),
):
    row = _load_kit(db, kid, lock=True)
    res = ksvc.recalc_kitting(db, row, current)
    audit(db, user_id=current.id, module="mes", action="kitting_recalc", biz_type="mes_kitting", biz_id=kid, detail=res)
    db.commit()
    return {"kitting": mes_svc.kitting_out(row), "result": res}


@router.post("/kittings/{kid}/confirm-kit")
def kit_confirm(
    kid: int,
    body: KitConfirmIn,
    request: Request,
    current: User = Depends(require_perm("mes:kitting:confirm")),
    db: Session = Depends(get_db),
):
    row = _load_kit(db, kid, lock=True)
    ksvc.confirm_kit(db, row, current, acknowledge_unknown=body.acknowledge_unknown, note=body.note)
    db.commit()
    return mes_svc.kitting_out(row)


@router.put("/kittings/{kid}/context")
def kit_context(
    kid: int,
    body: KitContextIn,
    current: User = Depends(require_perm("mes:kitting:edit")),
    db: Session = Depends(get_db),
):
    from app.modules.task.models import Task

    row = _load_kit(db, kid, lock=True)
    if body.task_id is not None:
        t = db.get(Task, body.task_id)
        if not t or t.deleted:
            raise BizException(10002, "关联任务不存在")
        row.task_id = t.id
    else:
        row.task_id = None
    row.manual_note = body.manual_note or ""
    row.version = int(row.version or 0) + 1
    row.update_by = current.id
    db.flush()
    audit(db, user_id=current.id, module="mes", action="kitting_context", biz_type="mes_kitting", biz_id=kid)
    db.commit()
    return mes_svc.kitting_out(row)


@router.post("/kittings/{kid}/lines")
def add_manual_line(
    kid: int,
    body: KitLineIn,
    current: User = Depends(require_perm("mes:kitting:edit")),
    db: Session = Depends(get_db),
):
    _load_kit(db, kid, lock=True)
    from app.modules.mes.kitting_service import DIM_LABELS

    ln = KittingLine(
        kitting_id=kid,
        check_dim=body.check_dim if body.check_dim in DIM_LABELS else "material",
        ref_id=body.ref_id,
        ref_code="",
        ref_name=body.ref_name or f"资源#{body.ref_id or ''}",
        required_qty=body.required_qty,
        check_result="unknown" if body.ref_id else "warn",
        source="manual",
        reason="人工补充检查项（重算时刷新实物状态）",
        manual_note=body.manual_note or "",
        create_by=current.id,
        update_by=current.id,
    )
    db.add(ln)
    db.flush()
    audit(db, user_id=current.id, module="mes", action="kitting_manual_line", biz_type="mes_kitting", biz_id=kid)
    db.commit()
    return ksvc.line_out(ln)
