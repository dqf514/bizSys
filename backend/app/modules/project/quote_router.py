"""项目报价 / 费率卡 / 工艺模板路由（模型中心 0.34.0，prefix `/project`）。

与 `project/router.py` **同前缀分文件**（沿用 asset 域三 router、crm 域 selfservice_router 的
既有惯例）：本文件只放模型中心新增的三类资源，项目与甘特仍在 `router.py`。

端点：

- 报价：`GET /project/quotes` · `GET /project/quotes/counts` · `GET /project/quotes/{qid}` ·
  `POST /project/quotes` · `PUT /project/quotes/{qid}` · `DELETE /project/quotes/{qid}` ·
  `POST /project/quotes/{qid}/submit`（提交审批，0.35.0 起由审批引擎驱动）·
  `POST /project/quotes/export` · `GET /project/quotes/{qid}/transitions` ·
  `POST /project/quotes/{qid}/transition`（统一状态机，请求体 = `modelcenter.schemas.TransitionIn`）
- 费率卡：`GET /project/rate-cards`（目录 ∪ 已配置）· `PUT /project/rate-cards`（批量 upsert）
- 工艺模板：`GET /project/templates` · `GET /project/templates/{code}`

**`/quotes/counts` 必须声明在 `/quotes/{qid}` 之前**（FastAPI 按声明顺序匹配）。
报价**不取单号**：单据标识就是「项目 + 版本号」，版本号唯一性由 service 校验（99107）。
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.common.transitions import apply_transition, flow_states, transitions_out
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_any_perm, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.approval import registry
from app.modules.auth.models import User
from app.modules.modelcenter.schemas import TransitionIn
from app.modules.modelcenter.status_canon import label_of
from app.modules.project import schemas as S
from app.modules.project import service as svc
from app.modules.project import work_catalog
from app.modules.project.flows import QUOTE_FLOW
from app.modules.project.models import ProcessTemplate, ProcessTemplateItem, Project, ProjectQuote
from app.services.excel import export_xlsx_styled, now_filename

router = APIRouter(prefix="/project", tags=["project"], route_class=EnvelopeRoute)

#: 流转端点的入口权限：任一边权限或 `project:quote:transition` 即可调用；
#: **具体那条边的权限仍由 `apply_transition` 单独校验**（入口宽、边严）。
QUOTE_TRANSITION_PERMS: tuple[str, ...] = tuple(
    sorted({e.perm for e in QUOTE_FLOW.edges if e.perm} | {"project:quote:transition"})
)
require_quote_transition = require_any_perm(*QUOTE_TRANSITION_PERMS)

EXPORT_COLS = [
    {"key": "projectNo", "label": "项目编号", "width": 18},
    {"key": "projectName", "label": "项目名称", "width": 30},
    {"key": "versionNo", "label": "版本号", "width": 10},
    {"key": "laborHours", "label": "手工工时", "width": 10},
    {"key": "cncHours", "label": "CNC 工时", "width": 10},
    {"key": "fixtureHours", "label": "改制工时", "width": 10},
    {"key": "partHours", "label": "样件工时", "width": 10},
    {"key": "rateLabor", "label": "人时费率", "width": 10},
    {"key": "rateCnc", "label": "机时费率", "width": 10},
    {"key": "materialCost", "label": "材料费", "width": 12},
    {"key": "outsourcedCost", "label": "外协费", "width": 12},
    {"key": "otherCost", "label": "其他费用", "width": 12},
    {"key": "totalAmount", "label": "合计", "width": 14},
    {"key": "statusText", "label": "状态", "width": 10},
    {"key": "createByName", "label": "编制人", "width": 12},
    {"key": "approvedByName", "label": "审批人", "width": 12},
    {"key": "createTime", "label": "创建时间", "width": 19},
]


def _t(v) -> str:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return v or ""


def _n(v) -> float:
    return float(v or 0)


def _load_quote(db: Session, qid: int) -> ProjectQuote:
    row = db.get(ProjectQuote, qid)
    if not row or row.deleted:
        raise BizException(R.PROJECT_QUOTE_NOT_FOUND)
    return row


def _load_project(db: Session, pid: int) -> Project:
    p = db.get(Project, pid)
    if not p or p.deleted:
        raise BizException(R.PROJECT_NOT_FOUND)
    return p


def _quote_out(q: ProjectQuote) -> dict:
    return {
        "id": q.id,
        "projectId": q.project_id,
        "projectNo": q.project_no,
        "projectName": q.project_name,
        "versionNo": q.version_no,
        "laborHours": _n(q.labor_hours),
        "cncHours": _n(q.cnc_hours),
        "fixtureHours": _n(q.fixture_hours),
        "partHours": _n(q.part_hours),
        "rateLabor": _n(q.rate_labor),
        "rateCnc": _n(q.rate_cnc),
        "materialCost": _n(q.material_cost),
        "outsourcedCost": _n(q.outsourced_cost),
        "otherCost": _n(q.other_cost),
        "totalAmount": _n(q.total_amount),
        "status": q.status,
        "statusText": label_of(QUOTE_FLOW.code, q.status),
        "note": q.note or "",
        "createBy": q.create_by,
        "createByName": q.create_by_name or "",
        "approvedBy": q.approved_by,
        "approvedByName": q.approved_by_name or "",
        "approvedAt": _t(q.approved_at),
        "rejectReason": q.reject_reason or "",
        "flowInstanceId": q.flow_instance_id,
        "version": q.version,
        "createTime": _t(q.create_time),
        "updateTime": _t(q.update_time),
    }


def _template_out(tpl: ProcessTemplate, with_items: bool = False) -> dict:
    data = {
        "id": tpl.id,
        "code": tpl.code,
        "name": tpl.name,
        "projectType": tpl.project_type,
        "itemCount": tpl.item_count,
        "fixedDays": tpl.fixed_days,
        "remark": tpl.remark or "",
        "status": tpl.status,
        "createTime": _t(tpl.create_time),
        "updateTime": _t(tpl.update_time),
    }
    if with_items:
        data["items"] = [
            {
                "id": it.id,
                "seq": it.seq,
                "code": it.code,
                "name": it.name,
                "days": it.days,
                "weight": _n(it.weight),
                "dependsOn": it.depends_on or "",
                "isCritical": bool(it.is_critical),
                "gate": bool(it.gate),
                "phase": it.phase,
                "taskType": getattr(it, "task_type", "") or "",
                "bizBlock": getattr(it, "biz_block", "") or "",
                "center": getattr(it, "center", "") or "",
                "autoDocs": [x for x in (it.auto_docs or "").split(",") if x],
                "workCatalog": work_catalog.parse_catalog(it.work_catalog, with_hours=True),
            }
            for it in tpl.items
            if not it.deleted
        ]
    return data


# ---------------- 项目报价 ----------------


@router.get("/quotes")
def list_quotes(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("project:quote:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(ProjectQuote),
        ProjectQuote,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["project_no", "project_name", "version_no", "create_by_name"],
        filter_cols={"status", "project_id"},
        range_cols={"create_time", "approved_at"},
        sort_cols={"id", "version_no", "total_amount", "status", "create_time", "update_time"},
    )
    rows = list(db.scalars(stmt).all())
    return {"items": [_quote_out(q) for q in rows], "total": total, "page": page, "size": size}


@router.get("/quotes/counts")
def quote_counts(
    user: User = Depends(require_perm("project:quote:list")),
    db: Session = Depends(get_db),
):
    """状态页签计数（`all` 永远在最左，其余按状态机顺序）。"""
    rows = db.execute(
        select(ProjectQuote.status, func.count()).where(ProjectQuote.deleted == 0).group_by(ProjectQuote.status)
    ).all()
    counts = {status: cnt for status, cnt in rows}
    out = {"all": sum(counts.values())}
    for state in flow_states(QUOTE_FLOW):
        out[state] = counts.get(state, 0)
    return out


@router.get("/quotes/{qid}")
def get_quote(
    qid: int,
    user: User = Depends(require_perm("project:quote:list")),
    db: Session = Depends(get_db),
):
    return _quote_out(_load_quote(db, qid))


@router.post("/quotes", status_code=201)
def create_quote(
    body: S.QuoteIn,
    request: Request,
    current: User = Depends(require_perm("project:quote:create")),
    db: Session = Depends(get_db),
):
    project = _load_project(db, body.project_id)
    version_no = svc.assert_quote_version(db, project.id, body.version_no)
    quote = ProjectQuote(
        project_id=project.id,
        project_no=project.project_no,
        project_name=project.name,
        version_no=version_no,
        labor_hours=body.labor_hours,
        cnc_hours=body.cnc_hours,
        fixture_hours=body.fixture_hours,
        part_hours=body.part_hours,
        rate_labor=body.rate_labor,
        rate_cnc=body.rate_cnc,
        material_cost=body.material_cost,
        outsourced_cost=body.outsourced_cost,
        other_cost=body.other_cost,
        note=body.note,
        status="draft",
        create_by=current.id,
        create_by_name=current.name or "",
    )
    quote.total_amount = svc.quote_total_of(quote)
    db.add(quote)
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_quote_create",
        biz_type="prj_quote", biz_id=quote.id,
        detail={"projectNo": project.project_no, "versionNo": version_no, "totalAmount": _n(quote.total_amount)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _quote_out(quote)


@router.put("/quotes/{qid}")
def update_quote(
    qid: int,
    body: S.QuoteIn,
    request: Request,
    current: User = Depends(require_perm("project:quote:edit")),
    db: Session = Depends(get_db),
):
    quote = _load_quote(db, qid)
    if quote.status not in svc.QUOTE_EDITABLE_STATUSES:
        raise BizException(R.PROJECT_QUOTE_INVALID_STATE, f"状态 {quote.status} 不允许修改报价内容")
    if body.version is not None and body.version != quote.version:
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK)
    project = _load_project(db, body.project_id)
    if project.id != quote.project_id:
        # 换项目等于换归属：项目编号/名称冗余要跟着走，版本号唯一性按新项目重算
        quote.project_id = project.id
        quote.project_no = project.project_no
        quote.project_name = project.name
    quote.version_no = svc.assert_quote_version(db, project.id, body.version_no, exclude_id=quote.id)
    quote.labor_hours = body.labor_hours
    quote.cnc_hours = body.cnc_hours
    quote.fixture_hours = body.fixture_hours
    quote.part_hours = body.part_hours
    quote.rate_labor = body.rate_labor
    quote.rate_cnc = body.rate_cnc
    quote.material_cost = body.material_cost
    quote.outsourced_cost = body.outsourced_cost
    quote.other_cost = body.other_cost
    quote.note = body.note
    quote.total_amount = svc.quote_total_of(quote)
    quote.update_by = current.id
    db.flush()
    audit(
        db, user_id=current.id, module="project", action="project_quote_update",
        biz_type="prj_quote", biz_id=quote.id,
        detail={"projectNo": quote.project_no, "versionNo": quote.version_no, "totalAmount": _n(quote.total_amount)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _quote_out(quote)


@router.delete("/quotes/{qid}")
def delete_quote(
    qid: int,
    request: Request,
    current: User = Depends(require_perm("project:quote:delete")),
    db: Session = Depends(get_db),
):
    quote = _load_quote(db, qid)
    if quote.status not in svc.QUOTE_DELETABLE_STATUSES:
        raise BizException(R.PROJECT_QUOTE_INVALID_STATE, f"状态 {quote.status} 不允许删除")
    recycle.soft_delete(db, ProjectQuote, quote, user=current, module="project", resource="ProjectQuote")
    audit(
        db, user_id=current.id, module="project", action="project_quote_delete",
        biz_type="prj_quote", biz_id=quote.id,
        detail={"projectNo": quote.project_no, "versionNo": quote.version_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": qid, "deleted": True}


@router.get("/quotes/{qid}/transitions")
def quote_transitions(
    qid: int,
    current: User = Depends(require_quote_transition),
    db: Session = Depends(get_db),
):
    """当前可走的边（前端 `TransitionBar.vue` 的数据源；只读、不写库、不发事件）。"""
    quote = _load_quote(db, qid)
    return {
        "id": quote.id,
        "status": quote.status,
        "statusText": label_of(QUOTE_FLOW.code, quote.status),
        "items": transitions_out(db, quote, current, QUOTE_FLOW),
    }


@router.post("/quotes/{qid}/transition")
def quote_transition(
    qid: int,
    body: TransitionIn,
    request: Request,
    current: User = Depends(require_quote_transition),
    db: Session = Depends(get_db),
):
    """执行一次状态流转（统一状态机；事务边界与审计在本 router）。"""
    quote = _load_quote(db, qid)
    edge = apply_transition(db, quote, body.action, current, body.values, flow=QUOTE_FLOW)
    svc.after_quote_transition(db, quote, edge, current)
    audit(
        db, user_id=current.id, module="project", action=f"project_quote_{edge.action}",
        biz_type="prj_quote", biz_id=quote.id,
        detail={
            "projectNo": quote.project_no,
            "versionNo": quote.version_no,
            "from": edge.src,
            "to": edge.dst,
        },
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _quote_out(quote)


@router.post("/quotes/{qid}/submit")
def submit_quote(
    qid: int,
    request: Request,
    current: User = Depends(require_perm("project:quote:submit")),
    db: Session = Depends(get_db),
):
    """提交报价审批（0.35.0：提交边交给审批引擎驱动，人工流转端点不再接受 `submit`）。

    报价**不允许人工直通**（`pass_through=False`）：未配置启用的流程定义时提交直接报错。
    SoD「编制人不得自批」不在这里判 —— 它在 `on_quote_approved` 钩子里（审批时判，违规回滚整笔审批）。
    """
    quote = _load_quote(db, qid)
    instance, _row = registry.submit_flow(
        db,
        "project_quote",
        quote.id,
        title=f"{quote.project_no} 报价 {quote.version_no}",
        initiator=current,
        variables={
            "project_no": quote.project_no,
            "version_no": quote.version_no,
            "total_amount": _n(quote.total_amount),
        },
        form_snapshot={
            "projectNo": quote.project_no,
            "projectName": quote.project_name,
            "versionNo": quote.version_no,
            "laborHours": _n(quote.labor_hours),
            "cncHours": _n(quote.cnc_hours),
            "rateLabor": _n(quote.rate_labor),
            "rateCnc": _n(quote.rate_cnc),
            "materialCost": _n(quote.material_cost),
            "outsourcedCost": _n(quote.outsourced_cost),
            "otherCost": _n(quote.other_cost),
            "totalAmount": _n(quote.total_amount),
            "createByName": quote.create_by_name or "",
        },
    )
    audit(
        db, user_id=current.id, module="project", action="project_quote_submit",
        biz_type="prj_quote", biz_id=quote.id,
        detail={
            "projectNo": quote.project_no,
            "versionNo": quote.version_no,
            "instanceId": instance.id if instance else 0,
        },
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _quote_out(quote)


@router.post("/quotes/export")
def export_quotes(
    request: Request,
    current: User = Depends(require_perm("project:quote:export")),
    db: Session = Depends(get_db),
):
    stmt, _ = apply_list_filters(
        select(ProjectQuote),
        ProjectQuote,
        request.query_params,
        db,
        SimpleNamespace(page=1, size=100_000),
        search_cols=["project_no", "project_name", "version_no", "create_by_name"],
        filter_cols={"status", "project_id"},
        range_cols={"create_time", "approved_at"},
        sort_cols={"id", "version_no", "total_amount", "status", "create_time", "update_time"},
    )
    rows = list(db.scalars(stmt).all())
    payload = export_xlsx_styled([_quote_out(q) for q in rows], EXPORT_COLS, "project-quotes")
    audit(
        db, user_id=current.id, module="project", action="project_quote_export",
        detail={"count": len(rows)}, trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{now_filename("project-quotes", "xlsx")}"'},
    )


# ---------------- 费率卡 ----------------


@router.get("/rate-cards")
def list_rate_cards(
    user: User = Depends(require_perm("project:rateCard:list")),
    db: Session = Depends(get_db),
):
    """费率卡目录 ∪ 已配置（目录由工艺模板工序派生，见 `project/work_catalog.py`）。"""
    items = work_catalog.rate_cards_out(db)
    return {"items": items, "total": len(items)}


@router.put("/rate-cards")
def save_rate_cards(
    body: S.RateCardSaveIn,
    request: Request,
    current: User = Depends(require_perm("project:rateCard:edit")),
    db: Session = Depends(get_db),
):
    """批量保存费率（按 `(category, name)` upsert；费率 0 ~ 100000，违规 99109）。"""
    result = work_catalog.save_rate_cards(db, [i.model_dump() for i in body.items])
    audit(
        db, user_id=current.id, module="project", action="project_rate_card_save",
        biz_type="prj_rate_card", detail=result, trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    items = work_catalog.rate_cards_out(db)
    return {"items": items, "total": len(items), **result}


# ---------------- 工艺模板 ----------------


@router.get("/templates")
def list_templates(
    user: User = Depends(require_perm("project:template:list")),
    db: Session = Depends(get_db),
):
    rows = list(
        db.scalars(
            select(ProcessTemplate)
            .where(ProcessTemplate.deleted == 0)
            .order_by(ProcessTemplate.code)
        ).all()
    )
    return {"items": [_template_out(t) for t in rows], "total": len(rows)}


@router.get("/templates/{code}")
def get_template(
    code: str,
    user: User = Depends(require_perm("project:template:list")),
    db: Session = Depends(get_db),
):
    tpl = db.scalar(select(ProcessTemplate).where(ProcessTemplate.code == code, ProcessTemplate.deleted == 0))
    if not tpl:
        raise BizException(R.PROJECT_TEMPLATE_NOT_FOUND)
    return _template_out(tpl, with_items=True)


_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _assert_code_unique(db: Session, code: str, exclude_id: int | None = None) -> None:
    if not _CODE_RE.match(code or ""):
        raise BizException(R.GENERIC_PARAM, "模板编码只能包含字母、数字、下划线或连字符（1-32 位）")
    stmt = select(ProcessTemplate.id).where(ProcessTemplate.code == code)
    if exclude_id is not None:
        stmt = stmt.where(ProcessTemplate.id != exclude_id)
    if db.scalar(stmt):
        raise BizException(R.GENERIC_PARAM, f"模板编码已存在：{code}")


def _apply_template_meta(tpl: ProcessTemplate, body: S.TemplateIn) -> None:
    if body.status not in ("enabled", "disabled"):
        raise BizException(R.GENERIC_PARAM, "模板状态只能是 enabled 或 disabled")
    tpl.code = body.code.strip()
    tpl.name = body.name.strip()
    tpl.project_type = body.project_type.strip()
    tpl.remark = body.remark or ""
    tpl.status = body.status
    tpl.fixed_days = body.fixed_days if body.fixed_days is not None else sum(i.days for i in body.items)
    tpl.item_count = len(body.items)


def _catalog_json(entries: list[S.TemplateCatalogEntryIn]) -> str:
    clean: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for e in entries:
        name = e.name.strip()
        cat = e.category.strip()
        if not name or cat not in work_catalog.CATEGORIES:
            raise BizException(R.GENERIC_PARAM, "工种/设备条目名称不能为空且类别只能是 person 或 equipment")
        key = (cat, name)
        if key in seen:
            continue
        seen.add(key)
        item: dict = {"name": name[:64], "category": cat}
        if e.hours is not None:
            item["hours"] = float(e.hours)
        clean.append(item)
    return json.dumps(clean, ensure_ascii=False)


def _fill_item_row(row: ProcessTemplateItem, item: S.TemplateItemIn, seq: int) -> None:
    row.seq = seq
    row.code = item.code.strip()[:32]
    row.name = item.name.strip()[:128]
    row.days = int(item.days or 0)
    row.weight = round(float(item.weight if item.weight is not None else 1), 2)
    row.depends_on = (item.depends_on or "").strip()[:255]
    row.is_critical = 1 if item.is_critical else 0
    row.gate = 1 if item.gate else 0
    row.phase = (item.phase or "").strip()[:32]
    row.task_type = (item.task_type or "").strip()[:32]
    row.biz_block = (item.biz_block or "").strip()[:32]
    row.center = (item.center or "").strip()[:32]
    row.auto_docs = ",".join(dict.fromkeys(x.strip() for x in item.auto_docs if x and x.strip()))[:255]
    row.work_catalog = _catalog_json(item.work_catalog)


def _sync_template_items(db: Session, tpl: ProcessTemplate, items: list[S.TemplateItemIn], user: User) -> None:
    existing_by_id = {it.id: it for it in tpl.items if not it.deleted}
    for idx, item in enumerate(items, start=1):
        row = existing_by_id.pop(item.id, None) if item.id else None
        if row is None:
            row = ProcessTemplateItem(template_id=tpl.id, create_by=user.id)
            db.add(row)
        _fill_item_row(row, item, idx)
    for leftover in existing_by_id.values():
        db.delete(leftover)
    db.flush()


@router.post("/templates", status_code=201)
def create_template(
    body: S.TemplateIn,
    request: Request,
    current: User = Depends(require_perm("project:template:create")),
    db: Session = Depends(get_db),
):
    code = body.code.strip()
    _assert_code_unique(db, code)
    body.code = code
    tpl = ProcessTemplate(code=code, name=body.name.strip(), create_by=current.id)
    _apply_template_meta(tpl, body)
    db.add(tpl)
    db.flush()
    _sync_template_items(db, tpl, body.items, current)
    audit(
        db, user_id=current.id, module="project", action="project_template_create",
        biz_type="prj_process_template", biz_id=tpl.id, detail={"code": tpl.code, "items": len(body.items)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    db.expire(tpl, ["items"])
    return _template_out(tpl, with_items=True)


@router.put("/templates/{code}")
def update_template(
    code: str,
    body: S.TemplateIn,
    request: Request,
    current: User = Depends(require_perm("project:template:edit")),
    db: Session = Depends(get_db),
):
    tpl = db.scalar(select(ProcessTemplate).where(ProcessTemplate.code == code, ProcessTemplate.deleted == 0))
    if not tpl:
        raise BizException(R.PROJECT_TEMPLATE_NOT_FOUND)
    new_code = body.code.strip()
    if new_code != tpl.code:
        _assert_code_unique(db, new_code, exclude_id=tpl.id)
    body.code = new_code
    old_code = tpl.code
    _apply_template_meta(tpl, body)
    tpl.update_by = current.id
    _sync_template_items(db, tpl, body.items, current)
    audit(
        db, user_id=current.id, module="project", action="project_template_update",
        biz_type="prj_process_template", biz_id=tpl.id,
        detail={"oldCode": old_code, "code": tpl.code, "items": len(body.items)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    db.expire(tpl, ["items"])
    return _template_out(tpl, with_items=True)


@router.post("/templates/{code}/copy", status_code=201)
def copy_template(
    code: str,
    body: S.TemplateCopyIn,
    request: Request,
    current: User = Depends(require_perm("project:template:create")),
    db: Session = Depends(get_db),
):
    src = db.scalar(select(ProcessTemplate).where(ProcessTemplate.code == code, ProcessTemplate.deleted == 0))
    if not src:
        raise BizException(R.PROJECT_TEMPLATE_NOT_FOUND)
    new_code = body.new_code.strip()
    _assert_code_unique(db, new_code)
    src_items = [it for it in src.items if not it.deleted]
    tpl = ProcessTemplate(
        code=new_code,
        name=(body.name.strip() or f"{src.name} 副本")[:64],
        project_type=src.project_type,
        item_count=len(src_items),
        fixed_days=src.fixed_days,
        remark=src.remark or "",
        status=src.status or "enabled",
        create_by=current.id,
    )
    db.add(tpl)
    db.flush()
    for idx, it in enumerate(src_items, start=1):
        row = ProcessTemplateItem(template_id=tpl.id, create_by=current.id)
        row.seq = idx
        row.code = it.code
        row.name = it.name
        row.days = it.days
        row.weight = it.weight
        row.depends_on = it.depends_on
        row.is_critical = it.is_critical
        row.gate = it.gate
        row.phase = it.phase
        row.task_type = it.task_type
        row.biz_block = it.biz_block
        row.center = it.center
        row.auto_docs = it.auto_docs
        row.work_catalog = it.work_catalog
        db.add(row)
    audit(
        db, user_id=current.id, module="project", action="project_template_copy",
        biz_type="prj_process_template", biz_id=tpl.id, detail={"fromCode": src.code, "code": new_code},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    db.expire(tpl, ["items"])
    return _template_out(tpl, with_items=True)


@router.delete("/templates/{code}")
def delete_template(
    code: str,
    request: Request,
    current: User = Depends(require_perm("project:template:delete")),
    db: Session = Depends(get_db),
):
    tpl = db.scalar(select(ProcessTemplate).where(ProcessTemplate.code == code, ProcessTemplate.deleted == 0))
    if not tpl:
        raise BizException(R.PROJECT_TEMPLATE_NOT_FOUND)
    item_ids = [it.id for it in tpl.items if not it.deleted]
    orig_code = tpl.code
    # code 列是单列物理唯一键：软删先改名让位（restore_fields 保证回收站恢复原名）
    tpl.code = f"#del{tpl.id}"
    db.flush()
    recycle.soft_delete(
        db,
        ProcessTemplate,
        tpl,
        user=current,
        title=orig_code,
        module="project",
        resource="ProcessTemplate",
        restore_fields={"code": orig_code},
        cascade=[(ProcessTemplateItem, item_ids)],
    )
    audit(
        db, user_id=current.id, module="project", action="project_template_delete",
        biz_type="prj_process_template", biz_id=tpl.id, detail={"code": orig_code},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"code": orig_code, "deleted": True}
