"""资产合规（B3，0.47.0）：检测登记拦截 / 影响追溯 / 安装验证 / 改装单。

**检测登记是拦截点**：设备状态不可用、计量停用/超期、限用量程越界时拒绝登记，
但**拦截尝试仍落库**（status=blocked + block_reason），由 router 在 97025 时提交事务。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.asset.compliance_flows import (
    DETECTION_TASK_FLOW,
    IMPACT_TRACE_FLOW,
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
from app.modules.asset.metrology_models import (
    CalibrationCert,
    CheckRecord,
    MetrologyInstrument,
    Resource,
)
from app.modules.modelcenter.crud import apply_values, bump
from app.modules.modelcenter.fieldspec import Field, validate_fields
from app.modules.modelcenter.ledger import out_base
from app.modules.modelcenter.numbers import next_unique_no

#: 不可用于检测的资源状态
BLOCKED_RESOURCE_STATUSES = {
    "sealed",
    "scrapped",
    "to_scrap",
    "repairing",
    "to_repair",
    "to_accept",
    "renovating",
}
IMPACT_CONCLUSIONS = {"no_impact", "remeasure", "partial"}

DETECTION_FIELDS = (
    Field("resource_code", "资源", kind="ref_select", ref="resource", required=True, max_len=64),
    Field("project", "项目/委托", max_len=200),
    Field("param_scope", "本次使用参数", max_len=200),
    Field("started_at", "开始日期", kind="date"),
    Field("ended_at", "结束日期", kind="date"),
    Field("remark", "备注", max_len=300),
)

IMPACT_FIELDS = (
    Field("resource_code", "资源", kind="ref_select", ref="resource", required=True, max_len=64),
    Field(
        "source_type",
        "来源类型",
        kind="select",
        options={"fault": "故障", "check": "核查", "nonconformity": "不合格", "other": "其他"},
    ),
    Field("source_ref", "来源单号", max_len=64),
    Field("window_from", "影响窗口起", kind="date"),
    Field("window_to", "影响窗口止", kind="date"),
    Field("owner", "负责人", max_len=64),
    Field("remark", "备注", max_len=300),
)

INSTALL_FIELDS = (
    Field("install_no", "验证单号", max_len=60),
    Field("resource_code", "资源", kind="ref_select", ref="resource", required=True, max_len=64),
    Field("stage", "验证阶段", kind="select", options={"IQ": "IQ", "OQ": "OQ", "PQ": "PQ"}),
    Field("plan_date", "计划日期", kind="date"),
    Field("execute_date", "执行日期", kind="date"),
    Field("conclusion", "结论", kind="select", options={"pending": "待验证", "pass": "通过", "fail": "不通过"}),
    Field("report_no", "验证报告号", max_len=120),
    Field("content", "验证内容", kind="textarea"),
    Field("executed_by", "执行人", max_len=64),
    Field("reviewed_by", "复核人", max_len=64),
    Field("reviewed_at", "复核日期", kind="date"),
    Field("remark", "备注", max_len=300),
)

MODIFICATION_FIELDS = (
    Field("mod_no", "改装单号", max_len=60),
    Field("resource_code", "资源", kind="ref_select", ref="resource", required=True, max_len=64),
    Field("reason", "改装原因", max_len=300),
    Field("content", "改装内容", kind="textarea"),
    Field("plan_date", "计划日期", kind="date"),
    Field("complete_date", "完成日期", kind="date"),
    Field("approver", "批准人", max_len=64),
    Field("remark", "备注", max_len=300),
)


def _d(value: Any) -> str:
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else (value or "")


def _n(value: Any) -> float | None:
    return float(value) if value is not None else None


def _validate(db: Session, fields: tuple[Field, ...], data: dict, *, partial: bool = False) -> dict:
    return validate_fields(
        db, data=data, fields=fields, code=R.GENERIC_PARAM, ref_code=R.ASSET_MAINT_REF_INVALID, partial=partial
    )


def _resolve_resource(db: Session, code: str) -> Resource:
    row = db.scalar(
        select(Resource).where(
            Resource.deleted == 0,
            or_(Resource.code == (code or "").strip(), Resource.legacy_code == (code or "").strip()),
        )
    )
    if row is None:
        raise BizException(R.METROLOGY_RESOURCE_NOT_FOUND, f"资源「{code}」不存在")
    return row


def _over_limit(limits: str, scope: str) -> list[str]:
    parsed: dict[str, tuple[float, float]] = {}
    for seg in (limits or "").replace("；", ";").split(";"):
        parts = seg.replace("：", ":").split(":")
        if len(parts) != 2:
            continue
        rng = parts[1].replace("~", "-").replace("至", "-").split("-")
        if len(rng) != 2:
            continue
        try:
            parsed[parts[0].strip()] = (float(rng[0]), float(rng[1]))
        except ValueError:
            continue
    if not parsed:
        return ["限用量程格式无法解析（应为 参数:下限-上限;…）"]
    if not (scope or "").strip():
        return ["未填写本次使用参数，无法核对限用量程"]
    over: list[str] = []
    for seg in scope.replace("；", ";").split(";"):
        parts = seg.replace("＝", "=").split("=")
        if len(parts) != 2:
            continue
        name = parts[0].strip()
        if name not in parsed:
            continue
        try:
            value = float(parts[1])
        except ValueError:
            continue
        low, high = parsed[name]
        if value < low or value > high:
            over.append(f"{name}={value}（允许 {low}~{high}）")
    return over


def evaluate_resource(db: Session, resource: Resource, param_scope: str = "") -> dict:
    reasons: list[str] = []
    if resource.status in BLOCKED_RESOURCE_STATUSES:
        reasons.append(f"资产状态为「{resource.status}」，不可用于检测任务")
    if resource.metrology_required:
        if resource.metrology_status == "stopped":
            reasons.append("计量状态为停用（可能是校准不合格或超期降级）")
        elif resource.metrology_status in ("", "pending"):
            reasons.append("尚无合格计量结论，未完成首次校准")
        if resource.next_calibration_date and resource.next_calibration_date < date.today():
            reasons.append(f"校准有效期已过（至 {resource.next_calibration_date}）")
        if resource.metrology_status == "limited":
            instruments = db.scalars(
                select(MetrologyInstrument).where(
                    MetrologyInstrument.resource_id == resource.id,
                    MetrologyInstrument.deleted == 0,
                )
            ).all()
            limits = next((i.limit_params for i in instruments if (i.limit_params or "").strip()), "")
            if not limits:
                reasons.append("设备为准用状态但未配置限用量程")
            else:
                reasons.extend(f"超出限用量程：{x}" for x in _over_limit(limits, param_scope))
    return {
        "resourceId": resource.id,
        "resourceCode": resource.code or resource.legacy_code or "",
        "resourceName": resource.name or "",
        "ok": not reasons,
        "reasons": reasons,
        "metrologyStatus": resource.metrology_status or "",
        "nextDate": _d(resource.next_calibration_date),
    }


def detection_out(row: DetectionTask) -> dict:
    return out_base(
        row,
        DETECTION_TASK_FLOW,
        {
            "taskNo": row.task_no,
            "resourceId": row.resource_id,
            "resourceCode": row.resource_code or "",
            "resourceName": row.resource_name or "",
            "project": row.project or "",
            "paramScope": row.param_scope or "",
            "startedAt": _d(row.started_at),
            "endedAt": _d(row.ended_at),
            "reportNo": row.report_no or "",
            "blockReason": row.block_reason or "",
            "createdByName": row.created_by_name or "",
            "remark": row.remark or "",
        },
    )


def create_detection(db: Session, data: dict, user: Any) -> DetectionTask:
    values = _validate(db, DETECTION_FIELDS, data)
    resource_code = (values.pop("resource_code") or "").strip()
    resource = _resolve_resource(db, resource_code)
    evaluation = evaluate_resource(db, resource, values.get("param_scope") or "")
    task_no = next_unique_no(db, "detection_task", DetectionTask, "task_no")
    row = DetectionTask(
        task_no=task_no,
        resource_id=resource.id,
        resource_code=resource.code or resource.legacy_code or "",
        resource_name=resource.name or "",
        status="open" if evaluation["ok"] else "blocked",
        block_reason="" if evaluation["ok"] else "；".join(evaluation["reasons"]),
        started_at=values.get("started_at") or date.today(),
        created_by_name=getattr(user, "name", "") or "",
        create_by=getattr(user, "id", None),
    )
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    if not evaluation["ok"]:
        raise BizException(R.DETECTION_TASK_BLOCKED, row.block_reason)
    return row


def register_report(db: Session, row: DetectionTask, report_no: str, user: Any) -> DetectionTask:
    resource = db.get(Resource, row.resource_id) if row.resource_id else None
    if resource is not None:
        evaluation = evaluate_resource(db, resource, row.param_scope or "")
        if not evaluation["ok"]:
            row.status = "blocked"
            row.block_reason = "；".join(evaluation["reasons"])
            db.flush()
            raise BizException(R.DETECTION_TASK_BLOCKED, row.block_reason)
    row.report_no = (report_no or "").strip()
    row.status = "closed"
    row.ended_at = row.ended_at or date.today()
    bump(db, row)
    return row


def guard_detection_delete(db: Session, row: DetectionTask) -> None:
    if row.report_no:
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "已登记报告的检测任务不能删除")


def usable_resources(db: Session, project: str = "") -> list[dict]:
    rows = db.scalars(
        select(Resource).where(Resource.deleted == 0, Resource.metrology_required.is_(True))
    ).all()
    out = []
    for res in rows:
        evaluation = evaluate_resource(db, res)
        if evaluation["ok"]:
            out.append(evaluation)
    return out


# ---------------- 影响追溯 ----------------


def impact_out(row: ImpactTrace, items: list[ImpactTraceItem] | None = None) -> dict:
    return out_base(
        row,
        IMPACT_TRACE_FLOW,
        {
            "traceNo": row.trace_no,
            "resourceId": row.resource_id,
            "resourceCode": row.resource_code or "",
            "resourceName": row.resource_name or "",
            "sourceType": row.source_type or "",
            "sourceRef": row.source_ref or "",
            "windowFrom": _d(row.window_from),
            "windowTo": _d(row.window_to),
            "owner": row.owner or "",
            "conclusion": row.conclusion or "",
            "affectedReports": row.affected_reports or "",
            "items": [
                {
                    "id": i.id,
                    "reportNo": i.report_no or "",
                    "taskNo": i.task_no or "",
                    "decision": i.decision or "",
                    "remark": i.remark or "",
                }
                for i in (items or [])
            ],
            "remark": row.remark or "",
        },
    )


def create_impact(db: Session, data: dict, user: Any) -> ImpactTrace:
    values = _validate(db, IMPACT_FIELDS, data)
    resource_code = (values.pop("resource_code") or "").strip()
    resource = _resolve_resource(db, resource_code)
    trace_no = next_unique_no(db, "impact_trace", ImpactTrace, "trace_no")
    row = ImpactTrace(
        trace_no=trace_no,
        resource_id=resource.id,
        resource_code=resource.code or resource.legacy_code or "",
        resource_name=resource.name or "",
        status="open",
        create_by=getattr(user, "id", None),
    )
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    window_from = values.get("window_from")
    window_to = values.get("window_to")
    stmt = select(DetectionTask).where(
        DetectionTask.deleted == 0,
        DetectionTask.resource_id == resource.id,
        DetectionTask.report_no != "",
    )
    if window_from:
        stmt = stmt.where(DetectionTask.started_at >= window_from)
    if window_to:
        stmt = stmt.where(DetectionTask.started_at <= window_to)
    for task in db.scalars(stmt).all():
        db.add(
            ImpactTraceItem(
                trace_id=row.id,
                report_no=task.report_no,
                task_no=task.task_no,
                decision="pending",
            )
        )
    db.flush()
    return row


def close_impact(
    db: Session,
    row: ImpactTrace,
    *,
    conclusion: str,
    affected_reports: str,
    remark: str,
    user: Any,
) -> ImpactTrace:
    if row.status == "closed":
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "追溯单已关闭")
    if conclusion not in IMPACT_CONCLUSIONS:
        raise BizException(R.METROLOGY_CHECK_INVALID, "结论只能是 no_impact/remeasure/partial")
    affected = {x.strip() for x in (affected_reports or "").replace("，", ",").split(",") if x.strip()}
    row.conclusion = conclusion
    row.affected_reports = ",".join(sorted(affected))
    row.status = "closed"
    row.remark = remark or row.remark
    for item in db.scalars(select(ImpactTraceItem).where(ImpactTraceItem.trace_id == row.id)).all():
        item.decision = "affected" if item.report_no in affected else "unaffected"
    bump(db, row)
    return row


# ---------------- 安装验证 / 改装 ----------------


def install_out(row: InstallRecord) -> dict:
    return out_base(
        row,
        INSTALL_RECORD_FLOW,
        {
            "installNo": row.install_no,
            "resourceId": row.resource_id,
            "resourceCode": row.resource_code or "",
            "resourceName": row.resource_name or "",
            "stage": row.stage or "",
            "planDate": _d(row.plan_date),
            "executeDate": _d(row.execute_date),
            "reportNo": row.report_no or "",
            "content": row.content or "",
            "executedBy": row.executed_by or "",
            "reviewedBy": row.reviewed_by or "",
            "reviewedAt": _d(row.reviewed_at),
            "remark": row.remark or "",
            "statusText": {"pending": "待验证", "pass": "通过", "fail": "不通过"}.get(row.status, row.status),
        },
    )


def modification_out(row: ModificationOrder) -> dict:
    return out_base(
        row,
        MODIFICATION_ORDER_FLOW,
        {
            "modNo": row.mod_no,
            "resourceId": row.resource_id,
            "resourceCode": row.resource_code or "",
            "resourceName": row.resource_name or "",
            "reason": row.reason or "",
            "content": row.content or "",
            "planDate": _d(row.plan_date),
            "completeDate": _d(row.complete_date),
            "approver": row.approver or "",
            "remark": row.remark or "",
        },
    )


def create_install(db: Session, data: dict, user: Any) -> InstallRecord:
    values = _validate(db, INSTALL_FIELDS, data)
    resource_code = (values.pop("resource_code") or "").strip()
    resource = _resolve_resource(db, resource_code)
    # 单号一律按编号规则自动发放（0.60.0：忽略客户端传来的编号）
    values.pop("install_no", None)
    no = next_unique_no(db, "install_record", InstallRecord, "install_no")
    row = InstallRecord(
        install_no=no,
        resource_id=resource.id,
        resource_code=resource.code or resource.legacy_code or "",
        resource_name=resource.name or "",
        status=values.get("conclusion") or "pending",
        create_by=getattr(user, "id", None),
    )
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_install(db: Session, row: InstallRecord, data: dict, user: Any) -> None:
    values = _validate(db, INSTALL_FIELDS, data, partial=True)
    values.pop("install_no", None)
    resource_code = (values.pop("resource_code", "") or "").strip()
    if resource_code:
        resource = _resolve_resource(db, resource_code)
        row.resource_id = resource.id
        row.resource_code = resource.code or resource.legacy_code or ""
        row.resource_name = resource.name or ""
    apply_values(row, values, user)
    if "conclusion" in values:
        row.status = values["conclusion"]
    bump(db, row)


def create_modification(db: Session, data: dict, user: Any) -> ModificationOrder:
    values = _validate(db, MODIFICATION_FIELDS, data)
    resource_code = (values.pop("resource_code") or "").strip()
    resource = _resolve_resource(db, resource_code)
    # 单号一律按编号规则自动发放（0.60.0：忽略客户端传来的编号）
    values.pop("mod_no", None)
    no = next_unique_no(db, "modification_order", ModificationOrder, "mod_no")
    row = ModificationOrder(
        mod_no=no,
        resource_id=resource.id,
        resource_code=resource.code or resource.legacy_code or "",
        resource_name=resource.name or "",
        status="draft",
        create_by=getattr(user, "id", None),
    )
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_modification(db: Session, row: ModificationOrder, data: dict, user: Any) -> None:
    values = _validate(db, MODIFICATION_FIELDS, data, partial=True)
    values.pop("mod_no", None)
    resource_code = (values.pop("resource_code", "") or "").strip()
    if resource_code:
        resource = _resolve_resource(db, resource_code)
        row.resource_id = resource.id
        row.resource_code = resource.code or resource.legacy_code or ""
        row.resource_name = resource.name or ""
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 证据包 ----------------


def evidence_manifest(db: Session, resource_id: int) -> dict:
    resource = db.get(Resource, resource_id)
    if resource is None or resource.deleted:
        raise BizException(R.METROLOGY_RESOURCE_NOT_FOUND, "资源不存在")
    instruments = db.scalars(
        select(MetrologyInstrument).where(
            MetrologyInstrument.resource_id == resource_id, MetrologyInstrument.deleted == 0
        )
    ).all()
    instrument_ids = [i.id for i in instruments]
    certs = (
        db.scalars(
            select(CalibrationCert).where(
                CalibrationCert.instrument_id.in_(instrument_ids),
                CalibrationCert.deleted == 0,
                CalibrationCert.is_latest.is_(True),
            )
        ).all()
        if instrument_ids
        else []
    )
    checks = (
        db.scalars(
            select(CheckRecord)
            .where(CheckRecord.instrument_id.in_(instrument_ids), CheckRecord.deleted == 0)
            .order_by(CheckRecord.id.desc())
            .limit(50)
        ).all()
        if instrument_ids
        else []
    )
    detections = db.scalars(
        select(DetectionTask)
        .where(DetectionTask.resource_id == resource_id, DetectionTask.deleted == 0)
        .order_by(DetectionTask.id.desc())
        .limit(50)
    ).all()
    impacts = db.scalars(
        select(ImpactTrace)
        .where(ImpactTrace.resource_id == resource_id, ImpactTrace.deleted == 0)
        .order_by(ImpactTrace.id.desc())
        .limit(50)
    ).all()
    installs = db.scalars(
        select(InstallRecord)
        .where(InstallRecord.resource_id == resource_id, InstallRecord.deleted == 0)
        .order_by(InstallRecord.id.desc())
        .limit(50)
    ).all()
    return {
        "resource": {
            "id": resource.id,
            "code": resource.code or resource.legacy_code or "",
            "name": resource.name,
            "objectType": resource.object_type,
            "status": resource.status,
            "metrologyStatus": resource.metrology_status,
            "nextCalibrationDate": _d(resource.next_calibration_date),
        },
        "instruments": [
            {
                "id": i.id,
                "instrumentNo": i.instrument_no,
                "name": i.instrument_name,
                "status": i.status,
                "lastDate": _d(i.last_date),
                "nextDate": _d(i.next_date),
            }
            for i in instruments
        ],
        "certificates": [
            {
                "certNo": c.cert_no,
                "version": c.cert_version,
                "conclusion": c.conclusion,
                "issueDate": _d(c.issue_date),
                "validTo": _d(c.valid_to),
            }
            for c in certs
        ],
        "checks": [
            {
                "checkNo": c.check_no,
                "checkDate": _d(c.check_date),
                "result": c.result,
                "deviationStatus": c.deviation_status,
            }
            for c in checks
        ],
        "detections": [detection_out(d) for d in detections],
        "impacts": [impact_out(i) for i in impacts],
        "installs": [install_out(i) for i in installs],
        "counts": {
            "instruments": len(instruments),
            "certificates": len(certs),
            "checks": len(checks),
            "detections": len(detections),
            "impacts": len(impacts),
            "installs": len(installs),
        },
    }


def assert_report_usable(db: Session, report_no: str) -> None:
    """报告签章前拦截：已登记检测任务且设备当前不合规 → 97025。"""
    report_no = (report_no or "").strip()
    if not report_no:
        return
    task = db.scalar(
        select(DetectionTask)
        .where(DetectionTask.report_no == report_no, DetectionTask.deleted == 0)
        .order_by(DetectionTask.id.desc())
    )
    if task is None or task.resource_id is None:
        return
    resource = db.get(Resource, task.resource_id)
    if resource is None or resource.deleted:
        return
    evaluation = evaluate_resource(db, resource, task.param_scope or "")
    if not evaluation["ok"]:
        raise BizException(
            R.DETECTION_TASK_BLOCKED,
            "报告登记的设备当前不合规：" + "；".join(evaluation["reasons"]),
        )
