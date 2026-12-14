"""资产计量与校准路由（B1a，0.45.0）—— asset 域第 6 个同前缀 router。

装配：

- **Ledger 九件套**（`modelcenter/ledger.py::register_routes`）：器具 / 计划 / 机构；
- **证书库定制端点**（版本提升、删除并提升上一版、附件、PDF OCR —— 不走 Ledger）；
- **自定义动作**：批量发起、年度生成、日历、指派、送检、完成、提醒、预警、豁免、自动停用。

**静态路径必须声明在 `/{rid}` 之前**（FastAPI 按声明顺序匹配）；`register_routes` 统一放在
文件末尾，避免 `calendar` / `options` / `versions` 被路径参数吃掉。
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PageParams, page_result
from app.common.transitions import apply_transition, transitions_out
from app.core import response as R
from app.core.config import settings
from app.core.db import get_db
from app.core.deps import require_any_perm, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.approval import registry as approval_registry
from app.modules.asset import metrology_service as svc
from app.modules.asset.metrology_flows import (
    CALIBRATION_PLAN_FLOW,
    CHECK_RECORD_FLOW,
    CHECK_TEMPLATE_FLOW,
    CRM_BATCH_FLOW,
    CRM_ISSUE_FLOW,
    METROLOGY_AGENCY_FLOW,
    METROLOGY_INSTRUMENT_FLOW,
    STRONG_STANDARD_FLOW,
    UNCERTAINTY_FLOW,
)
from app.modules.asset.metrology_models import (
    CalibrationCert,
    CalibrationPlan,
    CheckRecord,
    CheckTemplate,
    CrmBatch,
    CrmIssue,
    MetrologyAgency,
    MetrologyInstrument,
    StrongInspectStandard,
    TraceEdge,
    TraceNode,
    UncertaintyRecord,
)
from app.modules.asset.metrology_schemas import (
    AlertSendIn,
    CertIn,
    CertMetaIn,
    CheckCloseIn,
    CrmReviewIn,
    ExemptionIn,
    InstrumentInitiateIn,
    PlanAssignIn,
    PlanCompleteIn,
    PlanGenerateIn,
    PlanRemindIn,
    PlanSendIn,
    TraceEdgeIn,
    TraceNodeIn,
    UncertaintyIn,
)
from app.modules.auth.models import User
from app.modules.modelcenter.ledger import Ledger, register_routes
from app.modules.modelcenter.schemas import TransitionIn
from app.services.excel import export_xlsx_styled, now_filename

metrology_router = APIRouter(prefix="/asset", tags=["计量与校准"], route_class=EnvelopeRoute)


def _load_instrument(db: Session, iid: int) -> MetrologyInstrument:
    row = db.get(MetrologyInstrument, iid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "器具不存在")
    return row


def _load_plan(db: Session, pid: int) -> CalibrationPlan:
    row = db.get(CalibrationPlan, pid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "计划不存在")
    return row


def _load_cert(db: Session, cid: int) -> CalibrationCert:
    row = db.get(CalibrationCert, cid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "证书不存在")
    return row


# ---------------- 选项 / 汇总（静态路径先声明） ----------------


@metrology_router.get("/resources/options")
def resource_options(
    q: str = Query("", max_length=64),
    limit: int = Query(20, ge=1, le=50),
    current: User = Depends(require_perm("asset:metrologyInstrument:list")),
    db: Session = Depends(get_db),
):
    return svc.resource_options(db, q, limit)


@metrology_router.get("/metrology/instruments/options")
def instrument_options(
    q: str = Query("", max_length=64),
    limit: int = Query(20, ge=1, le=50),
    current: User = Depends(
        require_any_perm(
            "asset:metrologyInstrument:list",
            "asset:metrologyPlan:list",
            "asset:metrologyAlert:list",
            "asset:calibration:list",
        )
    ),
    db: Session = Depends(get_db),
):
    return svc.instrument_options(db, q, limit)


@metrology_router.get("/metrology/agencies/options")
def agency_options(
    q: str = Query("", max_length=64),
    limit: int = Query(20, ge=1, le=50),
    current: User = Depends(
        require_any_perm("asset:metrologyAgency:list", "asset:metrologyPlan:list", "asset:calibration:list")
    ),
    db: Session = Depends(get_db),
):
    return svc.agency_options(db, q, limit)


@metrology_router.get("/metrology/strong-standards/options")
def strong_standard_options(
    current: User = Depends(require_perm("asset:metrologyInstrument:list")),
    db: Session = Depends(get_db),
):
    return svc.strong_standard_options(db)


@metrology_router.get("/metrology/summary")
def summary(
    threshold: int = Query(30, ge=0, le=365),
    current: User = Depends(require_perm("asset:metrologyAlert:list")),
    db: Session = Depends(get_db),
):
    return svc.summary(db, threshold)


@metrology_router.get("/metrology/alerts")
def alerts(
    threshold: int = Query(30, ge=0, le=365),
    current: User = Depends(require_perm("asset:metrologyAlert:list")),
    db: Session = Depends(get_db),
):
    return {"items": svc.alerts(db, threshold)}


@metrology_router.post("/metrology/alerts/export")
def export_alerts(
    body: AlertSendIn,
    current: User = Depends(require_perm("asset:metrologyAlert:export")),
    db: Session = Depends(get_db),
):
    rows = svc.alerts(db, body.threshold)
    if body.ids:
        wanted = set(body.ids)
        rows = [r for r in rows if r["id"] in wanted]
    cols = [
        {"key": "instrumentNo", "label": "器具编号", "width": 20},
        {"key": "instrumentName", "label": "器具名称", "width": 24},
        {"key": "resourceCode", "label": "资源编码", "width": 22},
        {"key": "nextDate", "label": "下次到期", "width": 14},
        {"key": "days", "label": "剩余天数", "width": 12},
        {"key": "level", "label": "预警级别", "width": 12},
        {"key": "mandatory", "label": "强检", "width": 8},
        {"key": "deptName", "label": "使用部门", "width": 18},
        {"key": "custodianName", "label": "责任人", "width": 12},
        {"key": "agencyName", "label": "计量机构", "width": 20},
    ]
    blob = export_xlsx_styled(rows, cols, "计量预警")
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_alert_export",
        detail={"count": len(rows)},
    )
    db.commit()
    return Response(
        content=blob,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('metrology-alerts', 'xlsx')}"},
    )


@metrology_router.post("/metrology/alerts/send")
def send_alerts(
    body: AlertSendIn,
    current: User = Depends(require_perm("asset:metrologyAlert:send")),
    db: Session = Depends(get_db),
):
    result = svc.send_alerts(db, threshold=body.threshold, ids=body.ids, force=body.force, user=current)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_alert_send",
        detail=result,
    )
    db.commit()
    return result


@metrology_router.post("/metrology/enforce-stop")
def enforce_stop(
    current: User = Depends(require_perm("asset:metrologyInstrument:verify")),
    db: Session = Depends(get_db),
):
    result = svc.enforce_stop(db, operator_name=current.name or current.username)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_enforce_stop",
        detail={"stopped": result["stopped"], "exempted": result["exempted"]},
    )
    db.commit()
    return result


# ---------------- 豁免单 ----------------


@metrology_router.get("/metrology/exemptions")
def list_exemptions(
    active_only: bool = Query(True, alias="activeOnly"),
    current: User = Depends(require_perm("asset:metrologyAlert:list")),
    db: Session = Depends(get_db),
):
    return {"items": svc.list_exemptions(db, active_only=active_only)}


@metrology_router.post("/metrology/exemptions", status_code=201)
def create_exemption(
    body: ExemptionIn,
    current: User = Depends(require_perm("asset:metrologyAlert:edit")),
    db: Session = Depends(get_db),
):
    payload = body.model_dump()
    row = svc.create_exemption(db, payload, current)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_exemption_create",
        biz_type="metrology_exemption",
        biz_id=row.id,
        detail={"exemptionNo": row.exemption_no, "instrumentId": row.instrument_id},
    )
    db.commit()
    return svc.exemption_out(row)


@metrology_router.post("/metrology/exemptions/{eid}/cancel")
def cancel_exemption(
    eid: int,
    current: User = Depends(require_perm("asset:metrologyAlert:edit")),
    db: Session = Depends(get_db),
):
    from app.modules.asset.metrology_models import CalibrationExemption

    row = db.get(CalibrationExemption, eid)
    if row is None or row.deleted:
        raise BizException(R.METROLOGY_EXEMPTION_INVALID, "豁免单不存在")
    svc.cancel_exemption(db, row, current)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_exemption_cancel",
        biz_type="metrology_exemption",
        biz_id=row.id,
    )
    db.commit()
    return svc.exemption_out(row)


# ---------------- 计划自定义动作（静态路径先声明） ----------------


@metrology_router.get("/metrology/plans/calendar")
def plan_calendar(
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
    current: User = Depends(require_perm("asset:metrologyPlan:list")),
    db: Session = Depends(get_db),
):
    return svc.calendar(db, year, month)


@metrology_router.post("/metrology/plans/generate")
def generate_plans(
    body: PlanGenerateIn,
    current: User = Depends(require_perm("asset:metrologyPlan:generate")),
    db: Session = Depends(get_db),
):
    result = svc.generate_year(db, year=body.year, include_overdue=body.include_overdue, user=current)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_plan_generate",
        detail={"year": body.year, "created": result["created"], "skipped": result["skipped"]},
    )
    db.commit()
    return result


@metrology_router.post("/metrology/plans/remind")
def remind_plans(
    body: PlanRemindIn,
    current: User = Depends(require_perm("asset:metrologyPlan:remind")),
    db: Session = Depends(get_db),
):
    result = svc.remind_plans(db, ids=body.ids, user=current)
    audit(db, user_id=current.id, module="asset", action="asset_mt_plan_remind", detail=result)
    db.commit()
    return result


@metrology_router.post("/metrology/instruments/initiate")
def initiate_instruments(
    body: InstrumentInitiateIn,
    current: User = Depends(require_perm("asset:metrologyInstrument:initiate")),
    db: Session = Depends(get_db),
):
    result = svc.initiate(
        db,
        ids=body.ids,
        owner_id=body.owner_id,
        owner_name=body.owner_name,
        plan_date=body.plan_date,
        plan_type=body.plan_type,
        user=current,
    )
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_initiate",
        detail={"requested": result["requested"], "created": result["created"], "skipped": result["skipped"]},
    )
    db.commit()
    return result


@metrology_router.put("/metrology/plans/{pid}/assign")
def assign_plan(
    pid: int,
    body: PlanAssignIn,
    current: User = Depends(require_perm("asset:metrologyPlan:assign")),
    db: Session = Depends(get_db),
):
    row = svc.assign(db, _load_plan(db, pid), owner_id=body.owner_id, owner_name=body.owner_name)
    audit(db, user_id=current.id, module="asset", action="asset_mt_plan_assign", biz_id=row.id)
    db.commit()
    return svc.plan_out(row)


@metrology_router.put("/metrology/plans/{pid}/send")
def send_plan(
    pid: int,
    body: PlanSendIn,
    current: User = Depends(require_perm("asset:metrologyPlan:assign")),
    db: Session = Depends(get_db),
):
    row = svc.send_out(
        db,
        _load_plan(db, pid),
        agency_code=body.agency_code,
        sent_date=body.sent_date,
        expect_back_at=body.expect_back_at,
        user=current,
    )
    audit(db, user_id=current.id, module="asset", action="asset_mt_plan_send", biz_id=row.id)
    db.commit()
    return svc.plan_out(row)


@metrology_router.put("/metrology/plans/{pid}/complete")
def complete_plan(
    pid: int,
    body: PlanCompleteIn,
    current: User = Depends(require_perm("asset:metrologyPlan:complete")),
    db: Session = Depends(get_db),
):
    row = svc.complete_plan(
        db,
        _load_plan(db, pid),
        done_date=body.done_date,
        cert_no=body.cert_no,
        cert_data=body.cert_data,
        user=current,
    )
    audit(db, user_id=current.id, module="asset", action="asset_mt_plan_complete", biz_id=row.id)
    db.commit()
    return svc.plan_out(row)


# ---------------- 证书库（定制端点，静态路径在 `/{cid}` 之前） ----------------


@metrology_router.get("/metrology/certificates")
def cert_list(
    request: Request,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("asset:calibration:list")),
    db: Session = Depends(get_db),
):
    return svc.cert_list(db, request.query_params, PageParams(page=page, size=size))


@metrology_router.get("/metrology/certificates/versions")
def cert_versions(
    cert_no: str = Query(..., alias="certNo", min_length=1, max_length=64),
    current: User = Depends(require_perm("asset:calibration:list")),
    db: Session = Depends(get_db),
):
    return {"items": svc.cert_versions(db, cert_no)}


@metrology_router.post("/metrology/certificates/ocr")
def cert_ocr(
    file: UploadFile = File(...),
    current: User = Depends(require_perm("asset:calibration:ocr")),
):
    return svc.ocr_pdf(file)


@metrology_router.post("/metrology/certificates/import-legacy")
def import_legacy_cert_files(
    current: User = Depends(require_perm("asset:calibration:upload")),
    db: Session = Depends(get_db),
):
    """批量把旧证书文件登记成统一附件（B5，逐条 SAVEPOINT，单条失败不回滚整批）。"""
    result = svc.import_all_legacy_cert_files(db, current)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_cert_import_legacy",
        detail={k: v for k, v in result.items() if k != "failed"} | {"failed": len(result["failed"])},
    )
    db.commit()
    return result


CERT_REVIEW_BIZ_TYPE = "metrology_cert_review"


@metrology_router.post("/metrology/certificates/{cid}/submit")
def submit_cert_review(
    cid: int,
    current: User = Depends(require_perm("asset:calibration:submit")),
    db: Session = Depends(get_db),
):
    """提交证书复核（走审批引擎；流程定义随种子落库，`pass_through=False`）。

    通过 / 驳回的副作用在 `asset/metrology_flow_handlers.py`（挂在绑定的
    `on_approved` / `on_rejected` 上，不订阅 `DocumentStatusChanged` —— 绑定名与
    `flow.code` 不是同一个键）。
    """
    row = _load_cert(db, cid)
    _instance, row = approval_registry.submit_flow(
        db,
        CERT_REVIEW_BIZ_TYPE,
        cid,
        title=f"校准证书复核 {row.cert_no}（V{row.cert_version}）",
        initiator=current,
        variables={"certNo": row.cert_no, "instrumentNo": row.instrument_no or ""},
    )
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_cert_submit",
        biz_type="calibration_cert",
        biz_id=cid,
        detail={"certNo": row.cert_no, "version": row.cert_version, "status": row.status},
    )
    db.commit()
    return svc.cert_detail(db, row)


@metrology_router.post("/metrology/certificates/{cid}/import-legacy")
def import_legacy_cert_file(
    cid: int,
    current: User = Depends(require_perm("asset:calibration:upload")),
    db: Session = Depends(get_db),
):
    row = _load_cert(db, cid)
    result = svc.import_legacy_cert_file(db, row, current)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_cert_import_legacy",
        biz_id=cid,
        detail=result,
    )
    db.commit()
    return svc.cert_detail(db, row)


@metrology_router.post("/metrology/certificates", status_code=201)
def create_cert(
    body: CertIn,
    current: User = Depends(require_perm("asset:calibration:create")),
    db: Session = Depends(get_db),
):
    row = svc.create_cert(db, body.model_dump(), current)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_cert_create",
        biz_type="calibration_cert",
        biz_id=row.id,
        detail={"certNo": row.cert_no, "version": row.version, "conclusion": row.conclusion},
    )
    db.commit()
    return svc.cert_detail(db, row)


@metrology_router.get("/metrology/certificates/{cid}")
def cert_detail(
    cid: int,
    current: User = Depends(require_perm("asset:calibration:list")),
    db: Session = Depends(get_db),
):
    return svc.cert_detail(db, _load_cert(db, cid))


@metrology_router.put("/metrology/certificates/{cid}")
def update_cert(
    cid: int,
    body: CertMetaIn,
    current: User = Depends(require_perm("asset:calibration:edit")),
    db: Session = Depends(get_db),
):
    row = svc.update_cert_meta(db, _load_cert(db, cid), body.model_dump(exclude_unset=True), current)
    audit(db, user_id=current.id, module="asset", action="asset_mt_cert_update", biz_id=row.id)
    db.commit()
    return svc.cert_detail(db, row)


@metrology_router.delete("/metrology/certificates/{cid}")
def delete_cert(
    cid: int,
    current: User = Depends(require_perm("asset:calibration:delete")),
    db: Session = Depends(get_db),
):
    row = _load_cert(db, cid)
    svc.delete_cert(db, row, current)
    audit(db, user_id=current.id, module="asset", action="asset_mt_cert_delete", biz_id=cid)
    db.commit()
    return {"id": cid, "deleted": True}


@metrology_router.post("/metrology/certificates/{cid}/file")
def upload_cert_file(
    cid: int,
    file: UploadFile = File(...),
    current: User = Depends(require_perm("asset:calibration:upload")),
    db: Session = Depends(get_db),
):
    row = _load_cert(db, cid)
    att_row = svc.upload_cert_file(db, row, file, current)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_cert_upload",
        biz_id=cid,
        detail={"fileName": att_row.file_name, "size": att_row.size},
    )
    db.commit()
    return svc.cert_detail(db, row)


@metrology_router.get("/metrology/certificates/{cid}/file")
def download_cert_file(
    cid: int,
    inline: bool = Query(True),
    current: User = Depends(require_perm("asset:calibration:list")),
    db: Session = Depends(get_db),
):
    row = _load_cert(db, cid)
    attachment = svc.cert_file_attachment(db, row)
    if attachment is not None:
        return att.file_response(attachment, inline=inline)
    legacy = svc.legacy_cert_path_valid(row)
    if not legacy:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "证书没有附件")
    base = Path(settings.upload_dir).resolve()
    path = (base / legacy).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "旧版证书文件不存在")
    media = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    return FileResponse(
        path,
        media_type=media,
        filename=path.name,
        headers={"X-Content-Type-Options": "nosniff"},
    )


# ---------------- Ledger 九件套（必须最后装配） ----------------

_INSTRUMENT_LEDGER = Ledger(
    model=MetrologyInstrument,
    flow=METROLOGY_INSTRUMENT_FLOW,
    path="/metrology/instruments",
    perm_prefix="asset:metrologyInstrument",
    module="asset",
    audit_prefix="asset_mt_instrument",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.instrument_out,
    fields=svc.INSTRUMENT_FIELDS,
    create=svc.create_instrument,
    update=svc.update_instrument,
    guard_delete=svc.guard_instrument_delete,
    search_cols=("instrument_no", "instrument_name", "resource_code", "agency_name"),
    filter_cols=frozenset({"category", "mandatory", "trace_type"}),
    range_cols=frozenset({"next_date", "last_date"}),
    sort_cols=frozenset({"instrument_no", "instrument_name", "next_date", "last_date", "status", "update_time", "id"}),
    export_cols=(
        {"key": "instrumentNo", "label": "器具编号", "width": 20},
        {"key": "instrumentName", "label": "器具名称", "width": 24},
        {"key": "resourceCode", "label": "资源编码", "width": 22},
        {"key": "categoryText", "label": "类别", "width": 10},
        {"key": "measureRange", "label": "测量范围", "width": 18},
        {"key": "accuracy", "label": "准确度", "width": 12},
        {"key": "cycleMonths", "label": "周期(月)", "width": 10},
        {"key": "lastDate", "label": "上次检定", "width": 14},
        {"key": "nextDate", "label": "下次到期", "width": 14},
        {"key": "statusText", "label": "计量状态", "width": 12},
        {"key": "mandatory", "label": "强检", "width": 8},
        {"key": "agencyName", "label": "计量机构", "width": 20},
        {"key": "deptName", "label": "使用部门", "width": 18},
        {"key": "custodianName", "label": "责任人", "width": 12},
    ),
    export_name="计量器具",
)

_PLAN_LEDGER = Ledger(
    model=CalibrationPlan,
    flow=CALIBRATION_PLAN_FLOW,
    path="/metrology/plans",
    perm_prefix="asset:metrologyPlan",
    module="asset",
    audit_prefix="asset_mt_plan",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.plan_out,
    fields=svc.PLAN_FIELDS,
    create=svc.create_plan,
    update=svc.update_plan,
    locked_states=("done",),
    search_cols=("plan_no", "instrument_no", "instrument_name", "owner_name"),
    filter_cols=frozenset({"plan_type", "source"}),
    range_cols=frozenset({"plan_date", "done_date"}),
    sort_cols=frozenset({"plan_no", "plan_date", "done_date", "status", "update_time", "id"}),
    export_cols=(
        {"key": "planNo", "label": "计划号", "width": 18},
        {"key": "instrumentNo", "label": "器具编号", "width": 20},
        {"key": "instrumentName", "label": "器具名称", "width": 24},
        {"key": "planTypeText", "label": "类型", "width": 10},
        {"key": "planDate", "label": "计划日期", "width": 14},
        {"key": "ownerName", "label": "计量员", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
        {"key": "source", "label": "来源", "width": 10},
        {"key": "certNo", "label": "证书号", "width": 20},
        {"key": "agencyName", "label": "送检机构", "width": 20},
    ),
    export_name="检定校准计划",
)

_AGENCY_LEDGER = Ledger(
    model=MetrologyAgency,
    flow=METROLOGY_AGENCY_FLOW,
    path="/metrology/agencies",
    perm_prefix="asset:metrologyAgency",
    module="asset",
    audit_prefix="asset_mt_agency",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.agency_out,
    fields=svc.AGENCY_FIELDS,
    create=svc.create_agency,
    update=svc.update_agency,
    guard_delete=svc.guard_agency_delete,
    locked_states=("disabled",),
    search_cols=("code", "name", "qual_no", "contact"),
    filter_cols=frozenset({"type", "qual_type", "rating"}),
    range_cols=frozenset({"qual_valid_to"}),
    sort_cols=frozenset({"code", "name", "qual_valid_to", "status", "update_time", "id"}),
    export_cols=(
        {"key": "code", "label": "机构编码", "width": 16},
        {"key": "name", "label": "机构名称", "width": 26},
        {"key": "typeText", "label": "类型", "width": 12},
        {"key": "qualTypeText", "label": "资质", "width": 12},
        {"key": "qualNo", "label": "资质证书号", "width": 20},
        {"key": "qualValidTo", "label": "有效期至", "width": 14},
        {"key": "qualState", "label": "资质状态", "width": 12},
        {"key": "rating", "label": "评级", "width": 8},
        {"key": "status", "label": "状态", "width": 10},
        {"key": "contact", "label": "联系人", "width": 12},
        {"key": "phone", "label": "电话", "width": 16},
    ),
    export_name="计量机构名录",
)

register_routes(metrology_router, _INSTRUMENT_LEDGER)
register_routes(metrology_router, _PLAN_LEDGER)
register_routes(metrology_router, _AGENCY_LEDGER)


# ==================== B1b：期间核查 / 不确定度 / 标准物质 / 溯源链 ====================


def _load_check_record(db: Session, cid: int) -> CheckRecord:
    row = db.get(CheckRecord, cid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "核查记录不存在")
    return row


def _load_uncertainty(db: Session, uid: int) -> UncertaintyRecord:
    row = db.get(UncertaintyRecord, uid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "不确定度记录不存在")
    return row


def _load_crm_issue(db: Session, iid: int) -> CrmIssue:
    row = db.get(CrmIssue, iid)
    if row is None or row.deleted:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "领用单不存在")
    return row


@metrology_router.get("/metrology/check-templates/options")
def check_template_options(
    q: str = Query("", max_length=64),
    limit: int = Query(20, ge=1, le=50),
    current: User = Depends(require_perm("asset:metrologyCheck:list")),
    db: Session = Depends(get_db),
):
    stmt = select(CheckTemplate).where(CheckTemplate.deleted == 0, CheckTemplate.status == "enabled")
    kw = (q or "").strip()
    if kw:
        stmt = stmt.where(or_(CheckTemplate.template_no.like(f"%{kw}%"), CheckTemplate.name.like(f"%{kw}%")))
    rows = db.scalars(stmt.order_by(CheckTemplate.name.asc()).limit(limit)).all()
    return {
        "items": [
            {
                "code": r.template_no,
                "name": r.name,
                "instrumentType": r.instrument_type,
                "cycleMonths": int(r.cycle_months or 0),
                "sdr": float(r.sdr) if r.sdr is not None else None,
            }
            for r in rows
        ]
    }


@metrology_router.get("/metrology/crm-batches/options")
def crm_batch_options(
    q: str = Query("", max_length=64),
    limit: int = Query(20, ge=1, le=50),
    current: User = Depends(require_perm("asset:metrologyCrm:list")),
    db: Session = Depends(get_db),
):
    stmt = select(CrmBatch).where(CrmBatch.deleted == 0)
    kw = (q or "").strip()
    if kw:
        stmt = stmt.where(or_(CrmBatch.batch_no.like(f"%{kw}%"), CrmBatch.material_name.like(f"%{kw}%")))
    rows = db.scalars(stmt.order_by(CrmBatch.material_name.asc()).limit(limit)).all()
    return {
        "items": [
            {
                "code": r.batch_no,
                "name": r.material_name,
                "stockQty": float(r.stock_qty or 0),
                "unit": r.unit or "",
                "status": r.status,
                "expiryDate": r.expiry_date.isoformat() if r.expiry_date else "",
            }
            for r in rows
        ]
    }


@metrology_router.get("/metrology/trace-nodes/options")
def trace_node_options(
    q: str = Query("", max_length=64),
    limit: int = Query(50, ge=1, le=100),
    current: User = Depends(require_perm("asset:metrologyTrace:list")),
    db: Session = Depends(get_db),
):
    stmt = select(TraceNode).where(TraceNode.deleted == 0, TraceNode.enabled.is_(True))
    kw = (q or "").strip()
    if kw:
        stmt = stmt.where(or_(TraceNode.name.like(f"%{kw}%"), TraceNode.code.like(f"%{kw}%")))
    rows = db.scalars(stmt.order_by(TraceNode.node_type.asc(), TraceNode.name.asc()).limit(limit)).all()
    return {
        "items": [
            {
                "id": r.id,
                "name": r.name,
                "nodeType": r.node_type,
                "level": svc.TRACE_LEVEL.get(r.node_type, 0),
            }
            for r in rows
        ]
    }


@metrology_router.get("/metrology/crm/summary")
def crm_summary(
    current: User = Depends(require_perm("asset:metrologyCrm:list")),
    db: Session = Depends(get_db),
):
    return svc.crm_summary(db)


@metrology_router.get("/metrology/uncertainties/summary")
def uncertainty_summary(
    current: User = Depends(require_perm("asset:metrologyUncertainty:list")),
    db: Session = Depends(get_db),
):
    return svc.uncertainty_summary(db)


# ---------------- 期间核查：关闭 / 记录 ----------------


@metrology_router.put("/metrology/check-records/{cid}/close")
def close_check_record(
    cid: int,
    body: CheckCloseIn,
    current: User = Depends(require_perm("asset:metrologyCheck:close")),
    db: Session = Depends(get_db),
):
    row = svc.close_check_record(
        db,
        _load_check_record(db, cid),
        action=body.action,
        handler=body.handler,
        conclusion=body.conclusion,
        user=current,
    )
    audit(db, user_id=current.id, module="asset", action="asset_mt_check_close", biz_id=row.id)
    db.commit()
    return svc.check_record_out(row)


# ---------------- 标准物质：复核 ----------------


@metrology_router.post("/metrology/crm-issues/{iid}/review")
def review_crm_issue(
    iid: int,
    body: CrmReviewIn,
    current: User = Depends(require_perm("asset:metrologyCrm:edit")),
    db: Session = Depends(get_db),
):
    row = svc.review_crm_issue(
        db,
        _load_crm_issue(db, iid),
        approve=body.approve,
        remark=body.remark,
        reviewer=current.name or current.username,
    )
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_mt_crm_review",
        biz_id=row.id,
        detail={"approve": body.approve},
    )
    db.commit()
    return svc.crm_issue_out(row)


# ---------------- 测量不确定度（定制） ----------------


@metrology_router.get("/metrology/uncertainties")
def list_uncertainties(
    request: Request,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("asset:metrologyUncertainty:list")),
    db: Session = Depends(get_db),
):
    params = PageParams(page=page, size=size)
    stmt, total = apply_list_filters(
        select(UncertaintyRecord),
        UncertaintyRecord,
        request.query_params,
        db,
        params,
        search_cols=["record_no", "instrument_no", "instrument_name", "parameter"],
        filter_cols={"status", "instrument_no"},
        range_cols={"eval_date"},
        sort_cols={"eval_date", "record_no", "status", "id", "create_time", "update_time"},
        default_sort=("eval_date", "desc"),
    )
    rows = db.scalars(stmt).all()
    return page_result([svc.uncertainty_out(r) for r in rows], total, page, size)


@metrology_router.post("/metrology/uncertainties", status_code=201)
def create_uncertainty(
    body: UncertaintyIn,
    current: User = Depends(require_perm("asset:metrologyUncertainty:create")),
    db: Session = Depends(get_db),
):
    payload = body.model_dump()
    components = payload.pop("components", [])
    row = svc.create_uncertainty(db, payload, components, current)
    audit(db, user_id=current.id, module="asset", action="asset_mt_unc_create", biz_id=row.id)
    db.commit()
    return svc.uncertainty_out(row, components=svc._components_of(db, row.id))


@metrology_router.get("/metrology/uncertainties/{uid}")
def get_uncertainty(
    uid: int,
    current: User = Depends(require_perm("asset:metrologyUncertainty:list")),
    db: Session = Depends(get_db),
):
    row = _load_uncertainty(db, uid)
    return svc.uncertainty_out(row, components=svc._components_of(db, row.id))


@metrology_router.put("/metrology/uncertainties/{uid}")
def update_uncertainty(
    uid: int,
    body: UncertaintyIn,
    current: User = Depends(require_perm("asset:metrologyUncertainty:edit")),
    db: Session = Depends(get_db),
):
    payload = body.model_dump()
    components = payload.pop("components", None)
    row = _load_uncertainty(db, uid)
    svc.update_uncertainty(db, row, payload, components, current)
    audit(db, user_id=current.id, module="asset", action="asset_mt_unc_update", biz_id=row.id)
    db.commit()
    return svc.uncertainty_out(row, components=svc._components_of(db, row.id))


@metrology_router.delete("/metrology/uncertainties/{uid}")
def delete_uncertainty(
    uid: int,
    current: User = Depends(require_perm("asset:metrologyUncertainty:delete")),
    db: Session = Depends(get_db),
):
    row = _load_uncertainty(db, uid)
    svc.delete_uncertainty(db, row, current)
    audit(db, user_id=current.id, module="asset", action="asset_mt_unc_delete", biz_id=uid)
    db.commit()
    return {"id": uid, "deleted": True}


@metrology_router.get("/metrology/uncertainties/{uid}/transitions")
def uncertainty_transitions(
    uid: int,
    current: User = Depends(require_perm("asset:metrologyUncertainty:list")),
    db: Session = Depends(get_db),
):
    row = _load_uncertainty(db, uid)
    return {
        "id": row.id,
        "status": row.status,
        "statusText": svc.UNC_STATUS_CN.get(row.status or "", row.status or ""),
        "items": transitions_out(db, row, current, UNCERTAINTY_FLOW),
    }


@metrology_router.post("/metrology/uncertainties/{uid}/transition")
def uncertainty_transition(
    uid: int,
    body: TransitionIn,
    current: User = Depends(
        require_any_perm("asset:metrologyUncertainty:edit", "asset:metrologyUncertainty:transition")
    ),
    db: Session = Depends(get_db),
):
    row = _load_uncertainty(db, uid)
    apply_transition(db, row, body.action, current, body.values, flow=UNCERTAINTY_FLOW)
    audit(db, user_id=current.id, module="asset", action=f"asset_mt_unc_{body.action}", biz_id=row.id)
    db.commit()
    return svc.uncertainty_out(row, components=svc._components_of(db, row.id))


# ---------------- 量值溯源链 ----------------


@metrology_router.get("/metrology/trace/nodes")
def list_trace_nodes(
    q: str = Query("", max_length=64),
    node_type: str = Query("", alias="nodeType", max_length=16),
    current: User = Depends(require_perm("asset:metrologyTrace:list")),
    db: Session = Depends(get_db),
):
    stmt = select(TraceNode).where(TraceNode.deleted == 0)
    kw = (q or "").strip()
    if kw:
        stmt = stmt.where(or_(TraceNode.name.like(f"%{kw}%"), TraceNode.code.like(f"%{kw}%")))
    if node_type:
        stmt = stmt.where(TraceNode.node_type == node_type)
    rows = db.scalars(stmt.order_by(TraceNode.node_type.asc(), TraceNode.name.asc())).all()
    return {"items": [svc.trace_node_out(r) for r in rows]}


@metrology_router.post("/metrology/trace/nodes", status_code=201)
def create_trace_node(
    body: TraceNodeIn,
    current: User = Depends(require_perm("asset:metrologyTrace:create")),
    db: Session = Depends(get_db),
):
    row = svc.create_trace_node(db, body.model_dump(), current)
    audit(db, user_id=current.id, module="asset", action="asset_mt_trace_node_create", biz_id=row.id)
    db.commit()
    return svc.trace_node_out(row)


@metrology_router.put("/metrology/trace/nodes/{nid}")
def update_trace_node(
    nid: int,
    body: TraceNodeIn,
    current: User = Depends(require_perm("asset:metrologyTrace:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(TraceNode, nid)
    if row is None or row.deleted:
        raise BizException(R.METROLOGY_TRACE_INVALID, "节点不存在")
    svc.update_trace_node(db, row, body.model_dump(), current)
    audit(db, user_id=current.id, module="asset", action="asset_mt_trace_node_update", biz_id=row.id)
    db.commit()
    return svc.trace_node_out(row)


@metrology_router.delete("/metrology/trace/nodes/{nid}")
def delete_trace_node(
    nid: int,
    current: User = Depends(require_perm("asset:metrologyTrace:delete")),
    db: Session = Depends(get_db),
):
    row = db.get(TraceNode, nid)
    if row is None or row.deleted:
        raise BizException(R.METROLOGY_TRACE_INVALID, "节点不存在")
    svc.delete_trace_node(db, row)
    audit(db, user_id=current.id, module="asset", action="asset_mt_trace_node_delete", biz_id=nid)
    db.commit()
    return {"id": nid, "deleted": True}


@metrology_router.get("/metrology/trace/edges")
def list_trace_edges(
    current: User = Depends(require_perm("asset:metrologyTrace:list")),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(TraceEdge).where(TraceEdge.deleted == 0).order_by(TraceEdge.id.desc())).all()
    return {"items": [svc.trace_edge_out(r) for r in rows]}


@metrology_router.post("/metrology/trace/edges", status_code=201)
def create_trace_edge(
    body: TraceEdgeIn,
    current: User = Depends(require_perm("asset:metrologyTrace:create")),
    db: Session = Depends(get_db),
):
    row = svc.create_trace_edge(db, body.model_dump(), current)
    audit(db, user_id=current.id, module="asset", action="asset_mt_trace_edge_create", biz_id=row.id)
    db.commit()
    return svc.trace_edge_out(row)


@metrology_router.delete("/metrology/trace/edges/{eid}")
def delete_trace_edge(
    eid: int,
    current: User = Depends(require_perm("asset:metrologyTrace:delete")),
    db: Session = Depends(get_db),
):
    row = db.get(TraceEdge, eid)
    if row is None or row.deleted:
        raise BizException(R.METROLOGY_TRACE_INVALID, "边不存在")
    svc.delete_trace_edge(db, row)
    audit(db, user_id=current.id, module="asset", action="asset_mt_trace_edge_delete", biz_id=eid)
    db.commit()
    return {"id": eid, "deleted": True}


@metrology_router.get("/metrology/trace/chain/{nid}")
def trace_chain(
    nid: int,
    current: User = Depends(require_perm("asset:metrologyTrace:list")),
    db: Session = Depends(get_db),
):
    return svc.trace_chain(db, nid)


@metrology_router.get("/metrology/trace/graph")
def trace_graph(
    root_id: int | None = Query(None, alias="rootId"),
    current: User = Depends(require_perm("asset:metrologyTrace:list")),
    db: Session = Depends(get_db),
):
    return svc.trace_graph(db, root_id)


@metrology_router.get("/metrology/trace/integrity")
def trace_integrity(
    current: User = Depends(require_perm("asset:metrologyTrace:list")),
    db: Session = Depends(get_db),
):
    return svc.trace_integrity(db)


@metrology_router.post("/metrology/trace/import-certs")
def import_trace_certs(
    current: User = Depends(require_perm("asset:metrologyTrace:create")),
    db: Session = Depends(get_db),
):
    result = svc.import_trace_from_certificates(db, current)
    audit(db, user_id=current.id, module="asset", action="asset_mt_trace_import", detail=result)
    db.commit()
    return result


@metrology_router.get("/metrology/strong/ledger/counts")
def strong_counts(
    current: User = Depends(require_perm("asset:metrologyStrong:list")),
    db: Session = Depends(get_db),
):
    return svc.strong_counts(db)


@metrology_router.get("/metrology/strong/ledger")
def strong_ledger(
    request: Request,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("asset:metrologyStrong:list")),
    db: Session = Depends(get_db),
):
    return svc.strong_ledger(db, request.query_params, PageParams(page=page, size=size))


# ---------------- B1b Ledger 九件套 ----------------

_CHECK_TEMPLATE_LEDGER = Ledger(
    model=CheckTemplate,
    flow=CHECK_TEMPLATE_FLOW,
    path="/metrology/check-templates",
    perm_prefix="asset:metrologyCheck",
    module="asset",
    audit_prefix="asset_mt_check_tpl",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.check_template_out,
    fields=svc.CHECK_TEMPLATE_FIELDS,
    create=svc.create_check_template,
    update=svc.update_check_template,
    guard_delete=svc.guard_check_template_delete,
    locked_states=("disabled",),
    search_cols=("template_no", "name", "apply_scope"),
    filter_cols=frozenset({"instrument_type"}),
    sort_cols=frozenset({"template_no", "name", "status", "update_time", "id"}),
    export_cols=(
        {"key": "templateNo", "label": "模板编号", "width": 18},
        {"key": "name", "label": "模板名称", "width": 26},
        {"key": "instrumentType", "label": "器具类型", "width": 12},
        {"key": "cycleMonths", "label": "周期(月)", "width": 10},
        {"key": "sdr", "label": "SDR", "width": 12},
        {"key": "statusText", "label": "状态", "width": 10},
    ),
    export_name="期间核查模板",
)

_CHECK_RECORD_LEDGER = Ledger(
    model=CheckRecord,
    flow=CHECK_RECORD_FLOW,
    path="/metrology/check-records",
    perm_prefix="asset:metrologyCheck",
    module="asset",
    audit_prefix="asset_mt_check",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.check_record_out,
    fields=svc.CHECK_RECORD_FIELDS,
    create=svc.create_check_record,
    update=svc.update_check_record,
    guard_delete=svc.guard_check_record_delete,
    locked_states=("closed",),
    search_cols=("check_no", "instrument_no", "instrument_name", "param_name", "handler"),
    filter_cols=frozenset({"result", "deviation_status", "trigger_type"}),
    range_cols=frozenset({"check_date", "next_date"}),
    sort_cols=frozenset({"check_no", "check_date", "next_date", "status", "update_time", "id"}),
    export_cols=(
        {"key": "checkNo", "label": "核查单号", "width": 18},
        {"key": "instrumentNo", "label": "器具编号", "width": 18},
        {"key": "instrumentName", "label": "器具名称", "width": 24},
        {"key": "checkDate", "label": "核查日期", "width": 14},
        {"key": "nextDate", "label": "下次核查", "width": 14},
        {"key": "paramName", "label": "参数", "width": 14},
        {"key": "measuredValue", "label": "实测值", "width": 12},
        {"key": "referenceValue", "label": "参考值", "width": 12},
        {"key": "deviationRatio", "label": "偏差比", "width": 10},
        {"key": "resultText", "label": "结论", "width": 10},
        {"key": "deviationStatus", "label": "偏差状态", "width": 12},
        {"key": "statusText", "label": "状态", "width": 10},
    ),
    export_name="期间核查记录",
)

_CRM_BATCH_LEDGER = Ledger(
    model=CrmBatch,
    flow=CRM_BATCH_FLOW,
    path="/metrology/crm-batches",
    perm_prefix="asset:metrologyCrm",
    module="asset",
    audit_prefix="asset_mt_crm_batch",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.crm_batch_out,
    fields=svc.CRM_BATCH_FIELDS,
    create=svc.create_crm_batch,
    update=svc.update_crm_batch,
    guard_delete=svc.guard_crm_batch_delete,
    locked_states=("disabled",),
    search_cols=("batch_no", "material_name", "cert_no", "manufacturer"),
    filter_cols=frozenset({"status", "level"}),
    range_cols=frozenset({"expiry_date", "certified_date"}),
    sort_cols=frozenset({"batch_no", "material_name", "expiry_date", "status", "update_time", "id"}),
    export_cols=(
        {"key": "batchNo", "label": "批次号", "width": 18},
        {"key": "materialName", "label": "标准物质", "width": 26},
        {"key": "level", "label": "等级", "width": 10},
        {"key": "certifiedDate", "label": "定值日期", "width": 14},
        {"key": "expiryDate", "label": "有效期至", "width": 14},
        {"key": "stockQty", "label": "库存", "width": 10},
        {"key": "unit", "label": "单位", "width": 8},
        {"key": "expiryLevel", "label": "效期状态", "width": 12},
        {"key": "statusText", "label": "状态", "width": 10},
    ),
    export_name="标准物质批次",
)

_CRM_ISSUE_LEDGER = Ledger(
    model=CrmIssue,
    flow=CRM_ISSUE_FLOW,
    path="/metrology/crm-issues",
    perm_prefix="asset:metrologyCrm",
    module="asset",
    audit_prefix="asset_mt_crm_issue",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.crm_issue_out,
    fields=svc.CRM_ISSUE_FIELDS,
    create=svc.create_crm_issue,
    update=svc.update_crm_issue,
    guard_delete=svc.guard_crm_issue_delete,
    locked_states=("approved", "rejected"),
    search_cols=("issue_no", "batch_no", "material_name", "used_by"),
    filter_cols=frozenset({"status"}),
    range_cols=frozenset({"issue_date"}),
    sort_cols=frozenset({"issue_no", "issue_date", "status", "update_time", "id"}),
    export_cols=(
        {"key": "issueNo", "label": "领用单号", "width": 18},
        {"key": "batchNo", "label": "批次号", "width": 18},
        {"key": "materialName", "label": "标准物质", "width": 24},
        {"key": "qty", "label": "数量", "width": 10},
        {"key": "unit", "label": "单位", "width": 8},
        {"key": "usedBy", "label": "领用人", "width": 12},
        {"key": "issueDate", "label": "领用日期", "width": 14},
        {"key": "reviewStatusText", "label": "复核状态", "width": 12},
        {"key": "reviewer", "label": "复核人", "width": 12},
        {"key": "stockAfter", "label": "领用后库存", "width": 12},
    ),
    export_name="标准物质领用",
)

_STRONG_STANDARD_LEDGER = Ledger(
    model=StrongInspectStandard,
    flow=STRONG_STANDARD_FLOW,
    path="/metrology/strong-standards",
    perm_prefix="asset:metrologyStrong",
    module="asset",
    audit_prefix="asset_mt_strong",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.strong_standard_ledger_out,
    fields=svc.STRONG_STANDARD_FIELDS,
    create=svc.create_strong_standard,
    update=svc.update_strong_standard,
    guard_delete=svc.guard_strong_standard_delete,
    locked_states=("disabled",),
    search_cols=("category_code", "category_name", "legal_org"),
    filter_cols=frozenset({"status"}),
    sort_cols=frozenset({"category_code", "category_name", "status", "update_time", "id"}),
    export_cols=(
        {"key": "categoryCode", "label": "类别码", "width": 16},
        {"key": "categoryName", "label": "类别名称", "width": 20},
        {"key": "examples", "label": "典型器具", "width": 28},
        {"key": "cycleMonths", "label": "法定周期(月)", "width": 12},
        {"key": "legalOrg", "label": "法定机构", "width": 28},
        {"key": "basis", "label": "法规依据", "width": 30},
        {"key": "statusText", "label": "状态", "width": 10},
    ),
    export_name="强检类别标准",
)

register_routes(metrology_router, _CHECK_TEMPLATE_LEDGER)
register_routes(metrology_router, _CHECK_RECORD_LEDGER)
register_routes(metrology_router, _CRM_BATCH_LEDGER)
register_routes(metrology_router, _CRM_ISSUE_LEDGER)
register_routes(metrology_router, _STRONG_STANDARD_LEDGER)
