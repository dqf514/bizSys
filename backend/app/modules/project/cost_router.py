"""项目成本归集台账路由（模型中心 0.35.0，prefix `/project`）。

与 `project/router.py`、`project/quote_router.py`、`project/wbs_router.py` **同前缀分文件**。

端点：

- `GET /project/costs` · `GET /project/costs/summary?projectId=` · `GET /project/costs/{cid}` ·
  `POST /project/costs` · `PUT /project/costs/{cid}` · `DELETE /project/costs/{cid}` ·
  `POST /project/costs/export`

**`/costs/summary` 必须声明在 `/costs/{cid}` 之前**（FastAPI 按声明顺序匹配）。

口径：

- 本端点**只写人工行**（`source_type='manual'`）；报价基线 / 工时 / 工单 / 外协行由各自归集链路写，
  **改删一律拒绝**（否则台账会与报价 / 工时真相漂移）。
- 成本**永不与 `fin_settlement` 合并** —— 成本是内部口径，结算单是对客户口径。
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.project import schemas as S
from app.modules.project import service as svc
from app.modules.project.models import Project, ProjectCostLedger
from app.services.excel import export_xlsx_styled, now_filename

router = APIRouter(prefix="/project", tags=["project"], route_class=EnvelopeRoute)

#: 允许人工改删的来源（其余来源由归集链路写，改了就会与上游真相漂移）。
MANUAL_SOURCE = "manual"

EXPORT_COLS = [
    {"key": "projectNo", "label": "项目编号", "width": 18},
    {"key": "wbsCode", "label": "WBS 编码", "width": 12},
    {"key": "costTypeText", "label": "成本类型", "width": 12},
    {"key": "amount", "label": "金额", "width": 14},
    {"key": "period", "label": "归期", "width": 10},
    {"key": "sourceTypeText", "label": "来源", "width": 12},
    {"key": "sourceNo", "label": "来源单号", "width": 20},
    {"key": "note", "label": "说明", "width": 30},
    {"key": "createTime", "label": "创建时间", "width": 19},
]

COST_TYPE_CN = {
    "labor": "人工",
    "machine": "机时",
    "material": "材料",
    "outsourced": "外协",
    "other": "其他",
}
SOURCE_TYPE_CN = {
    "quote": "报价基线",
    "timesheet": "工时",
    "work_order": "工单",
    "outsourcing": "外协",
    "manual": "人工录入",
}


def _t(v) -> str:
    return v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else (v or "")


def _load_cost(db: Session, cid: int) -> ProjectCostLedger:
    row = db.get(ProjectCostLedger, cid)
    if not row or row.deleted:
        raise BizException(R.PROJECT_COST_NOT_FOUND)
    return row


def _load_project(db: Session, pid: int) -> Project:
    project = db.get(Project, pid)
    if not project or project.deleted:
        raise BizException(R.PROJECT_NOT_FOUND)
    return project


def _assert_manual(row: ProjectCostLedger) -> None:
    if row.source_type != MANUAL_SOURCE:
        raise BizException(
            R.PROJECT_COST_INVALID,
            f"该行来自「{SOURCE_TYPE_CN.get(row.source_type, row.source_type)}」，由归集链路写入，不允许人工修改或删除",
        )


def _cost_out(row: ProjectCostLedger) -> dict:
    return {
        "id": row.id,
        "projectId": row.project_id,
        "projectNo": row.project_no or "",
        "wbsCode": row.wbs_code or "",
        "costType": row.cost_type or "",
        "costTypeText": COST_TYPE_CN.get(row.cost_type, row.cost_type or ""),
        "amount": float(row.amount or 0),
        "period": row.period or "",
        "sourceType": row.source_type or "",
        "sourceTypeText": SOURCE_TYPE_CN.get(row.source_type, row.source_type or ""),
        "sourceNo": row.source_no or "",
        "note": row.note or "",
        "editable": row.source_type == MANUAL_SOURCE,
        "version": row.version,
        "createTime": _t(row.create_time),
        "updateTime": _t(row.update_time),
    }


@router.get("/costs")
def list_costs(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("project:cost:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(ProjectCostLedger),
        ProjectCostLedger,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["project_no", "wbs_code", "source_no", "note"],
        filter_cols={"project_id", "cost_type", "source_type", "period", "wbs_code"},
        range_cols={"create_time", "period"},
        sort_cols={"id", "amount", "period", "cost_type", "source_type", "create_time", "update_time"},
    )
    rows = list(db.scalars(stmt).all())
    return {"items": [_cost_out(r) for r in rows], "total": total, "page": page, "size": size}


@router.get("/costs/summary")
def cost_summary(
    projectId: int = Query(..., description="项目 id"),
    user: User = Depends(require_perm("project:cost:list")),
    db: Session = Depends(get_db),
):
    """项目成本汇总（按类型 / 按来源；`baseline` = 报价基线，`actual` = 其余来源）。"""
    project = _load_project(db, projectId)
    data = svc.cost_summary(db, project.id)
    data["projectId"] = project.id
    data["projectNo"] = project.project_no or ""
    return data


@router.get("/costs/{cid}")
def get_cost(
    cid: int,
    user: User = Depends(require_perm("project:cost:list")),
    db: Session = Depends(get_db),
):
    return _cost_out(_load_cost(db, cid))


@router.post("/costs", status_code=201)
def create_cost(
    body: S.CostIn,
    request: Request,
    current: User = Depends(require_perm("project:cost:create")),
    db: Session = Depends(get_db),
):
    """人工录入一条成本（`source_type` 固定 `manual`）。"""
    if body.cost_type not in svc.COST_TYPES:
        raise BizException(R.PROJECT_COST_INVALID, f"成本类型不合法：{body.cost_type}")
    project = _load_project(db, body.project_id)
    row = ProjectCostLedger(
        project_id=project.id,
        project_no=project.project_no or "",
        wbs_code=body.wbs_code,
        cost_type=body.cost_type,
        amount=body.amount,
        period=body.period,
        source_type=MANUAL_SOURCE,
        source_no=body.source_no,
        note=body.note,
        create_by=current.id,
    )
    db.add(row)
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_cost_create",
        biz_type="prj_cost_ledger", biz_id=row.id,
        detail={"projectNo": row.project_no, "costType": row.cost_type, "amount": float(row.amount or 0)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _cost_out(row)


@router.put("/costs/{cid}")
def update_cost(
    cid: int,
    body: S.CostIn,
    request: Request,
    current: User = Depends(require_perm("project:cost:edit")),
    db: Session = Depends(get_db),
):
    """改人工成本行（归集链路写入的行拒绝，99117）。"""
    row = _load_cost(db, cid)
    _assert_manual(row)
    if body.cost_type not in svc.COST_TYPES:
        raise BizException(R.PROJECT_COST_INVALID, f"成本类型不合法：{body.cost_type}")
    if body.version is not None and body.version != row.version:
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK)
    if body.project_id != row.project_id:
        project = _load_project(db, body.project_id)
        row.project_id = project.id
        row.project_no = project.project_no or ""
    row.wbs_code = body.wbs_code
    row.cost_type = body.cost_type
    row.amount = body.amount
    row.period = body.period
    row.source_no = body.source_no
    row.note = body.note
    row.update_by = current.id
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_cost_update",
        biz_type="prj_cost_ledger", biz_id=row.id,
        detail={"projectNo": row.project_no, "costType": row.cost_type, "amount": float(row.amount or 0)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _cost_out(row)


@router.post("/costs/{cid}/price")
def price_cost(
    cid: int,
    body: S.CostPriceIn,
    request: Request,
    current: User = Depends(require_perm("project:cost:edit")),
    db: Session = Depends(get_db),
):
    """工单成本行核价（FB202612160007）。

    工单完工自动生成的成本行金额恒 0（备注「待核价」），此前**没有任何人工修正入口**
    （PUT/DELETE 只放行 manual 行，99117）。这里开一条专用核价通道：
    - 仅 `source_type='work_order'` 行可核价；报价基线（quote）仍严禁改动（预算基线）；
    - 核价 = 覆盖金额（≥0），可选覆盖说明；审计记录 old → new；
    - 重复核价允许（纠错），以最后一次为准。
    """
    row = _load_cost(db, cid)
    if row.source_type != "work_order":
        raise BizException(
            R.PROJECT_COST_INVALID,
            f"仅工单来源的成本行可核价，该行来源为「{SOURCE_TYPE_CN.get(row.source_type, row.source_type)}」",
        )
    if body.version is not None and body.version != row.version:
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK)
    old_amount = float(row.amount or 0)
    row.amount = body.amount
    note = (body.note or "").strip()
    if note:
        row.note = note
    elif "待核价" in (row.note or ""):
        # 清掉「待核价」标记（全角/半角括号都可能出现），避免核价后说明仍写「待核价」
        row.note = row.note.replace("（金额待核价）", "").replace("(金额待核价)", "").strip()
    row.update_by = current.id
    row.update_time = datetime.now()
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_cost_price",
        biz_type="prj_cost_ledger", biz_id=row.id,
        detail={"projectNo": row.project_no, "sourceNo": row.source_no,
                "oldAmount": old_amount, "amount": float(row.amount)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _cost_out(row)


@router.delete("/costs/{cid}")
def delete_cost(
    cid: int,
    request: Request,
    current: User = Depends(require_perm("project:cost:delete")),
    db: Session = Depends(get_db),
):
    """删人工成本行（进回收站；归集链路写入的行拒绝，99117）。"""
    row = _load_cost(db, cid)
    _assert_manual(row)
    recycle.soft_delete(db, ProjectCostLedger, row, user=current, module="project", resource="ProjectCostLedger")
    audit(
        db, user_id=current.id, module="project", action="project_cost_delete",
        biz_type="prj_cost_ledger", biz_id=row.id,
        detail={"projectNo": row.project_no, "costType": row.cost_type},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": cid, "deleted": True}


@router.post("/costs/export")
def export_costs(
    request: Request,
    current: User = Depends(require_perm("project:cost:export")),
    db: Session = Depends(get_db),
):
    stmt, _ = apply_list_filters(
        select(ProjectCostLedger),
        ProjectCostLedger,
        request.query_params,
        db,
        SimpleNamespace(page=1, size=100_000),
        search_cols=["project_no", "wbs_code", "source_no", "note"],
        filter_cols={"project_id", "cost_type", "source_type", "period", "wbs_code"},
        range_cols={"create_time", "period"},
        sort_cols={"id", "amount", "period", "cost_type", "source_type", "create_time", "update_time"},
    )
    rows = list(db.scalars(stmt).all())
    payload = export_xlsx_styled([_cost_out(r) for r in rows], EXPORT_COLS, "project-costs")
    audit(
        db, user_id=current.id, module="project", action="project_cost_export",
        detail={"count": len(rows)}, trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{now_filename("project-costs", "xlsx")}"'},
    )
