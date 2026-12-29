"""MES 执行域路由（模型中心 0.36.0）。

八类单据的九件套由 `modelcenter/ledger.py::register_routes` 装配；工程变更额外提供
`POST /mes/change-requests/{rid}/submit`（走 `registry.submit_flow`，**不允许人工直通**）。

变更单的提交 / 批准 / 驳回三条边是 **engine-bound**：人工流转端点一律 67007，
`GET …/transitions` 也不输出它们 —— 前端渲染的是独立的「提交审批」按钮。
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Request
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.approval import registry
from app.modules.auth.models import User
from app.modules.mes import outsourcing_ext as os_ext
from app.modules.mes import service as svc
from app.modules.mes.flows import (
    AM_JOB_FLOW,
    CHANGE_REQUEST_FLOW,
    CLAY_BATCH_FLOW,
    CLAY_MATERIAL_FLOW,
    COAT_JOB_FLOW,
    KITTING_FLOW,
    OUTSOURCING_FLOW,
    WORK_ORDER_FLOW,
)
from app.modules.mes.models import (
    AmJob,
    ChangeRequest,
    ClayBatch,
    ClayMaterial,
    CoatJob,
    Kitting,
    Outsourcing,
    WorkOrder,
)
from app.modules.modelcenter.ledger import Ledger, load, register_routes

router = APIRouter(prefix="/mes", tags=["MES 执行"], route_class=EnvelopeRoute)

#: 变更单绑定（`approval/registry.py::BINDINGS` 里的 `mc_change_request`）
CHANGE_REQUEST_BIZ_TYPE = "mc_change_request"

_CHANGE_LEDGER = Ledger(
    model=ChangeRequest,
    flow=CHANGE_REQUEST_FLOW,
    path="/change-requests",
    perm_prefix="mes:changeRequest",
    module="mes",
    audit_prefix="mes_change_request",
    not_found=R.MES_NOT_FOUND,
    invalid_state=R.MES_INVALID_STATE,
    out=svc.change_request_out,
    fields=svc.CHANGE_REQUEST_FIELDS,
    create=svc.create_change_request,
    update=svc.update_change_request,
    locked_states=("approving", "approved", "closed"),
    search_cols=("change_no", "project_no", "change_content", "fmea_ref"),
    filter_cols=frozenset({"project_no", "task_id", "change_source", "scope", "risk_level", "ctq_impact"}),
    range_cols=frozenset({"create_time"}),
    export_cols=(
        {"key": "changeNo", "label": "变更单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "changeSource", "label": "变更来源", "width": 12},
        {"key": "scope", "label": "变更范围", "width": 14},
        {"key": "riskLevel", "label": "风险等级", "width": 12},
        {"key": "ctqImpact", "label": "影响关键特性", "width": 14},
        {"key": "changeContent", "label": "变更内容", "width": 36},
        {"key": "fmeaRef", "label": "FMEA 引用", "width": 20},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="工程变更",
)


@router.post("/change-requests/{rid}/submit", name="mes_change_request_submit")
def submit_change_request(
    rid: int,
    request: Request,
    current: User = Depends(require_perm("mes:changeRequest:submit")),
    db: Session = Depends(get_db),
):
    """提交变更审批（**不允许人工直通**：未配置启用的流程定义直接报错）。

    批准后的副作用（置同项目在制工单的异常标记 + 通知）挂在 registry 的 `on_approved`
    钩子上 —— 不走 `DocumentStatusChanged`，因为 flow.code（`mes_change_request`）
    与 binding.biz_type（`mc_change_request`）不是同一个键。
    """
    row = load(db, _CHANGE_LEDGER, rid)
    instance, _row = registry.submit_flow(
        db,
        CHANGE_REQUEST_BIZ_TYPE,
        row.id,
        title=f"{row.change_no} 工程变更",
        initiator=current,
        variables={"project_no": row.project_no, "risk_level": row.risk_level, "scope": row.scope},
        form_snapshot={
            "changeNo": row.change_no,
            "projectNo": row.project_no,
            "changeSource": row.change_source,
            "scope": row.scope,
            "riskLevel": row.risk_level,
            "ctqImpact": row.ctq_impact,
            "changeContent": row.change_content,
        },
    )
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_change_request_submit",
        biz_type=CHANGE_REQUEST_FLOW.code,
        biz_id=row.id,
        detail={"changeNo": row.change_no, "instanceId": instance.id if instance else 0},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    data = svc.change_request_out(row)
    data["flowInstanceId"] = instance.id if instance else None
    return data


_CLAY_BATCH_LEDGER = Ledger(
    model=ClayBatch,
    flow=CLAY_BATCH_FLOW,
    path="/clay-batches",
    perm_prefix="mes:clayBatch",
    module="mes",
    audit_prefix="mes_clay_batch",
    not_found=R.MES_NOT_FOUND,
    invalid_state=R.MES_INVALID_STATE,
    out=svc.clay_batch_out,
    fields=svc.CLAY_BATCH_FIELDS,
    create=svc.create_clay_batch,
    update=svc.update_clay_batch,
    locked_states=("done", "frozen"),
    search_cols=("clay_batch_no", "project_no", "revision_snapshot"),
    filter_cols=frozenset({"project_no", "task_id", "core_material", "process_step", "capture_device"}),
    range_cols=frozenset({"create_time"}),
    export_cols=(
        {"key": "clayBatchNo", "label": "批次单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "coreMaterial", "label": "芯材", "width": 10},
        {"key": "processStep", "label": "工序", "width": 14},
        {"key": "laborHour", "label": "人工工时", "width": 12},
        {"key": "cncHour", "label": "CNC 工时", "width": 12},
        {"key": "recycleRate", "label": "回收率(%)", "width": 12},
        {"key": "captureDevice", "label": "取证设备", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="油泥批次",
)

_CLAY_MATERIAL_LEDGER = Ledger(
    model=ClayMaterial,
    flow=CLAY_MATERIAL_FLOW,
    path="/clay-materials",
    perm_prefix="mes:clayMaterial",
    module="mes",
    audit_prefix="mes_clay_material",
    not_found=R.MES_NOT_FOUND,
    invalid_state=R.MES_INVALID_STATE,
    out=svc.clay_material_out,
    fields=svc.CLAY_MATERIAL_FIELDS,
    create=svc.create_clay_material,
    update=svc.update_clay_material,
    locked_states=("disabled",),
    search_cols=("material_grade", "lot_no", "supplier"),
    filter_cols=frozenset({"supplier", "lot_no"}),
    range_cols=frozenset({"in_date", "create_time"}),
    export_cols=(
        {"key": "materialGrade", "label": "材料牌号", "width": 18},
        {"key": "lotNo", "label": "批号", "width": 16},
        {"key": "stockKg", "label": "库存(kg)", "width": 12},
        {"key": "recycleRate", "label": "回收率(%)", "width": 12},
        {"key": "supplier", "label": "供应商", "width": 16},
        {"key": "inDate", "label": "入库日期", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="油泥材料",
)

_WORK_ORDER_LEDGER = Ledger(
    model=WorkOrder,
    flow=WORK_ORDER_FLOW,
    path="/work-orders",
    perm_prefix="mes:workOrder",
    module="mes",
    audit_prefix="mes_work_order",
    not_found=R.MES_NOT_FOUND,
    invalid_state=R.MES_INVALID_STATE,
    out=svc.work_order_out,
    fields=svc.WORK_ORDER_FIELDS,
    create=svc.create_work_order,
    update=svc.update_work_order,
    guard_delete=svc.guard_work_order_delete,
    locked_states=("done", "frozen"),
    search_cols=("work_order_no", "project_no", "part_no", "operator_id", "machine_id", "program_no"),
    filter_cols=frozenset(
        {
            "project_no",
            "task_id",
            "part_no",
            "operator_id",
            "machine_id",
            "anomaly_flag",
            "first_piece_result",
            "nc_checksum",
        }
    ),
    range_cols=frozenset({"create_time"}),
    export_cols=(
        {"key": "workOrderNo", "label": "工单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "partNo", "label": "零件号", "width": 16},
        {"key": "revision", "label": "版本号", "width": 10},
        {"key": "processStepNo", "label": "工序号", "width": 10},
        {"key": "operatorId", "label": "操作工", "width": 14},
        {"key": "machineId", "label": "机台", "width": 14},
        {"key": "quantityGood", "label": "合格数", "width": 10},
        {"key": "quantityScrap", "label": "报废数", "width": 10},
        {"key": "firstPieceResult", "label": "首件判定", "width": 12},
        {"key": "anomalyFlag", "label": "异常", "width": 8},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="工单",
)

_AM_JOB_LEDGER = Ledger(
    model=AmJob,
    flow=AM_JOB_FLOW,
    path="/am-jobs",
    perm_prefix="mes:amJob",
    module="mes",
    audit_prefix="mes_am_job",
    not_found=R.MES_NOT_FOUND,
    invalid_state=R.MES_INVALID_STATE,
    out=svc.am_job_out,
    fields=svc.AM_JOB_FIELDS,
    create=svc.create_am_job,
    update=svc.update_am_job,
    locked_states=("done", "frozen"),
    search_cols=("am_job_no", "project_no", "slice_file_no", "material_grade", "asset_id"),
    filter_cols=frozenset({"project_no", "am_process_type", "am_result", "asset_id"}),
    range_cols=frozenset({"create_time"}),
    export_cols=(
        {"key": "amJobNo", "label": "任务单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "amProcessType", "label": "增材工艺", "width": 14},
        {"key": "sliceFileNo", "label": "切片文件号", "width": 18},
        {"key": "materialGrade", "label": "材料牌号", "width": 16},
        {"key": "amPostProcess", "label": "后处理", "width": 12},
        {"key": "amResult", "label": "打印结果", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="增材任务",
)

_COAT_JOB_LEDGER = Ledger(
    model=CoatJob,
    flow=COAT_JOB_FLOW,
    path="/coat-jobs",
    perm_prefix="mes:coatJob",
    module="mes",
    audit_prefix="mes_coat_job",
    not_found=R.MES_NOT_FOUND,
    invalid_state=R.MES_INVALID_STATE,
    out=svc.coat_job_out,
    fields=svc.COAT_JOB_FIELDS,
    create=svc.create_coat_job,
    update=svc.update_coat_job,
    locked_states=("done",),
    search_cols=("coat_job_no", "project_no", "paint_color_no", "bake_curve_id", "operator"),
    filter_cols=frozenset({"project_no", "spray_permit", "operator"}),
    range_cols=frozenset({"create_time"}),
    export_cols=(
        {"key": "coatJobNo", "label": "作业单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "paintColorNo", "label": "色号", "width": 14},
        {"key": "filmThickness", "label": "膜厚(μm)", "width": 12},
        {"key": "bakeCurveId", "label": "烘烤曲线", "width": 16},
        {"key": "sprayPermit", "label": "喷涂放行", "width": 12},
        {"key": "cureRelease", "label": "固化放行", "width": 16},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="涂装作业",
)

_KITTING_LEDGER = Ledger(
    model=Kitting,
    flow=KITTING_FLOW,
    path="/kittings",
    perm_prefix="mes:kitting",
    module="mes",
    audit_prefix="mes_kitting",
    not_found=R.MES_NOT_FOUND,
    invalid_state=R.MES_INVALID_STATE,
    out=svc.kitting_out,
    fields=svc.KITTING_FIELDS,
    create=svc.create_kitting,
    update=svc.update_kitting,
    search_cols=("kitting_no", "project_no", "plan_no", "checker", "shortage_list"),
    filter_cols=frozenset({"project_no", "plan_no", "checker"}),
    range_cols=frozenset({"check_date", "create_time"}),
    export_cols=(
        {"key": "kittingNo", "label": "齐套单号", "width": 18},
        {"key": "planNo", "label": "排程方案号", "width": 16},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "checker", "label": "检查人", "width": 14},
        {"key": "checkDate", "label": "检查日期", "width": 14},
        {"key": "shortageList", "label": "缺件清单", "width": 36},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="齐套检查",
)

_OUTSOURCING_LEDGER = Ledger(
    model=Outsourcing,
    flow=OUTSOURCING_FLOW,
    path="/outsourcings",
    perm_prefix="mes:outsourcing",
    module="mes",
    audit_prefix="mes_outsourcing",
    not_found=R.MES_NOT_FOUND,
    invalid_state=R.MES_INVALID_STATE,
    out=svc.outsourcing_out,
    fields=svc.OUTSOURCING_FIELDS,
    create=svc.create_outsourcing,
    update=svc.update_outsourcing,
    guard_delete=os_ext.guard_outsourcing_delete,
    enrich=os_ext.enrich_outsourcing,
    locked_states=("accepted",),
    search_cols=("order_no", "project_no", "supplier", "part_no", "content"),
    filter_cols=frozenset({"project_no", "supplier", "part_no", "iqc_result", "supplier_id", "project_id", "asset_id"}),
    range_cols=frozenset({"promised_date", "create_time"}),
    export_cols=(
        {"key": "orderNo", "label": "外协单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "supplier", "label": "供应商", "width": 16},
        {"key": "partNo", "label": "零件号", "width": 16},
        {"key": "qty", "label": "数量", "width": 10},
        {"key": "price", "label": "外协总金额(元)", "width": 16},
        {"key": "promisedDate", "label": "承诺交期", "width": 14},
        {"key": "iqcResult", "label": "来料检验", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="外协加工",
)


@router.post("/outsourcings/scan-overdue")
def scan_overdue_outsourcings(
    current: User = Depends(require_perm("mes:outsourcing:edit")),
    db: Session = Depends(get_db),
):
    """手动触发一次外协逾期扫描（与每日 08:00 自动扫描同一逻辑；B-16 不改项目计划）。"""
    res = os_ext.scan_overdue_outsourcing(db)
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_outsourcing_scan_overdue",
        biz_type="mes_outsourcing",
        detail=res,
    )
    db.commit()
    return res


# 声明顺序：提交端点在九件套之前（静态路径优先于 `/{rid}`）
register_routes(router, _CHANGE_LEDGER)
register_routes(router, _CLAY_BATCH_LEDGER)
register_routes(router, _CLAY_MATERIAL_LEDGER)
register_routes(router, _WORK_ORDER_LEDGER)
register_routes(router, _AM_JOB_LEDGER)
register_routes(router, _COAT_JOB_LEDGER)
register_routes(router, _KITTING_LEDGER)
register_routes(router, _OUTSOURCING_LEDGER)


# ---------------- 外协 11 节点与协同端点（0.106.0，复用既有 mes:outsourcing 权限码） ----------------


@router.post("/outsourcings/{rid}/nodes")
def add_outsourcing_custom_node(
    rid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("mes:outsourcing:edit")),
    db: Session = Depends(get_db),
):
    row = os_ext.get_outsourcing(db, rid)
    n = os_ext.add_custom_node(db, row, payload, current)
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_outsourcing_node_create",
        biz_type="mes_outsourcing",
        biz_id=row.id,
        detail={"orderNo": row.order_no, "nodeCode": n.node_code, "nodeName": n.node_name},
    )
    db.commit()
    return os_ext.node_out(n)


@router.get("/outsourcings/{rid}/nodes")
def list_outsourcing_nodes(
    rid: int,
    current: User = Depends(require_perm("mes:outsourcing:list")),
    db: Session = Depends(get_db),
):
    items = os_ext.list_nodes(db, rid)
    db.commit()
    return {"items": items, "standardCount": len(os_ext.STANDARD_NODES), "optionalNodes": os_ext.OPTIONAL_NODES}


@router.post("/outsourcings/{rid}/nodes/{node_code}/confirm")
def confirm_outsourcing_node(
    rid: int,
    node_code: str,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("mes:outsourcing:edit")),
    db: Session = Depends(get_db),
):
    row = os_ext.get_outsourcing(db, rid)
    n = os_ext.confirm_node(db, row, node_code, current, payload)
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_outsourcing_node_confirm",
        biz_type="mes_outsourcing",
        biz_id=row.id,
        detail={"orderNo": row.order_no, "nodeCode": node_code},
    )
    db.commit()
    return os_ext.node_out(n)


@router.post("/outsourcings/{rid}/nodes/{node_code}/progress")
def update_outsourcing_node_progress(
    rid: int,
    node_code: str,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("mes:outsourcing:edit")),
    db: Session = Depends(get_db),
):
    row = os_ext.get_outsourcing(db, rid)
    n = os_ext.update_node_progress(db, row, node_code, payload, current)
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_outsourcing_node_progress",
        biz_type="mes_outsourcing",
        biz_id=row.id,
        detail={"orderNo": row.order_no, "nodeCode": node_code, "note": n.external_report_note[:200]},
    )
    db.commit()
    return os_ext.node_out(n)


@router.post("/outsourcings/{rid}/nodes/{node_code}/skip")
def skip_outsourcing_node(
    rid: int,
    node_code: str,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("mes:outsourcing:edit")),
    db: Session = Depends(get_db),
):
    row = os_ext.get_outsourcing(db, rid)
    n = os_ext.skip_node(db, row, node_code, str(payload.get("reason") or ""), current)
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_outsourcing_node_skip",
        biz_type="mes_outsourcing",
        biz_id=row.id,
        detail={"orderNo": row.order_no, "nodeCode": node_code, "reason": n.remark[:200]},
    )
    db.commit()
    return os_ext.node_out(n)


@router.get("/outsourcings/{rid}/handovers")
def list_outsourcing_handovers(
    rid: int,
    current: User = Depends(require_perm("mes:outsourcing:list")),
    db: Session = Depends(get_db),
):
    items = os_ext.list_handovers(db, rid)
    db.commit()
    return {"items": items}


@router.post("/outsourcings/{rid}/handovers")
def add_outsourcing_handover(
    rid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("mes:outsourcing:edit")),
    db: Session = Depends(get_db),
):
    row = os_ext.get_outsourcing(db, rid)
    h = os_ext.add_handover(db, row, payload, current)
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_outsourcing_handover_create",
        biz_type="mes_outsourcing",
        biz_id=row.id,
        detail={"orderNo": row.order_no, "handoverNo": h.handover_no},
    )
    db.commit()
    return os_ext.handover_out(h)


@router.post("/outsourcings/{rid}/handovers/{hid}/confirm")
def confirm_outsourcing_handover(
    rid: int,
    hid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("mes:outsourcing:edit")),
    db: Session = Depends(get_db),
):
    row = os_ext.get_outsourcing(db, rid)
    h = os_ext.confirm_handover(db, hid, str(payload.get("part") or ""), current)
    if h.outsourcing_id != row.id:
        raise BizException(R.MES_NOT_FOUND, "交接单不属于该外协单")
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_outsourcing_handover_confirm",
        biz_type="mes_outsourcing",
        biz_id=row.id,
        detail={"handoverNo": h.handover_no, "part": payload.get("part"), "status": h.status},
    )
    db.commit()
    return os_ext.handover_out(h)


@router.post("/outsourcings/{rid}/handovers/{hid}/cancel")
def cancel_outsourcing_handover(
    rid: int,
    hid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("mes:outsourcing:edit")),
    db: Session = Depends(get_db),
):
    row = os_ext.get_outsourcing(db, rid)
    h = os_ext.cancel_handover(db, hid, current, str(payload.get("reason") or ""))
    if h.outsourcing_id != row.id:
        raise BizException(R.MES_NOT_FOUND, "交接单不属于该外协单")
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_outsourcing_handover_cancel",
        biz_type="mes_outsourcing",
        biz_id=row.id,
        detail={"handoverNo": h.handover_no},
    )
    db.commit()
    return os_ext.handover_out(h)


@router.post("/outsourcings/{rid}/purchase-drafts")
def create_outsourcing_purchase_drafts(
    rid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("mes:outsourcing:edit")),
    db: Session = Depends(get_db),
):
    """只生成采购申请/合同 **draft 草稿**并通知采购员（B-02：绝不自动提交或审批）。"""
    row = os_ext.get_outsourcing(db, rid)
    res = os_ext.create_purchase_drafts(db, row, current, with_contract=bool(payload.get("withContract")))
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_outsourcing_purchase_draft",
        biz_type="mes_outsourcing",
        biz_id=row.id,
        detail={"orderNo": row.order_no, "requestId": res["requestId"], "contractId": res["contractId"]},
    )
    db.commit()
    return res


@router.get("/outsourcings/{rid}/trace")
def get_outsourcing_trace(
    rid: int,
    current: User = Depends(require_perm("mes:outsourcing:list")),
    db: Session = Depends(get_db),
):
    row = os_ext.get_outsourcing(db, rid)
    data = os_ext.trace_out(db, row)
    db.commit()
    return data


@router.post("/outsourcings/{rid}/archive")
def archive_outsourcing_row(
    rid: int,
    payload: dict = Body(default_factory=dict),
    current: User = Depends(require_perm("mes:outsourcing:edit")),
    db: Session = Depends(get_db),
):
    row = os_ext.get_outsourcing(db, rid)
    os_ext.archive_outsourcing(db, row, current, str(payload.get("remark") or ""))
    audit(
        db,
        user_id=current.id,
        module="mes",
        action="mes_outsourcing_archive",
        biz_type="mes_outsourcing",
        biz_id=row.id,
        detail={
            "orderNo": row.order_no,
            "archivedAt": row.archived_at.strftime("%Y-%m-%d %H:%M:%S") if row.archived_at else "",
        },
        strict=True,
        reason=str(payload.get("remark") or "外协验收完成归档"),
    )
    db.commit()
    from app.modules.mes.service import outsourcing_out

    return outsourcing_out(row)
