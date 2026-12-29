"""MES 执行域的业务规则（模型中心 0.36.0）。

**service 不 commit**（事务边界在 router）；首参是同步 `Session`。

八类单据的写入规则：

- **油泥批次**：`CB` 自动取号；`capture_device` 只接受受控设备（`personal` 服务端硬拒 ——
  规格里那个选项叫「私人设备（拦截）」，本仓不把「拦截」当枚举值落库，改为显式拒绝）。
- **油泥材料**：牌号手填必填 + 唯一；**不取号**（牌号是采购侧的物理标识）。
- **工单**：`WO` 自动取号；引用数模时校验 `(asset_id, asset_revision)` 组合。
- **工程变更**：`ECR` 自动取号；`flow_instance_id` / `reject_reason` **不在字段规格里**
  （由审批引擎写，堵住 PUT 伪造审批状态）。
- **增材 / 涂装 / 齐套 / 外协**：分别取 `AM` / `CJ` / `KT` / `OS` 号。

删除保护：工单被不合格品的返修工单号引用时禁删（`qms_nonconformity` 由 S4 落表，
表不存在时跳过 —— 与产能看板的降级同口径）。
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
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
from app.modules.modelcenter import refs
from app.modules.modelcenter.crud import apply_values, assert_unique, bump
from app.modules.modelcenter.fieldspec import Field, validate_fields
from app.modules.modelcenter.ledger import out_base
from app.modules.modelcenter.numbers import next_unique_no

YES_NO = {"yes": "是", "no": "否"}
CORE_MATERIALS = {"wood": "木质", "foam": "泡沫"}
PROCESS_STEPS = {
    "clay_apply": "敷油泥",
    "cnc_rough": "CNC 粗加工",
    "hand_scrape": "手工刮研",
    "film": "贴膜",
    "paint": "喷涂",
}
#: 过程取证设备：`personal` 在选项里（报错文案要说人话），但服务端硬拒
CAPTURE_DEVICES = {"controlled": "受控设备", "personal": "私人设备"}
CHANGE_SOURCES = {"internal": "内部", "customer": "客户", "supplier": "供应商"}
CHANGE_SCOPES = {"bom": "BOM", "process": "工艺", "fixture": "工装", "inspection_std": "检验标准"}
RISK_LEVELS = {"simple": "简单", "medium": "中等", "complex": "复杂"}
APPROVAL_PATHS = {"pm": "项目经理", "quality_tech": "质量技术", "ccb_customer": "CCB + 客户"}
AM_PROCESS_TYPES = {"sla": "SLA 光固化", "sls": "SLS 烧结", "fdm": "FDM 熔融"}
AM_POST_PROCESS = {
    "support_removal": "去支撑",
    "curing": "二次固化",
    "polishing": "打磨",
    "cleaning": "清洗",
    "pre_assembly": "预装配",
}
AM_RESULTS = {"pass": "合格", "out_of_tolerance": "超差", "print_failed": "打印失败"}
SPRAY_PERMITS = {"pass": "通过", "fail": "不通过"}
IQC_RESULTS = {"pass": "合格", "concession": "让步接收", "return": "退货", "pending": "待检"}
FIRST_PIECE_RESULTS = {"pending": "待判定", "pass": "合格", "fail": "不合格"}

_SHA_LEN = 64

# ---------------- 字段规格 ----------------

CLAY_BATCH_FIELDS = (
    Field("clay_batch_no", "批次单号", max_len=32),
    Field("project_no", "项目编号", required=True, ref="project", max_len=32),
    Field("task_id", "关联任务", kind="ref_select", ref="task_id"),
    Field("core_material", "芯材", kind="select", options=CORE_MATERIALS),
    Field("oven_temp_curve", "烘烤温度曲线", kind="textarea"),
    Field("recycle_rate", "回收率(%)", kind="number"),
    Field("process_step", "工序", kind="select", options=PROCESS_STEPS),
    Field("labor_hour", "人工工时", kind="number"),
    Field("cnc_hour", "CNC 工时", kind="number"),
    Field("revision_snapshot", "版本快照", max_len=64),
    Field("photo_evidence", "照片取证", max_len=500),
    Field("capture_device", "取证设备", kind="select", options=CAPTURE_DEVICES, blocked=("personal",)),
    Field("remark", "备注", max_len=500),
)

CLAY_MATERIAL_FIELDS = (
    Field("material_grade", "材料牌号", required=True, max_len=64),
    Field("lot_no", "批号", max_len=64),
    Field("stock_kg", "库存(kg)", kind="number"),
    Field("recycle_rate", "回收率(%)", kind="number"),
    Field("supplier", "供应商", ref="supplier", max_len=64),
    Field("in_date", "入库日期", kind="date"),
    Field("remark", "备注", max_len=500),
)

WORK_ORDER_FIELDS = (
    Field("work_order_no", "工单号", max_len=32),
    Field("project_no", "项目编号", required=True, ref="project", max_len=32),
    Field("task_id", "关联任务", kind="ref_select", ref="task_id"),
    Field("part_no", "零件号", ref="part", max_len=64),
    Field("revision", "版本号", max_len=32),
    Field("process_step_no", "工序号", max_len=32),
    Field("station_id", "工位", kind="soft_ref"),
    Field("operator_id", "操作工", ref="person", max_len=64),
    Field("machine_id", "机台", kind="soft_ref"),
    Field("program_no", "程序号", max_len=64),
    Field("nc_checksum", "NC 校验和", max_len=_SHA_LEN),
    Field("tool_no", "刀具", ref="tool", max_len=64),
    Field("asset_id", "数模资产码", ref="asset", max_len=64),
    Field("asset_revision", "数模版本号", max_len=32),
    Field("start_time", "开工时间", max_len=32),
    Field("end_time", "完工时间", max_len=32),
    Field("quantity_good", "合格数", kind="int"),
    Field("quantity_scrap", "报废数", kind="int"),
    Field("anomaly_flag", "异常标记", kind="select", options=YES_NO),
    Field("hold_reason", "暂停/冻结原因", max_len=500),
    Field("first_piece_result", "首件判定", kind="select", options=FIRST_PIECE_RESULTS),
    Field("remark", "备注", max_len=500),
)

#: `flow_instance_id` / `reject_reason` 刻意不在规格里 —— 由审批引擎写，PUT 改不了
CHANGE_REQUEST_FIELDS = (
    Field("change_no", "变更单号", max_len=32),
    Field("project_no", "项目编号", required=True, ref="project", max_len=32),
    Field("task_id", "关联任务", kind="ref_select", ref="task_id"),
    Field("change_source", "变更来源", kind="select", required=True, options=CHANGE_SOURCES),
    Field("change_content", "变更内容", kind="textarea", required=True),
    Field("scope", "变更范围", kind="select", required=True, options=CHANGE_SCOPES),
    Field("risk_level", "风险等级", kind="select", options=RISK_LEVELS),
    Field("ctq_impact", "影响关键特性", kind="select", options=YES_NO),
    Field("fmea_ref", "FMEA 引用", max_len=128),
    Field("approval_path", "审批路径（仅供参考）", kind="select", options=APPROVAL_PATHS),
    Field("affected_orders", "受影响工单（仅供参考）", kind="textarea"),
    Field("post_review_days", "批准后复核天数", kind="int"),
    Field("remark", "备注", max_len=500),
)

AM_JOB_FIELDS = (
    Field("am_job_no", "任务单号", max_len=32),
    Field("project_no", "项目编号", required=True, ref="project", max_len=32),
    Field("am_process_type", "增材工艺", kind="select", required=True, options=AM_PROCESS_TYPES),
    Field("slice_file_no", "切片文件号", max_len=64),
    Field("slice_ver", "切片版本", max_len=32),
    Field("asset_id", "数模资产码", ref="asset", max_len=64),
    Field("asset_revision", "数模版本号", max_len=32),
    Field("material_grade", "材料牌号", max_len=64),
    Field("material_lot", "材料批号", max_len=64),
    Field("shrink_comp", "收缩补偿", kind="number"),
    Field("build_orientation", "摆放方向", kind="textarea"),
    Field("am_post_process", "后处理", kind="select", options=AM_POST_PROCESS),
    Field("am_result", "打印结果", kind="select", options=AM_RESULTS),
    Field("remark", "备注", max_len=500),
)

COAT_JOB_FIELDS = (
    Field("coat_job_no", "作业单号", max_len=32),
    Field("project_no", "项目编号", required=True, ref="project", max_len=32),
    Field("paint_color_no", "色号", max_len=64),
    Field("film_thickness", "膜厚(μm)", kind="number"),
    Field("bake_curve_id", "烘烤曲线编号", max_len=64),
    Field("cure_release", "固化放行", max_len=64),
    Field("spray_permit", "喷涂放行", kind="select", options=SPRAY_PERMITS),
    Field("operator", "操作人", ref="person", max_len=64),
    Field("remark", "备注", max_len=500),
)

KITTING_FIELDS = (
    Field("kitting_no", "齐套单号", max_len=32),
    Field("plan_no", "排程方案号", ref="plan", max_len=32),
    Field("project_no", "项目编号", required=True, ref="project", max_len=32),
    Field("shortage_list", "缺件清单", kind="textarea"),
    Field("checker", "检查人", ref="person", max_len=64),
    Field("check_date", "检查日期", kind="date"),
    Field("remark", "备注", max_len=500),
)

OUTSOURCING_FIELDS = (
    Field("order_no", "外协单号", max_len=32),
    Field("project_no", "项目编号", required=True, ref="project", max_len=32),
    Field("supplier", "供应商", required=True, ref="supplier", max_len=64),
    Field("part_no", "零件号", ref="part", max_len=64),
    Field("revision", "版本号", max_len=32),
    Field("content", "外协内容", kind="textarea"),
    Field("qty", "数量", kind="number"),
    Field("price", "外协总金额(元，非单价)", kind="number"),
    Field("promised_date", "承诺交期", kind="date"),
    Field("iqc_result", "来料检验结论", kind="select", options=IQC_RESULTS),
    Field("asset_id", "数模资产码", max_len=64),
    Field("project_id", "项目ID", kind="int"),
    Field("supplier_id", "供应商单位ID", kind="int"),
    Field("item_id", "物料ID", kind="int"),
    Field("remark", "备注", max_len=500),
)


# ---------------- 出参 ----------------


def _f(value: Any) -> float | None:
    return float(value) if value is not None else None


def _dt_iso(value: Any) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if hasattr(value, "strftime") and value else ""


def _d(value: Any) -> str:
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else (value or "")


def clay_batch_out(row: ClayBatch) -> dict:
    return out_base(
        row,
        CLAY_BATCH_FLOW,
        {
            "clayBatchNo": row.clay_batch_no,
            "projectNo": row.project_no or "",
            "taskId": row.task_id,
            "coreMaterial": row.core_material or "",
            "ovenTempCurve": row.oven_temp_curve or "",
            "recycleRate": _f(row.recycle_rate),
            "processStep": row.process_step or "",
            "laborHour": _f(row.labor_hour),
            "cncHour": _f(row.cnc_hour),
            "revisionSnapshot": row.revision_snapshot or "",
            "photoEvidence": row.photo_evidence or "",
            "captureDevice": row.capture_device or "",
            "remark": row.remark or "",
        },
    )


def clay_material_out(row: ClayMaterial) -> dict:
    return out_base(
        row,
        CLAY_MATERIAL_FLOW,
        {
            "materialGrade": row.material_grade,
            "lotNo": row.lot_no or "",
            "stockKg": _f(row.stock_kg),
            "recycleRate": _f(row.recycle_rate),
            "supplier": row.supplier or "",
            "inDate": _d(row.in_date),
            "remark": row.remark or "",
        },
    )


def work_order_out(row: WorkOrder) -> dict:
    return out_base(
        row,
        WORK_ORDER_FLOW,
        {
            "workOrderNo": row.work_order_no,
            "projectNo": row.project_no or "",
            "taskId": row.task_id,
            "partNo": row.part_no or "",
            "revision": row.revision or "",
            "processStepNo": row.process_step_no or "",
            "stationId": row.station_id or "",
            "operatorId": row.operator_id or "",
            "machineId": row.machine_id or "",
            "programNo": row.program_no or "",
            "ncChecksum": row.nc_checksum or "",
            "toolNo": row.tool_no or "",
            "assetId": row.asset_id or "",
            "assetRevision": row.asset_revision or "",
            "startTime": row.start_time or "",
            "endTime": row.end_time or "",
            "quantityGood": row.quantity_good,
            "quantityScrap": row.quantity_scrap,
            "anomalyFlag": row.anomaly_flag or "",
            "holdReason": row.hold_reason or "",
            "firstPieceResult": row.first_piece_result or "",
            "remark": row.remark or "",
        },
    )


def change_request_out(row: ChangeRequest) -> dict:
    return out_base(
        row,
        CHANGE_REQUEST_FLOW,
        {
            "changeNo": row.change_no,
            "projectNo": row.project_no or "",
            "taskId": row.task_id,
            "changeSource": row.change_source or "",
            "changeContent": row.change_content or "",
            "scope": row.scope or "",
            "riskLevel": row.risk_level or "",
            "ctqImpact": row.ctq_impact or "",
            "fmeaRef": row.fmea_ref or "",
            "approvalPath": row.approval_path or "",
            "affectedOrders": row.affected_orders or "",
            "postReviewDays": row.post_review_days,
            "flowInstanceId": row.flow_instance_id,
            "rejectReason": row.reject_reason or "",
            "remark": row.remark or "",
        },
    )


def am_job_out(row: AmJob) -> dict:
    return out_base(
        row,
        AM_JOB_FLOW,
        {
            "amJobNo": row.am_job_no,
            "projectNo": row.project_no or "",
            "amProcessType": row.am_process_type or "",
            "sliceFileNo": row.slice_file_no or "",
            "sliceVer": row.slice_ver or "",
            "assetId": row.asset_id or "",
            "assetRevision": row.asset_revision or "",
            "materialGrade": row.material_grade or "",
            "materialLot": row.material_lot or "",
            "shrinkComp": _f(row.shrink_comp),
            "buildOrientation": row.build_orientation or "",
            "amPostProcess": row.am_post_process or "",
            "amResult": row.am_result or "",
            "remark": row.remark or "",
        },
    )


def coat_job_out(row: CoatJob) -> dict:
    return out_base(
        row,
        COAT_JOB_FLOW,
        {
            "coatJobNo": row.coat_job_no,
            "projectNo": row.project_no or "",
            "paintColorNo": row.paint_color_no or "",
            "filmThickness": _f(row.film_thickness),
            "bakeCurveId": row.bake_curve_id or "",
            "cureRelease": row.cure_release or "",
            "sprayPermit": row.spray_permit or "",
            "operator": row.operator or "",
            "remark": row.remark or "",
        },
    )


def kitting_out(row: Kitting) -> dict:
    return out_base(
        row,
        KITTING_FLOW,
        {
            "kittingNo": row.kitting_no,
            "planNo": row.plan_no or "",
            "projectNo": row.project_no or "",
            "shortageList": row.shortage_list or "",
            "taskId": row.task_id,
            "manualNote": getattr(row, "manual_note", "") or "",
            "confirmNote": getattr(row, "confirm_note", "") or "",
            "lastRecalcAt": (
                row.last_recalc_at.strftime("%Y-%m-%d %H:%M:%S") if getattr(row, "last_recalc_at", None) else ""
            ),
            "checker": row.checker or "",
            "checkDate": _d(row.check_date),
            "remark": row.remark or "",
        },
    )


def outsourcing_out(row: Outsourcing) -> dict:
    return out_base(
        row,
        OUTSOURCING_FLOW,
        {
            "orderNo": row.order_no,
            "projectNo": row.project_no or "",
            "supplier": row.supplier or "",
            "partNo": row.part_no or "",
            "revision": row.revision or "",
            "content": row.content or "",
            "qty": _f(row.qty),
            "price": _f(row.price),
            "promisedDate": _d(row.promised_date),
            "iqcResult": row.iqc_result or "",
            "projectId": row.project_id,
            "supplierId": row.supplier_id,
            "itemId": row.item_id,
            "assetId": row.asset_id or "",
            "changeRequestId": row.change_request_id,
            "requestId": row.request_id,
            "requestNo": row.request_no or "",
            "contractId": row.contract_id,
            "contractNo": row.contract_no or "",
            "iqcInspectionId": row.iqc_inspection_id,
            "reviewPassed": row.review_passed or 0,
            "archivedAt": _dt_iso(row.archived_at),
            "remark": row.remark or "",
        },
    )


# ---------------- 内部工具 ----------------


def _validate(db: Session, fields: tuple[Field, ...], data: dict, *, partial: bool = False) -> dict:
    return validate_fields(
        db, fields, data, code=R.GENERIC_PARAM, ref_code=R.MES_REF_INVALID, partial=partial
    )


def _coerce_task_id(values: dict) -> None:
    """task_id 是 ref_select 产出的字符串 id —— INT 列写回前显式转换（同发运单
    project_id 口径）；partial 更新未提交该键则不动，提交空值 = 清除关联。"""
    if "task_id" not in values:
        return
    raw = values.get("task_id")
    if isinstance(raw, str):
        raw = raw.strip()
    values["task_id"] = int(raw) if raw else None


def _check_asset_revision(db: Session, asset_id: str, revision: str) -> None:
    """引用数模时「资产码 + 版本号」组合必须存在（资产码跨版本共用，光校验资产码不够）。"""
    if not (asset_id or "").strip() or not (revision or "").strip():
        return
    if not refs.asset_revision_exists(db, asset_id, revision):
        raise BizException(R.MES_REF_INVALID, f"数模 {asset_id} 的版本 {revision} 不存在")


def _doc_no(db: Session, values: dict, key: str, biz_type: str, model: Any, *, label: str) -> str:
    """取号：**一律按编号规则自动发放**（0.60.0 起忽略客户端传来的编号 —— 封死人工通道）。"""
    values.pop(key, None)
    no = next_unique_no(db, biz_type, model, key)
    assert_unique(db, model, key, no, code=R.MES_DUPLICATE, label=label)
    return no


# ---------------- 油泥批次 ----------------


def create_clay_batch(db: Session, data: dict, user: Any) -> ClayBatch:
    values = _validate(db, CLAY_BATCH_FIELDS, data)
    _coerce_task_id(values)
    no = _doc_no(db, values, "clay_batch_no", "clay_batch", ClayBatch, label="批次单号")
    row = ClayBatch(clay_batch_no=no, status="in_progress")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_clay_batch(db: Session, row: ClayBatch, data: dict, user: Any) -> None:
    values = _validate(db, CLAY_BATCH_FIELDS, data, partial=True)
    values.pop("clay_batch_no", None)  # 单号不允许改
    _coerce_task_id(values)
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 油泥材料 ----------------


def create_clay_material(db: Session, data: dict, user: Any) -> ClayMaterial:
    values = _validate(db, CLAY_MATERIAL_FIELDS, data)
    assert_unique(
        db, ClayMaterial, "material_grade", values["material_grade"], code=R.MES_DUPLICATE, label="材料牌号"
    )
    row = ClayMaterial(status="in_stock")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_clay_material(db: Session, row: ClayMaterial, data: dict, user: Any) -> None:
    values = _validate(db, CLAY_MATERIAL_FIELDS, data, partial=True)
    if "material_grade" in values:
        assert_unique(
            db,
            ClayMaterial,
            "material_grade",
            values["material_grade"],
            code=R.MES_DUPLICATE,
            label="材料牌号",
            exclude_id=row.id,
        )
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 工单 ----------------


def create_work_order(db: Session, data: dict, user: Any) -> WorkOrder:
    values = _validate(db, WORK_ORDER_FIELDS, data)
    _coerce_task_id(values)
    no = _doc_no(db, values, "work_order_no", "work_order", WorkOrder, label="工单号")
    _check_asset_revision(db, values.get("asset_id") or "", values.get("asset_revision") or "")
    row = WorkOrder(work_order_no=no, status="pending")
    apply_values(row, values, user, is_new=True)
    row.anomaly_flag = row.anomaly_flag or "no"
    db.add(row)
    db.flush()
    return row


def update_work_order(db: Session, row: WorkOrder, data: dict, user: Any) -> None:
    values = _validate(db, WORK_ORDER_FIELDS, data, partial=True)
    values.pop("work_order_no", None)  # 单号不允许改
    _coerce_task_id(values)
    _check_asset_revision(
        db,
        values.get("asset_id") or row.asset_id or "",
        values.get("asset_revision") or row.asset_revision or "",
    )
    apply_values(row, values, user)
    bump(db, row)


def guard_work_order_delete(db: Session, row: WorkOrder) -> None:
    """被不合格品返修工单引用的工单禁删（`qms_nonconformity` 由 S4 落表）。"""
    if not refs.table_exists(db, "qms_nonconformity"):
        return
    try:
        hit = db.execute(
            sa.text("SELECT 1 FROM qms_nonconformity WHERE repair_order_no = :n AND deleted = 0 LIMIT 1"),
            {"n": row.work_order_no},
        ).first()
    except Exception:  # noqa: BLE001 —— 列漂移时跳过，不因别的批次没上线而 500
        return
    if hit is not None:
        raise BizException(R.MES_INVALID_STATE, f"工单 {row.work_order_no} 已被不合格品返修引用，不能删除")


# ---------------- 工程变更 ----------------


def create_change_request(db: Session, data: dict, user: Any) -> ChangeRequest:
    values = _validate(db, CHANGE_REQUEST_FIELDS, data)
    _coerce_task_id(values)
    no = _doc_no(db, values, "change_no", "change_request", ChangeRequest, label="变更单号")
    row = ChangeRequest(change_no=no, status="draft")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_change_request(db: Session, row: ChangeRequest, data: dict, user: Any) -> None:
    values = _validate(db, CHANGE_REQUEST_FIELDS, data, partial=True)
    values.pop("change_no", None)  # 单号不允许改
    _coerce_task_id(values)
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 增材 ----------------


def create_am_job(db: Session, data: dict, user: Any) -> AmJob:
    values = _validate(db, AM_JOB_FIELDS, data)
    no = _doc_no(db, values, "am_job_no", "am_job", AmJob, label="任务单号")
    _check_asset_revision(db, values.get("asset_id") or "", values.get("asset_revision") or "")
    row = AmJob(am_job_no=no, status="queued")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_am_job(db: Session, row: AmJob, data: dict, user: Any) -> None:
    values = _validate(db, AM_JOB_FIELDS, data, partial=True)
    values.pop("am_job_no", None)
    _check_asset_revision(
        db,
        values.get("asset_id") or row.asset_id or "",
        values.get("asset_revision") or row.asset_revision or "",
    )
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 涂装 ----------------


def create_coat_job(db: Session, data: dict, user: Any) -> CoatJob:
    values = _validate(db, COAT_JOB_FIELDS, data)
    no = _doc_no(db, values, "coat_job_no", "coat_job", CoatJob, label="作业单号")
    row = CoatJob(coat_job_no=no, status="pending")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_coat_job(db: Session, row: CoatJob, data: dict, user: Any) -> None:
    values = _validate(db, COAT_JOB_FIELDS, data, partial=True)
    values.pop("coat_job_no", None)
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 齐套 ----------------


def create_kitting(db: Session, data: dict, user: Any) -> Kitting:
    values = _validate(db, KITTING_FIELDS, data)
    no = _doc_no(db, values, "kitting_no", "kitting", Kitting, label="齐套单号")
    row = Kitting(kitting_no=no, status="shortage")  # 新建即缺件，齐套要显式走流转
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_kitting(db: Session, row: Kitting, data: dict, user: Any) -> None:
    values = _validate(db, KITTING_FIELDS, data, partial=True)
    values.pop("kitting_no", None)
    # FB202612150013：齐套态不允许再写回非空缺件清单（状态与清单一致性由 confirm 边
    # 的 kitting_no_shortage 守卫与这里共同保证；要改清单先走「标记缺件」边回 shortage）
    if row.status == "ready" and str(values.get("shortage_list", "") or "").strip():
        raise BizException(
            R.MES_INVALID_STATE, "齐套状态下不能修改缺件清单；请先「标记缺件」回到缺件状态再处理"
        )
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 外协 ----------------


def _sync_outsourcing_master_refs(db: Session, values: dict) -> None:
    """按 ID 或编码从主数据互相同步派生（项目/供应商/零件名称编码由主数据权威派生）。"""
    from app.modules.asset.models import Item
    from app.modules.crm.models import Customer
    from app.modules.project.models import Project

    if values.get("project_id"):
        p = db.get(Project, int(values["project_id"]))
        if p is None or p.deleted:
            raise BizException(R.MES_REF_INVALID, "所选项目不存在或已删除")
        values["project_no"] = p.project_no
    elif values.get("project_no"):
        p = db.scalar(
            sa.select(Project).where(Project.project_no == values["project_no"], Project.deleted == 0).limit(1)
        )
        if p is not None:
            values["project_id"] = p.id

    if values.get("supplier_id"):
        c = db.get(Customer, int(values["supplier_id"]))
        if c is None or c.deleted or c.partner_type not in ("supplier", "both"):
            raise BizException(R.MES_REF_INVALID, "所选供应商必须是往来单位中启用/未删的「供应商」类型单位")
        values["supplier"] = c.customer_no
    elif values.get("supplier"):
        c = db.scalar(
            sa.select(Customer)
            .where(
                Customer.customer_no == values["supplier"],
                Customer.deleted == 0,
                Customer.partner_type.in_(("supplier", "both")),
            )
            .limit(1)
        )
        if c is not None:
            values["supplier_id"] = c.id

    if values.get("item_id"):
        it = db.get(Item, int(values["item_id"]))
        if it is None or it.deleted:
            raise BizException(R.MES_REF_INVALID, "所选存货物料不存在或已删除")
        values["part_no"] = it.code
    elif values.get("part_no"):
        it = db.scalar(sa.select(Item).where(Item.code == values["part_no"], Item.deleted == 0).limit(1))
        if it is not None:
            values["item_id"] = it.id


def create_outsourcing(db: Session, data: dict, user: Any) -> Outsourcing:
    values = _validate(db, OUTSOURCING_FIELDS, data)
    no = _doc_no(db, values, "order_no", "outsourcing", Outsourcing, label="外协单号")
    _sync_outsourcing_master_refs(db, values)
    row = Outsourcing(order_no=no, status="ordered")
    apply_values(row, values, user, is_new=True)
    if row.asset_id and row.revision:
        _check_asset_revision(db, row.asset_id, row.revision)
    db.add(row)
    db.flush()
    from app.modules.mes import outsourcing_ext

    outsourcing_ext.ensure_standard_nodes(db, row)
    db.flush()
    return row


def update_outsourcing(db: Session, row: Outsourcing, data: dict, user: Any) -> None:
    from app.modules.mes import outsourcing_ext

    outsourcing_ext.assert_not_archived(row)
    values = _validate(db, OUTSOURCING_FIELDS, data, partial=True)
    values.pop("order_no", None)
    _sync_outsourcing_master_refs(db, values)
    merged_asset = str(values.get("asset_id", row.asset_id or "") or "").strip()
    merged_rev = str(values.get("revision", row.revision or "") or "").strip()
    if merged_asset and merged_rev:
        _check_asset_revision(db, merged_asset, merged_rev)
    apply_values(row, values, user)
    bump(db, row)


__all__ = [
    "AM_JOB_FIELDS",
    "CHANGE_REQUEST_FIELDS",
    "CLAY_BATCH_FIELDS",
    "CLAY_MATERIAL_FIELDS",
    "COAT_JOB_FIELDS",
    "KITTING_FIELDS",
    "OUTSOURCING_FIELDS",
    "WORK_ORDER_FIELDS",
    "am_job_out",
    "change_request_out",
    "clay_batch_out",
    "clay_material_out",
    "coat_job_out",
    "create_am_job",
    "create_change_request",
    "create_clay_batch",
    "create_clay_material",
    "create_coat_job",
    "create_kitting",
    "create_outsourcing",
    "create_work_order",
    "guard_work_order_delete",
    "kitting_out",
    "outsourcing_out",
    "update_am_job",
    "update_change_request",
    "update_clay_batch",
    "update_clay_material",
    "update_coat_job",
    "update_kitting",
    "update_outsourcing",
    "update_work_order",
    "work_order_out",
]