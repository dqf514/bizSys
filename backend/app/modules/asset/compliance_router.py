"""资产合规（B3，0.47.0）—— asset 域第 8 个同前缀 router。

检测任务登记 / 报告登记（**设备不合规即拦截，但拦截尝试落库**）· 影响追溯 ·
证据包 · 安装验证 / 改装单（Ledger）。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PageParams, page_result
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.asset import compliance_service as svc
from app.modules.asset.compliance_flows import (
    INSTALL_RECORD_FLOW,
    MODIFICATION_ORDER_FLOW,
)
from app.modules.asset.compliance_models import (
    DetectionTask,
    ImpactTrace,
    ImpactTraceItem,
    InstallRecord,
    ModificationOrder,
)
from app.modules.auth.models import User
from app.modules.modelcenter.ledger import Ledger, register_routes

compliance_router = APIRouter(prefix="/asset", tags=["资产合规"], route_class=EnvelopeRoute)


def _load_detection(db: Session, tid: int) -> DetectionTask:
    row = db.get(DetectionTask, tid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "检测任务不存在")
    return row


def _load_impact(db: Session, iid: int) -> ImpactTrace:
    row = db.get(ImpactTrace, iid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "追溯单不存在")
    return row


# ---------------- 检测任务 ----------------


@compliance_router.get("/detection-tasks/counts")
def detection_counts(
    current: User = Depends(require_perm("asset:metrologyDetection:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(DetectionTask.status, func.count())
        .where(DetectionTask.deleted == 0)
        .group_by(DetectionTask.status)
    ).all()
    out = {"all": 0, "open": 0, "closed": 0, "blocked": 0}
    for status, count in rows:
        out[status or ""] = int(count or 0)
        out["all"] += int(count or 0)
    return out


@compliance_router.get("/detection-tasks")
def list_detection(
    request: Request,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("asset:metrologyDetection:list")),
    db: Session = Depends(get_db),
):
    params = PageParams(page=page, size=size)
    stmt, total = apply_list_filters(
        select(DetectionTask),
        DetectionTask,
        request.query_params,
        db,
        params,
        search_cols=["task_no", "resource_code", "resource_name", "project", "report_no"],
        filter_cols={"status", "resource_id"},
        range_cols={"started_at", "ended_at"},
        sort_cols={"task_no", "started_at", "status", "update_time", "id"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    return page_result([svc.detection_out(r) for r in rows], total, page, size)


@compliance_router.post("/detection-tasks", status_code=201)
def create_detection(
    body: dict[str, Any] = Body(default={}),
    current: User = Depends(require_perm("asset:metrologyDetection:create")),
    db: Session = Depends(get_db),
):
    try:
        row = svc.create_detection(db, body, current)
    except BizException as exc:
        if exc.code == R.DETECTION_TASK_BLOCKED:
            # 拦截尝试必须留痕：先提交 blocked 行，再把错误抛给前端
            db.commit()
        raise
    audit(db, user_id=current.id, module="asset", action="asset_detection_create", biz_id=row.id)
    db.commit()
    return svc.detection_out(row)


@compliance_router.get("/detection-tasks/{tid}")
def get_detection(
    tid: int,
    current: User = Depends(require_perm("asset:metrologyDetection:list")),
    db: Session = Depends(get_db),
):
    return svc.detection_out(_load_detection(db, tid))


@compliance_router.post("/detection-tasks/{tid}/report")
def register_report(
    tid: int,
    body: dict[str, Any] = Body(default={}),
    current: User = Depends(require_perm("asset:metrologyDetection:edit")),
    db: Session = Depends(get_db),
):
    row = _load_detection(db, tid)
    try:
        svc.register_report(db, row, str(body.get("reportNo") or body.get("report_no") or ""), current)
    except BizException as exc:
        if exc.code == R.DETECTION_TASK_BLOCKED:
            db.commit()
        raise
    audit(db, user_id=current.id, module="asset", action="asset_detection_report", biz_id=row.id)
    db.commit()
    return svc.detection_out(row)


@compliance_router.delete("/detection-tasks/{tid}")
def delete_detection(
    tid: int,
    current: User = Depends(require_perm("asset:metrologyDetection:delete")),
    db: Session = Depends(get_db),
):
    from app.common import recycle

    row = _load_detection(db, tid)
    svc.guard_detection_delete(db, row)
    recycle.soft_delete(db, DetectionTask, row, user=current, module="asset", resource="DetectionTask")
    audit(db, user_id=current.id, module="asset", action="asset_detection_delete", biz_id=tid)
    db.commit()
    return {"id": tid, "deleted": True}


@compliance_router.get("/usable-resources")
def usable_resources(
    project: str = Query("", max_length=200),
    current: User = Depends(require_perm("asset:metrologyDetection:list")),
    db: Session = Depends(get_db),
):
    return {"items": svc.usable_resources(db, project)}


# ---------------- 影响追溯 ----------------


@compliance_router.get("/impact-traces/counts")
def impact_counts(
    current: User = Depends(require_perm("asset:metrologyImpact:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(ImpactTrace.status, func.count())
        .where(ImpactTrace.deleted == 0)
        .group_by(ImpactTrace.status)
    ).all()
    out = {"all": 0, "open": 0, "closed": 0}
    for status, count in rows:
        out[status or ""] = int(count or 0)
        out["all"] += int(count or 0)
    return out


@compliance_router.get("/impact-traces")
def list_impact(
    request: Request,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("asset:metrologyImpact:list")),
    db: Session = Depends(get_db),
):
    params = PageParams(page=page, size=size)
    stmt, total = apply_list_filters(
        select(ImpactTrace),
        ImpactTrace,
        request.query_params,
        db,
        params,
        search_cols=["trace_no", "resource_code", "resource_name", "source_ref", "owner"],
        filter_cols={"status", "source_type", "conclusion"},
        range_cols={"window_from", "window_to"},
        sort_cols={"trace_no", "window_from", "status", "update_time", "id"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    return page_result([svc.impact_out(r) for r in rows], total, page, size)


@compliance_router.post("/impact-traces", status_code=201)
def create_impact(
    body: dict[str, Any] = Body(default={}),
    current: User = Depends(require_perm("asset:metrologyImpact:create")),
    db: Session = Depends(get_db),
):
    row = svc.create_impact(db, body, current)
    audit(db, user_id=current.id, module="asset", action="asset_impact_create", biz_id=row.id)
    db.commit()
    items = db.scalars(select(ImpactTraceItem).where(ImpactTraceItem.trace_id == row.id)).all()
    return svc.impact_out(row, list(items))


@compliance_router.get("/impact-traces/{iid}")
def get_impact(
    iid: int,
    current: User = Depends(require_perm("asset:metrologyImpact:list")),
    db: Session = Depends(get_db),
):
    row = _load_impact(db, iid)
    items = db.scalars(select(ImpactTraceItem).where(ImpactTraceItem.trace_id == row.id)).all()
    return svc.impact_out(row, list(items))


@compliance_router.post("/impact-traces/{iid}/close")
def close_impact(
    iid: int,
    body: dict[str, Any] = Body(default={}),
    current: User = Depends(require_perm("asset:metrologyImpact:edit")),
    db: Session = Depends(get_db),
):
    row = svc.close_impact(
        db,
        _load_impact(db, iid),
        conclusion=str(body.get("conclusion") or ""),
        affected_reports=str(body.get("affectedReports") or body.get("affected_reports") or ""),
        remark=str(body.get("remark") or ""),
        user=current,
    )
    audit(db, user_id=current.id, module="asset", action="asset_impact_close", biz_id=row.id)
    db.commit()
    items = db.scalars(select(ImpactTraceItem).where(ImpactTraceItem.trace_id == row.id)).all()
    return svc.impact_out(row, list(items))


@compliance_router.get("/evidence/{rid}")
def evidence_manifest(
    rid: int,
    current: User = Depends(require_perm("asset:metrologyDetection:list")),
    db: Session = Depends(get_db),
):
    return svc.evidence_manifest(db, rid)


# ---------------- Ledger：安装验证 / 改装单 ----------------

_INSTALL_LEDGER = Ledger(
    model=InstallRecord,
    flow=INSTALL_RECORD_FLOW,
    path="/install-records",
    perm_prefix="asset:metrologyLifecycle",
    module="asset",
    audit_prefix="asset_mt_install",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.install_out,
    fields=svc.INSTALL_FIELDS,
    create=svc.create_install,
    update=svc.update_install,
    search_cols=("install_no", "resource_code", "resource_name", "report_no"),
    filter_cols=frozenset({"stage", "conclusion"}),
    range_cols=frozenset({"plan_date", "execute_date"}),
    sort_cols=frozenset({"install_no", "plan_date", "status", "update_time", "id"}),
    export_cols=(
        {"key": "installNo", "label": "验证单号", "width": 18},
        {"key": "resourceCode", "label": "资源编码", "width": 20},
        {"key": "resourceName", "label": "资源名称", "width": 24},
        {"key": "stage", "label": "阶段", "width": 8},
        {"key": "planDate", "label": "计划日期", "width": 14},
        {"key": "executeDate", "label": "执行日期", "width": 14},
        {"key": "statusText", "label": "结论", "width": 10},
        {"key": "reportNo", "label": "验证报告号", "width": 20},
    ),
    export_name="安装验证",
)

_MODIFICATION_LEDGER = Ledger(
    model=ModificationOrder,
    flow=MODIFICATION_ORDER_FLOW,
    path="/modification-orders",
    perm_prefix="asset:metrologyLifecycle",
    module="asset",
    audit_prefix="asset_mt_mod",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.modification_out,
    fields=svc.MODIFICATION_FIELDS,
    create=svc.create_modification,
    update=svc.update_modification,
    locked_states=("done", "cancelled"),
    search_cols=("mod_no", "resource_code", "resource_name", "reason"),
    filter_cols=frozenset({"status"}),
    range_cols=frozenset({"plan_date", "complete_date"}),
    sort_cols=frozenset({"mod_no", "plan_date", "status", "update_time", "id"}),
    export_cols=(
        {"key": "modNo", "label": "改装单号", "width": 18},
        {"key": "resourceCode", "label": "资源编码", "width": 20},
        {"key": "resourceName", "label": "资源名称", "width": 24},
        {"key": "reason", "label": "改装原因", "width": 28},
        {"key": "planDate", "label": "计划日期", "width": 14},
        {"key": "completeDate", "label": "完成日期", "width": 14},
        {"key": "statusText", "label": "状态", "width": 10},
    ),
    export_name="改装单",
)

register_routes(compliance_router, _INSTALL_LEDGER)
register_routes(compliance_router, _MODIFICATION_LEDGER)
