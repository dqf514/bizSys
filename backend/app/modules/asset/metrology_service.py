"""资产计量与校准的业务规则（B1a，0.45.0）。

**service 不 commit**（事务边界在 router）；首参是同步 `Session`。

覆盖：

- 器具台账：建账（关联资源或独立标准器）、周期计算、强检周期、限用 / 免校、删除保护；
- 检定 / 校准计划：批量发起、年度生成、日历、指派、送检、完成；
- 证书版本库：新建版本（绝不原地改）、元数据编辑、删除并提升上一版、附件、PDF OCR；
- 预警：临期 / 逾期列表、一键提醒（Redis 日去重）；
- 超期自动停用（每日任务 + 手动）：统一一条策略 + 资源状态 / 豁免单；
- 机构名录与降级豁免单。

**唯一数据源**：计量器具与证书以本模块两张表为准；旧 `ast_calibration` 只在迁移时回填，
其端点保留 CRUD 供 API 兼容（MES 守卫按行回落）。
"""

from __future__ import annotations

import hashlib
import math
import mimetypes
import re
from calendar import monthrange
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

from pydantic.alias_generators import to_camel
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.common import recycle
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.notify import notify, users_with_perm
from app.common.pagination import PageParams, page_result
from app.core import response as R
from app.core import signature
from app.core.config import settings
from app.core.exceptions import BizException
from app.core.redis import get_redis
from app.modules.asset import resource_registry as registry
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
    CalibrationExemption,
    CalibrationPlan,
    CheckRecord,
    CheckTemplate,
    CrmBatch,
    CrmIssue,
    MetrologyAgency,
    MetrologyInstrument,
    Resource,
    StrongInspectStandard,
    TraceEdge,
    TraceNode,
    UncertaintyComponent,
    UncertaintyRecord,
)
from app.modules.modelcenter.crud import apply_values, assert_unique, bump
from app.modules.modelcenter.fieldspec import Field, validate_fields
from app.modules.modelcenter.ledger import out_base
from app.modules.modelcenter.numbers import next_unique_no
from app.modules.modelcenter.status_canon import label_of

# ---------------- 常量 ----------------

DUE_SOON_DAYS = 30
MAX_INITIATE = 200
MAX_GENERATE_ITER = 120
CERT_FILE_MAX_MB = 30
CERT_ALLOWED_EXT = ("pdf", "png", "jpg", "jpeg", "webp")

CATEGORY_CN = {"verify": "检定", "calibrate": "校准", "check": "验证"}
TRACE_CN = {"external": "外校", "self": "自校", "exempt": "免校"}
CONCLUSION_CN = {"qualified": "合格", "limited": "限用", "unqualified": "不合格"}
AGENCY_TYPE_CN = {
    "calibration": "校准机构",
    "testing": "检测机构",
    "maintenance": "维保服务商",
    "parts": "备件供应",
}
QUAL_TYPE_CN = {"CNAS": "CNAS", "CMA": "CMA", "LEGAL": "法定机构", "ISO17025": "ISO 17025"}
RATING_CN = {"A": "A", "B": "B", "C": "C"}
METROLOGY_STATUS_CN = {"qualified": "合格", "limited": "准用", "stopped": "停用", "pending": "待检"}
RESOURCE_STATUS_CN = {
    "in_use": "在用",
    "limited": "准用",
    "repairing": "维修中",
    "to_repair": "待修",
    "planned_maint": "计划维保",
    "sealed": "停用/封存",
    "idle": "闲置",
    "to_calibrate": "待校准",
    "to_accept": "待验收",
    "renovating": "改造中",
    "to_scrap": "待报废",
    "scrapped": "已报废",
}
#: 免检 / 免校类器具不再生成计划、不自动降级
EXEMPT_TRACE = "exempt"

# ---------------- 小工具 ----------------


def _d(value: Any) -> str:
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else (value or "")


def _n(value: Any) -> float | None:
    return float(value) if value is not None else None


def _pick(data: dict[str, Any], key: str, default: Any = None) -> Any:
    camel = to_camel(key)
    if key in data:
        return data[key]
    return data.get(camel, default)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "是"}


def add_months(day: date, months: int) -> date:
    """加 N 个月，月末钳制（1/31 + 1 月 = 2/28 或 2/29）。"""
    total = day.month - 1 + int(months or 0)
    year = day.year + total // 12
    month = total % 12 + 1
    last = monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def calc_next_date(
    last: date | None,
    cycle_months: int | None,
    cycle_days: int | None,
    *,
    fallback: date | None = None,
) -> date | None:
    """按周期计算下次到期日：月优先；都没有则默认 12 个月。"""
    base = last or fallback
    if base is None:
        return None
    if cycle_months and int(cycle_months) > 0:
        return add_months(base, int(cycle_months))
    if cycle_days and int(cycle_days) > 0:
        return base + timedelta(days=int(cycle_days))
    return add_months(base, 12)


def expire_state(next_date: date | None, today: date | None = None) -> tuple[int | None, str]:
    """到期读时判定：`(剩余天数, overdue|near|normal|none)`。"""
    if next_date is None:
        return None, "none"
    day = today or date.today()
    days = (next_date - day).days
    if days < 0:
        return days, "overdue"
    if days <= DUE_SOON_DAYS:
        return days, "near"
    return days, "normal"


def _validate(db: Session, fields: tuple[Field, ...], data: dict, *, partial: bool = False) -> dict:
    return validate_fields(
        db, fields, data, code=R.GENERIC_PARAM, ref_code=R.ASSET_MAINT_REF_INVALID, partial=partial
    )


def _doc_no(db: Session, values: dict, key: str, biz_type: str, model: Any, *, label: str) -> str:
    """取号：**一律按编号规则自动发放**（0.60.0 起忽略客户端传来的编号 —— 封死人工通道）。"""
    values.pop(key, None)
    no = next_unique_no(db, biz_type, model, key)
    assert_unique(db, model, key, no, code=R.ASSET_MAINT_DUPLICATE, label=label)
    return no


def _operator_name(user: Any) -> str:
    return getattr(user, "name", "") or getattr(user, "username", "") or ""


# ---------------- 字段规格 ----------------

INSTRUMENT_FIELDS = (
    Field("resource_code", "关联资源", kind="ref_select", ref="resource", max_len=64),
    Field("instrument_no", "器具编号", max_len=32),
    Field("instrument_name", "器具名称", required=True, max_len=128),
    Field("model", "型号", max_len=64),
    Field("spec", "规格", max_len=255),
    Field("serial_no", "出厂编号", max_len=64),
    Field("manufacturer", "制造单位", max_len=128),
    Field("measure_range", "测量范围", max_len=128),
    Field("accuracy", "准确度等级", max_len=64),
    Field("category", "计量类别", kind="select", options=CATEGORY_CN),
    Field("mandatory", "是否强检", kind="select", options={"0": "否", "1": "是"}),
    Field("strong_category", "强检类别", max_len=32),
    Field("legal_org", "法定机构", max_len=128),
    Field("cycle_months", "周期(月)", kind="int"),
    Field("cycle_days", "周期(天)", kind="int"),
    Field("last_date", "上次检定/校准日期", kind="date"),
    Field("next_date", "下次到期日", kind="date"),
    Field("agency_name", "计量机构", max_len=128),
    Field("site_code", "场所码", max_len=16),
    Field("dept_name", "使用部门", max_len=128),
    Field("custodian_name", "责任人", max_len=64),
    Field("applicable_standard", "适用规程/标准", max_len=255),
    Field("limit_params", "限用量程", max_len=300),
    Field("trace_type", "溯源方式", kind="select", options=TRACE_CN),
    Field("exempt_reason", "免校理由", max_len=300),
    Field("remark", "备注", max_len=500),
)

PLAN_FIELDS = (
    Field("plan_no", "计划号", max_len=32),
    Field("instrument_no", "器具编号", kind="ref_select", ref="metrology_instrument", required=True, max_len=32),
    Field("plan_type", "计划类型", kind="select", options=CATEGORY_CN),
    Field("plan_date", "计划日期", kind="date", required=True),
    Field("freq_type", "周期单位", kind="select", options={"month": "月", "day": "天"}),
    Field("freq_value", "周期值", kind="int"),
    Field("owner_name", "计量员", max_len=64),
    Field("remind_days", "提前提醒(天)", kind="int"),
    Field("source", "来源", kind="select", options={"auto": "自动", "manual": "手工"}),
    Field("remark", "备注", max_len=500),
)

AGENCY_FIELDS = (
    Field("code", "机构编码", max_len=32),
    Field("name", "机构名称", required=True, max_len=128),
    Field("type", "机构类型", kind="select", options=AGENCY_TYPE_CN),
    Field("credit_code", "统一社会信用代码", max_len=32),
    Field("qual_type", "资质类型", kind="select", options=QUAL_TYPE_CN),
    Field("qual_no", "资质证书号", max_len=80),
    Field("qual_valid_to", "资质有效期至", kind="date"),
    Field("scope", "认可/授权范围", max_len=500),
    Field("contact", "联系人", max_len=64),
    Field("phone", "联系电话", max_len=40),
    Field("address", "地址", max_len=200),
    Field("rating", "评级", kind="select", options=RATING_CN),
    Field("last_eval_at", "最近评价日期", kind="date"),
    Field("last_eval_conclusion", "最近评价结论", max_len=300),
    Field("crm_customer_id", "关联往来单位", kind="int"),
    Field("remark", "备注", max_len=300),
)

# ---------------- 出参 ----------------


def instrument_out(row: MetrologyInstrument) -> dict:
    days, state = expire_state(row.next_date)
    return out_base(
        row,
        METROLOGY_INSTRUMENT_FLOW,
        {
            "instrumentNo": row.instrument_no,
            "resourceId": row.resource_id,
            "resourceCode": row.resource_code or "",
            "instrumentName": row.instrument_name or "",
            "model": row.model or "",
            "spec": row.spec or "",
            "serialNo": row.serial_no or "",
            "manufacturer": row.manufacturer or "",
            "measureRange": row.measure_range or "",
            "accuracy": row.accuracy or "",
            "category": row.category or "",
            "categoryText": CATEGORY_CN.get(row.category or "", row.category or ""),
            "mandatory": bool(row.mandatory),
            "strongCategory": row.strong_category or "",
            "legalOrg": row.legal_org or "",
            "cycleMonths": row.cycle_months,
            "cycleDays": row.cycle_days,
            "lastDate": _d(row.last_date),
            "nextDate": _d(row.next_date),
            "days": days,
            "expireState": state,
            "statusText": METROLOGY_STATUS_CN.get(row.status or "", row.status or ""),
            "agencyId": row.agency_id,
            "agencyName": row.agency_name or "",
            "siteCode": row.site_code or "",
            "deptName": row.dept_name or "",
            "custodianId": row.custodian_id,
            "custodianName": row.custodian_name or "",
            "lastCertNo": row.last_cert_no or "",
            "stopReason": row.stop_reason or "",
            "applicableStandard": row.applicable_standard or "",
            "limitParams": row.limit_params or "",
            "traceType": row.trace_type or "",
            "traceTypeText": TRACE_CN.get(row.trace_type or "", row.trace_type or ""),
            "exemptReason": row.exempt_reason or "",
            "exemptApprover": row.exempt_approver or "",
            "remark": row.remark or "",
        },
    )


def plan_out(row: CalibrationPlan) -> dict:
    return out_base(
        row,
        CALIBRATION_PLAN_FLOW,
        {
            "planNo": row.plan_no,
            "instrumentId": row.instrument_id,
            "instrumentNo": row.instrument_no or "",
            "resourceId": row.resource_id,
            "instrumentName": row.instrument_name or "",
            "planType": row.plan_type or "",
            "planTypeText": CATEGORY_CN.get(row.plan_type or "", row.plan_type or ""),
            "planDate": _d(row.plan_date),
            "freqType": row.freq_type or "",
            "freqValue": row.freq_value,
            "lastDate": _d(row.last_date),
            "ownerId": row.owner_id,
            "ownerName": row.owner_name or "",
            "remindDays": int(row.remind_days or 0),
            "source": row.source or "",
            "doneDate": _d(row.done_date),
            "doneBy": row.done_by or "",
            "certId": row.cert_id,
            "certNo": row.cert_no or "",
            "agencyName": row.agency_name or "",
            "sentDate": _d(row.sent_date),
            "expectBackAt": _d(row.expect_back_at),
            "sendNo": row.send_no or "",
            "overdue": bool(row.status != "done" and row.plan_date and row.plan_date < date.today()),
            "remark": row.remark or "",
        },
    )


def cert_out(row: CalibrationCert, *, files: list[Any] | None = None) -> dict:
    file_rows = files or []
    first = file_rows[0] if file_rows else None
    return {
        "id": row.id,
        "certNo": row.cert_no,
        "version": row.cert_version,
        "isLatest": bool(row.is_latest),
        "versionCount": int(row.version_count or 1),
        "prevVersionId": row.prev_version_id,
        "instrumentId": row.instrument_id,
        "instrumentNo": row.instrument_no or "",
        "resourceId": row.resource_id,
        "instrumentName": row.instrument_name or "",
        "planId": row.plan_id,
        "certType": row.cert_type or "",
        "certTypeText": CATEGORY_CN.get(row.cert_type or "", row.cert_type or ""),
        "agencyId": row.agency_id,
        "agencyName": row.agency_name or "",
        "conclusion": row.conclusion or "",
        "conclusionText": CONCLUSION_CN.get(row.conclusion or "", row.conclusion or ""),
        "issueDate": _d(row.issue_date),
        "validTo": _d(row.valid_to),
        "uncertainty": row.uncertainty or "",
        "limitScope": row.limit_scope or "",
        "ocrExtracted": bool(row.ocr_extracted),
        "uploadedBy": row.uploaded_by or "",
        "legacyFilePath": row.legacy_file_path or "",
        "hasFile": bool(first) or bool(row.legacy_file_path),
        "fileId": first.id if first else None,
        "fileName": (first.file_name if first else ""),
        "fileSize": int(first.size or 0) if first else 0,
        "fileHash": (first.sha256 if first else ""),
        "remark": row.remark or "",
        # ---- 复核（B6，0.49.0）----
        "status": row.status or "",
        "statusText": label_of("ast_calibration_cert", row.status or ""),
        "reviewedBy": row.reviewed_by or "",
        "reviewedAt": row.reviewed_at.strftime("%Y-%m-%d %H:%M:%S") if row.reviewed_at else "",
        "reviewComment": row.review_comment or "",
        "rejectReason": row.reject_reason or "",
        "signatureValid": verify_cert_signature(row),
        "createTime": row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
        "updateTime": row.update_time.strftime("%Y-%m-%d %H:%M:%S") if row.update_time else "",
    }


#: 证书复核电子签名的规范化字段（**顺序即签名顺序，不可调**）
CERT_REVIEW_FIELDS = (
    "biz_type",
    "cert_no",
    "cert_version",
    "instrument_no",
    "conclusion",
    "issue_date",
    "valid_to",
    "content_hash",
    "reviewed_by_id",
    "reviewed_by_name",
    "reviewed_at",
)


def cert_sign_payload(row: CalibrationCert) -> dict:
    """证书复核签名的载荷（**签与验共用这一个构造函数**）。"""
    return {
        "biz_type": "metrology_cert_review",
        "cert_no": row.cert_no or "",
        "cert_version": int(row.cert_version or 1),
        "instrument_no": row.instrument_no or "",
        "conclusion": row.conclusion or "",
        "issue_date": _d(row.issue_date),
        "valid_to": _d(row.valid_to),
        "content_hash": row.review_content_hash or "",
        "reviewed_by_id": int(row.reviewed_by_id or 0),
        "reviewed_by_name": row.reviewed_by or "",
        # MySQL DATETIME(0)：签名按**秒口径**，否则重算必然对不上
        "reviewed_at": row.reviewed_at.replace(microsecond=0).isoformat(timespec="seconds")
        if row.reviewed_at
        else "",
    }


def verify_cert_signature(row: CalibrationCert) -> bool:
    """复核签名是否有效（没签过 = False）。"""
    if not (row.review_signature or "").strip():
        return False
    return signature.verify_with_version(
        cert_sign_payload(row), CERT_REVIEW_FIELDS, row.review_signature, row.review_sign_version or None
    )


def agency_out(row: MetrologyAgency) -> dict:
    qual_state = "none"
    if row.qual_valid_to is not None:
        if row.qual_valid_to < date.today():
            qual_state = "expired"
        elif row.qual_valid_to <= date.today() + timedelta(days=DUE_SOON_DAYS):
            qual_state = "expiring"
        else:
            qual_state = "valid"
    return out_base(
        row,
        METROLOGY_AGENCY_FLOW,
        {
            "code": row.code,
            "name": row.name or "",
            "type": row.type or "",
            "typeText": AGENCY_TYPE_CN.get(row.type or "", row.type or ""),
            "creditCode": row.credit_code or "",
            "qualType": row.qual_type or "",
            "qualTypeText": QUAL_TYPE_CN.get(row.qual_type or "", row.qual_type or ""),
            "qualNo": row.qual_no or "",
            "qualValidTo": _d(row.qual_valid_to),
            "qualState": qual_state,
            "scope": row.scope or "",
            "contact": row.contact or "",
            "phone": row.phone or "",
            "address": row.address or "",
            "rating": row.rating or "",
            "lastEvalAt": _d(row.last_eval_at),
            "lastEvalConclusion": row.last_eval_conclusion or "",
            "crmCustomerId": row.crm_customer_id,
            "usable": bool(row.status == "active" and qual_state != "expired"),
            "remark": row.remark or "",
        },
    )


def exemption_out(row: CalibrationExemption) -> dict:
    return {
        "id": row.id,
        "exemptionNo": row.exemption_no,
        "instrumentId": row.instrument_id,
        "resourceId": row.resource_id,
        "reason": row.reason or "",
        "validFrom": _d(row.valid_from),
        "validTo": _d(row.valid_to),
        "approvedBy": row.approved_by or "",
        "status": row.status or "",
        "remark": row.remark or "",
        "createTime": row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
    }


def strong_standard_out(row: StrongInspectStandard) -> dict:
    return {
        "id": row.id,
        "categoryCode": row.category_code,
        "categoryName": row.category_name,
        "examples": row.examples or "",
        "cycleMonths": int(row.cycle_months or 12),
        "legalOrg": row.legal_org or "",
        "legalOrgCode": row.legal_org_code or "",
        "basis": row.basis or "",
        "status": row.status or "",
        "remark": row.remark or "",
    }


# ---------------- 器具台账 ----------------


def _resolve_resource(db: Session, code: str) -> Resource | None:
    res = registry.resolve_code(db, code)
    if res is None:
        raise BizException(R.METROLOGY_RESOURCE_NOT_FOUND, f"资源「{code}」不存在或已删除")
    if res.status == "scrapped":
        raise BizException(R.METROLOGY_RESOURCE_NOT_FOUND, f"资源「{code}」已报废，不能建计量器具")
    return res


def _fill_from_resource(row: MetrologyInstrument, res: Resource) -> None:
    row.resource_id = res.id
    row.resource_code = registry.resource_code_of(res)
    if not row.instrument_name:
        row.instrument_name = res.name or row.instrument_no
    if not row.dept_name:
        row.dept_name = res.dept_name or ""
    if not row.site_code:
        row.site_code = res.site_code or ""
    if not row.custodian_id:
        row.custodian_id = res.custodian_id
    if not row.custodian_name:
        row.custodian_name = res.custodian_name or ""


def _apply_strong_standard(db: Session, row: MetrologyInstrument) -> None:
    """强检器具：新建时从标准类别拷贝法定周期 / 法定机构（只拷一次）。"""
    if not row.mandatory or not row.strong_category:
        return
    std = db.scalar(
        select(StrongInspectStandard).where(
            StrongInspectStandard.category_code == row.strong_category,
            StrongInspectStandard.deleted == 0,
        )
    )
    if std is None:
        return
    if not row.cycle_months and not row.cycle_days:
        row.cycle_months = int(std.cycle_months or 12)
    if not row.legal_org:
        row.legal_org = std.legal_org or ""


def create_instrument(db: Session, data: dict, user: Any) -> MetrologyInstrument:
    values = _validate(db, INSTRUMENT_FIELDS, data)
    values["mandatory"] = _as_bool(values.get("mandatory", 0))
    values.pop("exempt_approver", None)
    trace_type = (values.get("trace_type") or "external").strip()
    if trace_type == EXEMPT_TRACE and not (values.get("exempt_reason") or "").strip():
        raise BizException(R.GENERIC_PARAM, "免校必须填写免校理由")
    resource_code = (values.pop("resource_code", "") or "").strip()
    instrument_no = _doc_no(
        db, values, "instrument_no", "instrument", MetrologyInstrument, label="器具编号"
    )

    row = MetrologyInstrument(
        instrument_no=instrument_no,
        category=values.get("category") or "calibrate",
        trace_type=trace_type,
        status="qualified" if trace_type == EXEMPT_TRACE else "pending",
    )
    apply_values(row, values, user, is_new=True)
    row.exempt_approver = _operator_name(user) if trace_type == EXEMPT_TRACE else ""

    # 周期与到期日
    if not row.cycle_months and not row.cycle_days:
        row.cycle_months = 12
    if row.next_date is None:
        row.next_date = calc_next_date(row.last_date, row.cycle_months, row.cycle_days, fallback=date.today())

    _apply_strong_standard(db, row)
    if row.next_date is None and row.cycle_months:
        row.next_date = calc_next_date(date.today(), row.cycle_months, row.cycle_days)

    db.add(row)
    db.flush()

    if resource_code:
        res = _resolve_resource(db, resource_code)
        _fill_from_resource(row, res)
    else:
        registry.create_manual_for_instrument(db, row)

    registry.bump_metrology(
        db,
        row.resource_id,
        metrology_status=row.status,
        last_date=row.last_date,
        next_date=row.next_date,
    )
    registry.add_event(
        db,
        resource_id=row.resource_id,
        event_type="metrology",
        ref_type="metrology_instrument",
        ref_id=row.id,
        ref_no=row.instrument_no,
        summary=f"器具建账：{row.instrument_name}",
        operator_id=getattr(user, "id", None),
        operator_name=_operator_name(user),
    )
    db.flush()
    return row


def update_instrument(db: Session, row: MetrologyInstrument, data: dict, user: Any) -> None:
    values = _validate(db, INSTRUMENT_FIELDS, data, partial=True)
    values.pop("instrument_no", None)  # 器具编号不允许改
    if "mandatory" in values:
        values["mandatory"] = _as_bool(values["mandatory"])
    resource_code = (values.pop("resource_code", "") or "").strip()
    if resource_code:
        res = _resolve_resource(db, resource_code)
        _fill_from_resource(row, res)
    trace_type = (values.get("trace_type") or row.trace_type or "external").strip()
    if trace_type == EXEMPT_TRACE and not (values.get("exempt_reason") or row.exempt_reason or "").strip():
        raise BizException(R.GENERIC_PARAM, "免校必须填写免校理由")
    apply_values(row, values, user)
    if row.next_date is None or any(k in values for k in ("cycle_months", "cycle_days", "last_date")):
        row.next_date = calc_next_date(
            row.last_date, row.cycle_months, row.cycle_days, fallback=row.next_date or date.today()
        )
    registry.bump_metrology(
        db,
        row.resource_id,
        metrology_status=row.status,
        last_date=row.last_date,
        next_date=row.next_date,
    )
    bump(db, row)


def guard_instrument_delete(db: Session, row: MetrologyInstrument) -> None:
    cert = db.scalar(
        select(CalibrationCert.id).where(
            CalibrationCert.instrument_id == row.id,
            CalibrationCert.deleted == 0,
        )
    )
    if cert:
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "器具已有证书，不能删除；请停用或作废证书")
    plan = db.scalar(
        select(CalibrationPlan.id).where(
            CalibrationPlan.instrument_id == row.id,
            CalibrationPlan.deleted == 0,
            CalibrationPlan.status.in_(("pending", "arranged", "overdue")),
        )
    )
    if plan:
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "器具存在未完成计划，不能删除；请先取消计划")


# ---------------- 计划 ----------------


def _resolve_instrument(db: Session, instrument_no: str) -> MetrologyInstrument:
    row = db.scalar(
        select(MetrologyInstrument).where(
            MetrologyInstrument.instrument_no == (instrument_no or "").strip(),
            MetrologyInstrument.deleted == 0,
        )
    )
    if row is None:
        raise BizException(R.ASSET_MAINT_REF_INVALID, f"器具「{instrument_no}」不存在")
    return row


def _assert_plan_slot(db: Session, instrument_id: int, plan_date: date, exclude_id: int = 0) -> None:
    stmt = select(CalibrationPlan.id).where(
        CalibrationPlan.instrument_id == instrument_id,
        CalibrationPlan.plan_date == plan_date,
        CalibrationPlan.deleted == 0,
    )
    if exclude_id:
        stmt = stmt.where(CalibrationPlan.id != exclude_id)
    if db.scalar(stmt):
        raise BizException(R.ASSET_MAINT_DUPLICATE, f"该器具 {plan_date} 已有计划")


def create_plan(db: Session, data: dict, user: Any) -> CalibrationPlan:
    values = _validate(db, PLAN_FIELDS, data)
    instrument_no = (values.pop("instrument_no", "") or "").strip()
    inst = _resolve_instrument(db, instrument_no)
    plan_no = _doc_no(db, values, "plan_no", "calibration_plan", CalibrationPlan, label="计划号")
    plan_date = values.get("plan_date") or date.today()
    _assert_plan_slot(db, inst.id, plan_date)

    row = CalibrationPlan(
        plan_no=plan_no,
        instrument_id=inst.id,
        instrument_no=inst.instrument_no,
        resource_id=inst.resource_id,
        instrument_name=inst.instrument_name,
        plan_date=plan_date,
        status="pending",
        source=values.get("source") or "manual",
    )
    apply_values(row, values, user, is_new=True)
    if row.remind_days is None:
        row.remind_days = DUE_SOON_DAYS
    db.add(row)
    db.flush()
    return row


def update_plan(db: Session, row: CalibrationPlan, data: dict, user: Any) -> None:
    values = _validate(db, PLAN_FIELDS, data, partial=True)
    values.pop("plan_no", None)
    instrument_no = (values.pop("instrument_no", "") or "").strip()
    if instrument_no:
        inst = _resolve_instrument(db, instrument_no)
        row.instrument_id = inst.id
        row.instrument_no = inst.instrument_no
        row.resource_id = inst.resource_id
        row.instrument_name = inst.instrument_name
    plan_date = values.get("plan_date")
    if plan_date:
        _assert_plan_slot(db, row.instrument_id, plan_date, exclude_id=row.id)
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 机构 ----------------


def create_agency(db: Session, data: dict, user: Any) -> MetrologyAgency:
    values = _validate(db, AGENCY_FIELDS, data)
    code = _doc_no(db, values, "code", "metrology_agency", MetrologyAgency, label="机构编码")
    row = MetrologyAgency(code=code, status="active", type=values.get("type") or "calibration")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_agency(db: Session, row: MetrologyAgency, data: dict, user: Any) -> None:
    values = _validate(db, AGENCY_FIELDS, data, partial=True)
    values.pop("code", None)
    apply_values(row, values, user)
    bump(db, row)


def guard_agency_delete(db: Session, row: MetrologyAgency) -> None:
    used = db.scalar(
        select(MetrologyInstrument.id).where(
            MetrologyInstrument.agency_id == row.id,
            MetrologyInstrument.deleted == 0,
        )
    )
    if used:
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "机构已被器具引用，不能删除；请改为停用")


# ---------------- 计划动作 ----------------


def initiate(
    db: Session,
    *,
    ids: list[int],
    owner_id: int | None,
    owner_name: str,
    plan_date: date | None,
    plan_type: str,
    user: Any,
) -> dict:
    created: list[dict] = []
    skipped: list[dict] = []
    when = plan_date or (date.today() + timedelta(days=7))
    for iid in ids[:MAX_INITIATE]:
        inst = db.get(MetrologyInstrument, iid)
        if inst is None or inst.deleted:
            skipped.append({"id": iid, "reason": "器具不存在"})
            continue
        if inst.trace_type == EXEMPT_TRACE:
            skipped.append({"id": iid, "instrumentNo": inst.instrument_no, "reason": "免校器具"})
            continue
        if inst.status == "stopped":
            skipped.append({"id": iid, "instrumentNo": inst.instrument_no, "reason": "已停用"})
            continue
        exists = db.scalar(
            select(CalibrationPlan.id).where(
                CalibrationPlan.instrument_id == inst.id,
                CalibrationPlan.deleted == 0,
                CalibrationPlan.status != "done",
            )
        )
        if exists:
            skipped.append({"id": iid, "instrumentNo": inst.instrument_no, "reason": "已有未完成计划"})
            continue
        try:
            _assert_plan_slot(db, inst.id, when)
        except BizException:
            skipped.append({"id": iid, "instrumentNo": inst.instrument_no, "reason": "同日已有计划"})
            continue
        plan_no = next_unique_no(db, "calibration_plan", CalibrationPlan, "plan_no")
        row = CalibrationPlan(
            plan_no=plan_no,
            instrument_id=inst.id,
            instrument_no=inst.instrument_no,
            resource_id=inst.resource_id,
            instrument_name=inst.instrument_name,
            plan_type=plan_type or inst.category or "calibrate",
            plan_date=when,
            owner_id=owner_id,
            owner_name=owner_name or "",
            remind_days=DUE_SOON_DAYS,
            source="manual",
            status="arranged",
            create_by=getattr(user, "id", None),
        )
        db.add(row)
        db.flush()
        created.append({"id": row.id, "planNo": row.plan_no, "instrumentNo": inst.instrument_no})
    return {
        "requested": len(ids),
        "created": len(created),
        "skipped": len(skipped),
        "createdDetail": created,
        "skippedDetail": skipped,
    }


def generate_year(db: Session, *, year: int, include_overdue: bool, user: Any) -> dict:
    start = date(year, 1, 1)
    end = date(year, 12, 31)
    today = date.today()
    created: list[dict] = []
    skipped = 0
    instruments = db.scalars(
        select(MetrologyInstrument).where(MetrologyInstrument.deleted == 0)
    ).all()
    for inst in instruments:
        if inst.status == "stopped" or inst.trace_type == EXEMPT_TRACE:
            continue
        anchor = inst.next_date or inst.last_date
        if anchor is None:
            continue
        cycle_m = int(inst.cycle_months or 0)
        cycle_d = int(inst.cycle_days or 0)
        cursor = anchor
        hops = 0
        while cursor < start and hops < MAX_GENERATE_ITER:
            cursor = calc_next_date(cursor, cycle_m, cycle_d) or (cursor + timedelta(days=365))
            hops += 1
        while cursor <= end and hops < MAX_GENERATE_ITER:
            if not include_overdue and cursor < today:
                cursor = calc_next_date(cursor, cycle_m, cycle_d) or (cursor + timedelta(days=365))
                hops += 1
                continue
            exists = db.scalar(
                select(CalibrationPlan.id).where(
                    CalibrationPlan.instrument_id == inst.id,
                    CalibrationPlan.plan_date == cursor,
                    CalibrationPlan.deleted == 0,
                )
            )
            if exists:
                skipped += 1
            else:
                plan_no = next_unique_no(db, "calibration_plan", CalibrationPlan, "plan_no")
                row = CalibrationPlan(
                    plan_no=plan_no,
                    instrument_id=inst.id,
                    instrument_no=inst.instrument_no,
                    resource_id=inst.resource_id,
                    instrument_name=inst.instrument_name,
                    plan_type=inst.category or "calibrate",
                    plan_date=cursor,
                    source="auto",
                    remind_days=DUE_SOON_DAYS,
                    status="overdue" if cursor < today else "pending",
                    create_by=getattr(user, "id", None),
                )
                db.add(row)
                db.flush()
                created.append(
                    {
                        "id": row.id,
                        "planNo": row.plan_no,
                        "instrumentNo": inst.instrument_no,
                        "planDate": cursor.isoformat(),
                    }
                )
            cursor = calc_next_date(cursor, cycle_m, cycle_d) or (cursor + timedelta(days=365))
            hops += 1
    return {"year": year, "created": len(created), "skipped": skipped, "detail": created}


def calendar(db: Session, year: int, month: int) -> dict:
    first = date(year, month, 1)
    last = date(year, month, monthrange(year, month)[1])
    rows = db.scalars(
        select(CalibrationPlan).where(
            CalibrationPlan.deleted == 0,
            CalibrationPlan.plan_date >= first,
            CalibrationPlan.plan_date <= last,
        )
    ).all()
    by_day: dict[str, list[dict]] = {}
    summary = {"pending": 0, "arranged": 0, "done": 0, "overdue": 0}
    for row in rows:
        key = row.plan_date.day
        by_day.setdefault(str(key), []).append(
            {
                "id": row.id,
                "planNo": row.plan_no,
                "instrumentNo": row.instrument_no,
                "instrumentName": row.instrument_name,
                "planType": row.plan_type,
                "status": row.status,
                "ownerName": row.owner_name,
            }
        )
        if row.status in summary:
            summary[row.status] += 1
    return {
        "year": year,
        "month": month,
        "firstDay": first.isoformat(),
        "lastDay": last.isoformat(),
        "firstWeekday": first.weekday(),
        "daysInMonth": last.day,
        "byDay": by_day,
        "summary": summary,
    }


def assign(db: Session, plan: CalibrationPlan, *, owner_id: int | None, owner_name: str) -> CalibrationPlan:
    if plan.status not in ("pending", "overdue"):
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "当前状态不允许指派")
    plan.owner_id = owner_id
    plan.owner_name = owner_name or plan.owner_name
    plan.status = "arranged"
    bump(db, plan)
    return plan


def _agency_for_send(db: Session, agency_code: str) -> MetrologyAgency:
    agency = db.scalar(
        select(MetrologyAgency).where(
            MetrologyAgency.deleted == 0,
            or_(
                MetrologyAgency.code == (agency_code or "").strip(),
                MetrologyAgency.name == (agency_code or "").strip(),
            ),
        )
    )
    if agency is None:
        raise BizException(R.METROLOGY_AGENCY_INVALID, f"机构「{agency_code}」不在合格名录")
    if agency.status != "active":
        raise BizException(R.METROLOGY_AGENCY_INVALID, f"机构「{agency.name}」当前状态不可送检")
    if agency.type not in ("calibration", "testing"):
        raise BizException(R.METROLOGY_AGENCY_INVALID, f"机构「{agency.name}」不是校准/检测机构")
    if agency.qual_valid_to is not None and agency.qual_valid_to < date.today():
        raise BizException(R.METROLOGY_AGENCY_INVALID, f"机构「{agency.name}」资质已于 {agency.qual_valid_to} 过期")
    return agency


def send_out(
    db: Session,
    plan: CalibrationPlan,
    *,
    agency_code: str,
    sent_date: date | None,
    expect_back_at: date | None,
    user: Any,
) -> CalibrationPlan:
    if plan.status not in ("pending", "arranged", "overdue"):
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "当前状态不允许送检")
    agency = _agency_for_send(db, agency_code)
    plan.agency_name = agency.name
    plan.sent_date = sent_date or date.today()
    plan.expect_back_at = expect_back_at
    if not plan.send_no:
        plan.send_no = next_unique_no(db, "metrology_send", CalibrationPlan, "send_no")
    plan.status = "arranged"
    inst = db.get(MetrologyInstrument, plan.instrument_id)
    if inst is not None and not inst.deleted:
        inst.status = "pending"
        inst.agency_id = agency.id
        inst.agency_name = agency.name
        registry.bump_metrology(db, inst.resource_id, metrology_status="pending", next_date=inst.next_date)
        registry.add_event(
            db,
            resource_id=inst.resource_id,
            event_type="metrology",
            ref_type="calibration_plan",
            ref_id=plan.id,
            ref_no=plan.plan_no,
            summary=f"送检：{agency.name}",
            operator_id=getattr(user, "id", None),
            operator_name=_operator_name(user),
        )
    bump(db, plan)
    return plan


def complete_plan(
    db: Session,
    plan: CalibrationPlan,
    *,
    done_date: date | None,
    cert_no: str,
    cert_data: dict | None = None,
    user: Any,
) -> CalibrationPlan:
    """完成计划：**一个事务内**建证书新版本（可选）→ 回写器具/资源 → 计划 done。"""
    if plan.status not in ("arranged", "overdue", "pending"):
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "当前状态不允许完成")
    cert = db.scalar(
        select(CalibrationCert).where(
            CalibrationCert.cert_no == (cert_no or "").strip(),
            CalibrationCert.instrument_id == plan.instrument_id,
            CalibrationCert.is_latest.is_(True),
            CalibrationCert.deleted == 0,
        )
    )
    if cert is None and cert_data:
        payload = dict(cert_data)
        payload["cert_no"] = cert_no
        payload["instrument_no"] = plan.instrument_no
        payload["plan_id"] = plan.id
        cert = create_cert(db, payload, user)
    if cert is None:
        raise BizException(R.ASSET_MAINT_REF_INVALID, f"器具 {plan.instrument_no} 没有证书「{cert_no}」的最新版本")
    done = done_date or date.today()
    plan.status = "done"
    plan.done_date = done
    plan.done_by = _operator_name(user)
    plan.cert_id = cert.id
    plan.cert_no = cert.cert_no
    plan.last_date = done
    bump(db, plan)
    _apply_cert(db, cert, user)
    return plan


def remind_plans(db: Session, *, ids: list[int], user: Any) -> dict:
    stmt = select(CalibrationPlan).where(CalibrationPlan.deleted == 0, CalibrationPlan.status != "done")
    if ids:
        stmt = stmt.where(CalibrationPlan.id.in_(ids[:500]))
    rows = db.scalars(stmt.order_by(CalibrationPlan.plan_date.asc()).limit(300)).all()
    today = date.today()
    sent = 0
    skipped = 0
    for row in rows:
        days = (row.plan_date - today).days if row.plan_date else None
        if days is None or days > 30:
            continue
        targets = [row.owner_id] if row.owner_id else users_with_perm(db, "asset:metrologyPlan:list")
        if not targets:
            skipped += 1
            continue
        if not _dedupe(f"metrology:plan:{row.id}:{today.isoformat()}"):
            skipped += 1
            continue
        level = "逾期" if days < 0 else "临期"
        content = f"器具 {row.instrument_no} 的{level}检定/校准计划（{row.plan_date}）"
        sent += notify(
            db,
            targets,
            f"{level}计量计划 {row.plan_no}",
            content,
            biz_type="metrology_plan",
            biz_id=row.id,
            link=f"/asset/metrology/plans?id={row.id}",
            create_by=getattr(user, "id", None),
        )
    return {"selected": len(rows), "messages": sent, "skipped": skipped}


# ---------------- 证书 ----------------


def cert_list(db: Session, query_params: Any, page: PageParams) -> dict:
    from app.common.filters import apply_list_filters

    stmt, total = apply_list_filters(
        select(CalibrationCert),
        CalibrationCert,
        query_params,
        db,
        page,
        search_cols=["cert_no", "instrument_no", "instrument_name", "agency_name"],
        filter_cols={"conclusion", "cert_type", "instrument_no"},
        range_cols={"issue_date", "valid_to"},
        sort_cols={"issue_date", "valid_to", "cert_no", "id", "create_time", "update_time"},
        default_sort=("issue_date", "desc"),
    )
    latest_only = str(query_params.get("latestOnly", "true")).lower() not in {"0", "false", "no"}
    if latest_only:
        stmt = stmt.where(CalibrationCert.is_latest.is_(True))
    rows = db.scalars(stmt).all()
    return page_result([cert_out(r) for r in rows], total, page.page, page.size)


def _cert_rows(db: Session, cert_no: str) -> list[CalibrationCert]:
    return list(
        db.scalars(
            select(CalibrationCert)
            .where(CalibrationCert.cert_no == (cert_no or "").strip())
            .order_by(CalibrationCert.cert_version.asc(), CalibrationCert.id.asc())
        ).all()
    )


def _cert_files(db: Session, cert_id: int) -> list[Any]:
    return att.list_of(db, att.DOMAIN_METROLOGY, owner_type="metrology_cert", owner_id=cert_id)


def cert_detail(db: Session, cert: CalibrationCert) -> dict:
    return cert_out(cert, files=_cert_files(db, cert.id))


def create_cert(db: Session, data: dict, user: Any) -> CalibrationCert:
    cert_no = (_pick(data, "cert_no", "") or "").strip()
    if not cert_no:
        raise BizException(R.GENERIC_PARAM, "证书号不能为空")
    instrument_no = (_pick(data, "instrument_no", "") or "").strip()
    inst = _resolve_instrument(db, instrument_no)
    conclusion = (_pick(data, "conclusion", "qualified") or "qualified").strip()
    if conclusion not in CONCLUSION_CN:
        raise BizException(R.GENERIC_PARAM, "结论只能是 qualified/limited/unqualified")
    issue_date = _pick(data, "issue_date")
    if not issue_date:
        raise BizException(R.GENERIC_PARAM, "签发日期不能为空")
    valid_to = _pick(data, "valid_to")
    if valid_to and valid_to < issue_date:
        raise BizException(R.GENERIC_PARAM, "签发日期不能晚于有效期")
    limit_scope = (_pick(data, "limit_scope", "") or "").strip()
    if conclusion == "limited":
        if not limit_scope:
            raise BizException(R.GENERIC_PARAM, "限用结论必须填写限用范围")
        if not (inst.limit_params or "").strip():
            raise BizException(R.GENERIC_PARAM, "限用结论要求器具已配置限用量程")

    group = _cert_rows(db, cert_no)
    if group:
        foreign = [r for r in group if r.instrument_id != inst.id]
        if foreign:
            raise BizException(R.METROLOGY_CERT_VERSION_CONFLICT, f"证书号「{cert_no}」已属于其他器具")
        archive = _as_bool(_pick(data, "archive_as_new_version", True))
        if not archive:
            raise BizException(R.METROLOGY_CERT_VERSION_CONFLICT, "证书号已存在，修订必须新建版本")
        for old in group:
            old.is_latest = False
    version = max([int(r.cert_version or 1) for r in group], default=0) + 1
    prev = max(group, key=lambda r: int(r.cert_version or 1)) if group else None
    version_count = len(group) + 1

    row = CalibrationCert(
        cert_no=cert_no,
        cert_version=version,
        is_latest=True,
        version_count=version_count,
        prev_version_id=prev.id if prev else None,
        instrument_id=inst.id,
        instrument_no=inst.instrument_no,
        resource_id=inst.resource_id,
        instrument_name=inst.instrument_name,
        plan_id=_pick(data, "plan_id"),
        cert_type=(_pick(data, "cert_type") or inst.category or "calibrate"),
        agency_id=_pick(data, "agency_id"),
        agency_name=(_pick(data, "agency_name") or inst.agency_name or ""),
        conclusion=conclusion,
        issue_date=issue_date,
        valid_to=valid_to,
        uncertainty=(_pick(data, "uncertainty") or ""),
        limit_scope=limit_scope,
        ocr_extracted=_as_bool(_pick(data, "ocr_extracted", False)),
        ocr_text=(_pick(data, "ocr_text") or ""),
        uploaded_by=_operator_name(user),
        remark=(_pick(data, "remark") or ""),
        create_by=getattr(user, "id", None),
    )
    db.add(row)
    db.flush()
    for old in group:
        old.version_count = version_count
        old.update_by = getattr(user, "id", None)
    _apply_cert(db, row, user)
    return row


def update_cert_meta(db: Session, row: CalibrationCert, data: dict, user: Any) -> CalibrationCert:
    # 复核中 / 已生效 / 已驳回的证书不允许改元数据（0.49.0）：审批中改内容等于让复核人审的不是同一份东西；
    # 要改只能新建版本（`create_cert` 的 `archiveAsNewVersion`）。
    if (row.status or "") != "draft":
        raise BizException(R.METROLOGY_CERT_VERSION_CONFLICT, "只有待复核的证书可以改元数据，其余状态请新建版本")
    restricted = ("cert_no", "cert_version", "issue_date", "valid_to", "conclusion", "instrument_id", "instrument_no")
    if any(k in data or to_camel(k) in data for k in restricted):
        raise BizException(R.METROLOGY_CERT_VERSION_CONFLICT, "证书号/版本/日期/结论/器具只能通过新建版本修改")
    if "uncertainty" in data or "uncertainty" in {to_camel(k) for k in data}:
        row.uncertainty = _pick(data, "uncertainty", row.uncertainty) or ""
    if "limit_scope" in data or "limitScope" in data:
        row.limit_scope = _pick(data, "limit_scope", row.limit_scope) or ""
    if "agency_name" in data or "agencyName" in data:
        row.agency_name = _pick(data, "agency_name", row.agency_name) or ""
    if "remark" in data:
        row.remark = _pick(data, "remark", row.remark) or ""
    bump(db, row)
    return row


def delete_cert(db: Session, row: CalibrationCert, user: Any) -> None:
    was_latest = bool(row.is_latest)
    for file_row in _cert_files(db, row.id):
        att.soft_delete(db, file_row, user=user, module="asset", resource="Attachment")
    recycle.soft_delete(
        db,
        CalibrationCert,
        row,
        user=user,
        module="asset",
        resource="CalibrationCert",
        restore_fields={"cert_no": row.cert_no},
    )
    if was_latest:
        rest = [r for r in _cert_rows(db, row.cert_no) if not r.deleted and r.id != row.id]
        if rest:
            nxt = max(rest, key=lambda r: int(r.cert_version or 1))
            nxt.is_latest = True
            nxt.version_count = len(rest)
            db.flush()


def cert_versions(db: Session, cert_no: str) -> list[dict]:
    return [cert_out(r, files=_cert_files(db, r.id)) for r in _cert_rows(db, cert_no)]


def _apply_cert(db: Session, cert: CalibrationCert, user: Any) -> None:
    """最新证书 → 器具 / 资源（状态、日期、停止原因、关闭计划）。"""
    if not cert.is_latest:
        return
    inst = db.get(MetrologyInstrument, cert.instrument_id)
    if inst is None or inst.deleted:
        return
    inst.last_date = cert.issue_date
    if cert.valid_to is not None:
        inst.next_date = cert.valid_to
    else:
        inst.next_date = calc_next_date(cert.issue_date, inst.cycle_months, inst.cycle_days, fallback=cert.issue_date)
    inst.last_cert_no = cert.cert_no
    inst.agency_id = cert.agency_id or inst.agency_id
    inst.agency_name = cert.agency_name or inst.agency_name
    if cert.conclusion == "qualified":
        if cert.valid_to is not None and cert.valid_to < date.today():
            inst.status = "stopped"
            inst.stop_reason = f"证书有效期已过（至 {cert.valid_to}），不予恢复合格"
        else:
            inst.status = "qualified"
            inst.stop_reason = ""
    elif cert.conclusion == "limited":
        inst.status = "limited"
        inst.stop_reason = ""
    else:
        inst.status = "stopped"
        inst.stop_reason = f"检定/校准不合格（证书 {cert.cert_no}）"
    # 关闭该器具在签发日之前未完成的计划
    for plan in db.scalars(
        select(CalibrationPlan).where(
            CalibrationPlan.instrument_id == inst.id,
            CalibrationPlan.deleted == 0,
            CalibrationPlan.status.in_(("pending", "arranged", "overdue")),
            CalibrationPlan.plan_date <= cert.issue_date,
        )
    ).all():
        plan.status = "done"
        plan.done_date = cert.issue_date
        plan.done_by = _operator_name(user)
        plan.cert_id = cert.id
        plan.cert_no = cert.cert_no
    registry.bump_metrology(
        db,
        inst.resource_id,
        metrology_status=inst.status,
        last_date=inst.last_date,
        next_date=inst.next_date,
    )
    registry.add_event(
        db,
        resource_id=inst.resource_id,
        event_type="calibration",
        ref_type="calibration_cert",
        ref_id=cert.id,
        ref_no=cert.cert_no,
        summary=f"证书归档 V{cert.cert_version}：{cert.conclusion}",
        operator_id=getattr(user, "id", None),
        operator_name=_operator_name(user),
    )
    bump(db, inst)


def upload_cert_file(db: Session, cert: CalibrationCert, file: Any, user: Any) -> Any:
    from app.common import upload_policy

    for old in _cert_files(db, cert.id):
        att.soft_delete(db, old, user=user, module="asset", resource="Attachment")
    # 0.58.0：白名单/大小走全站上传设置中心（metrology_cert 模块，域内上限 pdf/png/jpg/jpeg/webp ≤30MB）
    _p = upload_policy.resolve(db, "metrology_cert")
    row = att.save_upload(
        db,
        file,
        domain=att.DOMAIN_METROLOGY,
        allowed_ext=_p.allowed_ext,
        uploader=getattr(user, "id", None),
        max_bytes=_p.max_mb * 1024 * 1024,
        owner_type="metrology_cert",
        owner_id=cert.id,
        category="certificate",
    )
    cert.uploaded_by = _operator_name(user)
    bump(db, cert)
    return row


def cert_file_attachment(db: Session, cert: CalibrationCert) -> Any | None:
    rows = _cert_files(db, cert.id)
    return rows[0] if rows else None


def legacy_cert_path_valid(cert: CalibrationCert) -> str:
    """旧证书文件路径的安全校验：必须是相对路径、不含 `..`。"""
    path = (cert.legacy_file_path or "").strip()
    if not path or path.startswith(("/", "\\")) or ".." in path.replace("\\", "/").split("/"):
        return ""
    return path


def import_legacy_cert_file(db: Session, cert: CalibrationCert, user: Any) -> dict:
    """把 `legacy_file_path` 指向的旧证书文件登记成统一附件（B5）。

    口径：

    - **读字节 → 校验 → `att.create`**（`create` 只接受 bytes，存储名固定 uuid4hex），
      所以磁盘上会多一份拷贝；**原文件不删**（保留原始件，`legacy_file_path` 继续作审计线索）；
    - 路径必须落在 `settings.upload_dir` 内（相对路径、不含 `..`，由 `legacy_cert_path_valid` 把关）；
    - 扩展名白名单 + 内容魔数与上传同一口径（`att.ensure_ext` / `att.verify_content`）；
    - 已有附件时**幂等跳过**（返回 `{"skipped": "exists"}`），不覆盖人工上传的件。

    Raises:
        BizException: 97012 没有旧版文件 / 文件不存在 / 超限。
    """
    rel = legacy_cert_path_valid(cert)
    if not rel:
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "该证书没有旧版文件")
    if cert_file_attachment(db, cert) is not None:
        return {"skipped": "exists"}
    base = Path(settings.upload_dir).resolve()
    path = (base / rel).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise BizException(R.ASSET_MAINT_NOT_FOUND, "旧版证书文件不存在")
    # 0.58.0：与上传同一口径 —— 全站上传设置中心（metrology_cert 模块）
    from app.common import upload_policy

    _p = upload_policy.resolve(db, "metrology_cert")
    if path.stat().st_size > _p.max_mb * 1024 * 1024:
        raise BizException(R.ASSET_MAINT_REF_INVALID, f"旧版证书文件超过 {_p.max_mb}MB，请人工上传")
    data = path.read_bytes()
    file_name = att.clean_file_name(path.name)
    ext = att.ensure_ext(file_name, _p.allowed_ext)
    att.verify_content(ext, data)
    row = att.create(
        db,
        domain=att.DOMAIN_METROLOGY,
        data=data,
        file_name=file_name,
        content_type=mimetypes.guess_type(path.name)[0] or "",
        uploader=user,
        storage_dir="metrology",
        owner_type="metrology_cert",
        owner_id=cert.id,
        category="certificate",
        remark="旧版证书文件导入（B5）",
        ext=ext,
    )
    if not cert.uploaded_by:
        cert.uploaded_by = _operator_name(user)
    bump(db, cert)
    return {"id": row.id, "fileName": row.file_name, "size": row.size}


def import_all_legacy_cert_files(db: Session, user: Any, *, limit: int = 500) -> dict:
    """批量导入旧证书文件（**逐条 SAVEPOINT**，单条失败不回滚整批）。"""
    rows = db.scalars(
        select(CalibrationCert)
        .where(CalibrationCert.deleted == 0, CalibrationCert.legacy_file_path != "")
        .order_by(CalibrationCert.id)
        .limit(limit)
    ).all()
    result: dict[str, Any] = {"scanned": len(rows), "imported": 0, "skipped": 0, "failed": []}
    for cert in rows:
        if cert_file_attachment(db, cert) is not None:
            result["skipped"] += 1
            continue
        try:
            with db.begin_nested():
                import_legacy_cert_file(db, cert, user)
            result["imported"] += 1
        except BizException as exc:
            result["failed"].append({"id": cert.id, "certNo": cert.cert_no, "reason": str(exc.message or exc)})
    return result


_OCR_DATE = r"(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})"
_OCR_PATTERNS = {
    "cert_no": re.compile(
        r"(?:证书编号|证书号|Certificate\s*No\.?|Cert\.?\s*No\.?)\s*[:：]?\s*([A-Za-z0-9\-/（）()]{4,64})",
        re.I,
    ),
    "issue_date": re.compile(
        r"(?:签发日期|检定日期|校准日期|Date\s*of\s*Issue)\s*[:：]?\s*" + _OCR_DATE,
        re.I,
    ),
    "valid_to": re.compile(
        r"(?:有效期至|有效期|Valid\s*to|Valid\s*Until)\s*[:：]?\s*" + _OCR_DATE,
        re.I,
    ),
    "institution": re.compile(r"([一-龥]{2,40}(?:计量院|计量所|检测院|检测中心|研究院|实验室|中心))"),
}


def _norm_date(raw: str) -> str:
    return raw.replace("/", "-").replace(".", "-")


def ocr_pdf(file: Any) -> dict:
    """PDF 文本层 OCR 草稿（不落库）。图片不做 OCR。"""
    name = (getattr(file, "filename", "") or "").lower()
    if not name.endswith(".pdf"):
        return {"empty": True, "reason": "仅支持 PDF 文本层识别；图片请手工录入"}
    blob = file.file.read(CERT_FILE_MAX_MB * 1024 * 1024 + 1)
    if len(blob) > CERT_FILE_MAX_MB * 1024 * 1024:
        raise BizException(R.GENERIC_PARAM, f"文件不能超过 {CERT_FILE_MAX_MB}MB")
    try:
        from pypdf import PdfReader

        reader = PdfReader(BytesIO(blob))
        text = "\n".join((page.extract_text() or "") for page in reader.pages[:5])
    except Exception:  # noqa: BLE001 —— 加密 / 损坏 PDF 一律按「无文本层」降级
        return {"empty": True, "reason": "PDF 无法解析或已加密"}
    text = (text or "").strip()
    if len(text) < 20:
        return {"empty": True, "reason": "PDF 没有可抽取的文本层（可能是扫描件），请手工录入"}
    draft: dict[str, Any] = {"empty": False, "textLength": len(text), "textPreview": text[:800]}
    for key, pattern in _OCR_PATTERNS.items():
        match = pattern.search(text)
        if not match:
            continue
        value = match.group(1).strip()
        draft[key] = _norm_date(value) if key in ("issue_date", "valid_to") else value
    if "不合格" in text:
        draft["conclusion"] = "unqualified"
    elif "准用" in text or "限用" in text:
        draft["conclusion"] = "limited"
    elif "合格" in text:
        draft["conclusion"] = "qualified"
    if "检定" in text:
        draft["cert_type"] = "verify"
    elif "校准" in text:
        draft["cert_type"] = "calibrate"
    draft["fileHash"] = hashlib.sha256(blob).hexdigest()
    return draft


# ---------------- 预警 / 汇总 ----------------


def _alert_rows(db: Session, threshold: int = DUE_SOON_DAYS) -> list[dict]:
    today = date.today()
    stmt = (
        select(MetrologyInstrument, Resource)
        .outerjoin(Resource, Resource.id == MetrologyInstrument.resource_id)
        .where(
            MetrologyInstrument.deleted == 0,
            MetrologyInstrument.next_date.is_not(None),
            MetrologyInstrument.status.in_(("qualified", "limited")),
            or_(Resource.id.is_(None), (Resource.deleted == 0) & (Resource.status != "scrapped")),
        )
        .order_by(MetrologyInstrument.next_date.asc())
    )
    rows: list[dict] = []
    for inst, res in db.execute(stmt).all():
        days = (inst.next_date - today).days
        if days > threshold:
            continue
        if days < 0:
            level = "critical"
        elif days <= 7:
            level = "high"
        else:
            level = "warn"
        rows.append(
            {
                "id": inst.id,
                "instrumentNo": inst.instrument_no,
                "instrumentName": inst.instrument_name or "",
                "resourceCode": inst.resource_code or registry.resource_code_of(res),
                "nextDate": _d(inst.next_date),
                "days": days,
                "level": level,
                "mandatory": bool(inst.mandatory),
                "strongCategory": inst.strong_category or "",
                "status": inst.status,
                "statusText": METROLOGY_STATUS_CN.get(inst.status or "", inst.status or ""),
                "deptName": inst.dept_name or (res.dept_name if res else "") or "",
                "custodianName": inst.custodian_name or (res.custodian_name if res else "") or "",
                "agencyName": inst.agency_name or "",
            }
        )
    return rows


def alerts(db: Session, threshold: int = DUE_SOON_DAYS) -> list[dict]:
    return _alert_rows(db, threshold)


def summary(db: Session, threshold: int = DUE_SOON_DAYS) -> dict:
    today = date.today()
    rows = db.scalars(
        select(MetrologyInstrument)
        .outerjoin(Resource, Resource.id == MetrologyInstrument.resource_id)
        .where(
            MetrologyInstrument.deleted == 0,
            or_(Resource.id.is_(None), (Resource.deleted == 0) & (Resource.status != "scrapped")),
        )
    ).all()
    counts = {"total": len(rows), "qualified": 0, "limited": 0, "stopped": 0, "pending": 0}
    overdue = near = mandatory = strong_overdue = 0
    for inst in rows:
        if inst.status in counts:
            counts[inst.status] += 1
        if inst.mandatory:
            mandatory += 1
        if inst.next_date and inst.status in ("qualified", "limited"):
            days = (inst.next_date - today).days
            if days < 0:
                overdue += 1
                if inst.mandatory:
                    strong_overdue += 1
            elif days <= threshold:
                near += 1
    return {
        **counts,
        "mandatory": mandatory,
        "overdue": overdue,
        "near": near,
        "strongOverdue": strong_overdue,
        "nearDays": threshold,
    }


def _dedupe(key: str) -> bool:
    """Redis 日去重：不可用时**不去重、照常发**（通知可重复但不阻断业务）。"""
    try:
        return bool(get_redis().set(f"asset:metrology:alert:{key}", "1", nx=True, ex=86400))
    except Exception:  # noqa: BLE001
        return True


def send_alerts(
    db: Session,
    *,
    threshold: int = DUE_SOON_DAYS,
    ids: list[int] | None = None,
    force: bool = False,
    user: Any,
) -> dict:
    rows = _alert_rows(db, threshold)
    wanted = set(ids or [])
    if wanted:
        rows = [r for r in rows if r["id"] in wanted]
    today = date.today().isoformat()
    sent = 0
    skipped = 0
    fallback = users_with_perm(db, "asset:metrologyInstrument:list")
    for row in rows:
        inst = db.get(MetrologyInstrument, row["id"])
        targets = [inst.custodian_id] if inst is not None and inst.custodian_id else []
        targets = targets or fallback
        if not targets:
            skipped += 1
            continue
        key = f"{row['id']}:{today}"
        if not force and not _dedupe(key):
            skipped += 1
            continue
        title_prefix = "强检器具到期" if row["mandatory"] else "计量器具临期"
        notify(
            db,
            targets,
            f"{title_prefix} {row['instrumentNo']}",
            f"{row['instrumentName']} 下次到期 {row['nextDate']}（剩余 {row['days']} 天）",
            biz_type="metrology_instrument",
            biz_id=row["id"],
            link=f"/asset/metrology/instruments?id={row['id']}",
            create_by=getattr(user, "id", None),
        )
        sent += len(set(targets))
    return {"selected": len(rows), "messages": sent, "skipped": skipped}


# ---------------- 自动停用 ----------------


def _active_exemption(db: Session, instrument_id: int, today: date) -> bool:
    row = db.scalar(
        select(CalibrationExemption.id).where(
            CalibrationExemption.instrument_id == instrument_id,
            CalibrationExemption.deleted == 0,
            CalibrationExemption.status == "active",
            or_(CalibrationExemption.valid_to.is_(None), CalibrationExemption.valid_to >= today),
        )
    )
    return row is not None


def enforce_stop(db: Session, *, today: date | None = None, operator_name: str = "system") -> dict:
    day = today or date.today()
    scanned = stopped = exempted = 0
    detail: list[dict] = []
    stmt = (
        select(MetrologyInstrument, Resource)
        .outerjoin(Resource, Resource.id == MetrologyInstrument.resource_id)
        .where(
            MetrologyInstrument.deleted == 0,
            MetrologyInstrument.status.in_(("qualified", "limited")),
            MetrologyInstrument.next_date.is_not(None),
            MetrologyInstrument.next_date < day,
            MetrologyInstrument.category != "check",
            MetrologyInstrument.trace_type != EXEMPT_TRACE,
            or_(Resource.id.is_(None), (Resource.deleted == 0) & (Resource.status != "scrapped")),
        )
    )
    for inst, res in db.execute(stmt).all():
        scanned += 1
        if res is not None and res.status in registry.STOP_EXEMPT_RESOURCE_STATUSES:
            exempted += 1
            continue
        if _active_exemption(db, inst.id, day):
            exempted += 1
            continue
        before = inst.status
        inst.status = "stopped"
        inst.stop_reason = f"校准有效期届满（至 {inst.next_date}）自动降级停用"
        registry.bump_metrology(db, inst.resource_id, metrology_status="stopped", next_date=inst.next_date)
        registry.add_event(
            db,
            resource_id=inst.resource_id,
            event_type="metrology",
            ref_type="metrology_instrument",
            ref_id=inst.id,
            ref_no=inst.instrument_no,
            summary=f"超期自动停用：{before} → stopped",
            operator_name=operator_name,
        )
        audit(
            db,
            user_id=None,
            module="asset",
            action="asset_metrology_auto_stop",
            biz_type="metrology_instrument",
            biz_id=inst.id,
            detail={"instrumentNo": inst.instrument_no, "before": before, "nextDate": _d(inst.next_date)},
        )
        stopped += 1
        detail.append(
            {
                "id": inst.id,
                "instrumentNo": inst.instrument_no,
                "instrumentName": inst.instrument_name,
                "nextDate": _d(inst.next_date),
                "beforeStatus": before,
            }
        )
    return {
        "scanned": scanned,
        "stopped": stopped,
        "exempted": exempted,
        "detail": detail,
        "runAt": datetime.now().isoformat(),
    }


def mark_plans_overdue(db: Session, *, today: date | None = None) -> int:
    day = today or date.today()
    rows = db.scalars(
        select(CalibrationPlan).where(
            CalibrationPlan.deleted == 0,
            CalibrationPlan.status.in_(("pending", "arranged")),
            CalibrationPlan.plan_date < day,
        )
    ).all()
    for row in rows:
        row.status = "overdue"
    return len(rows)


def run_daily(db: Session, *, today: date | None = None) -> dict:
    day = today or date.today()
    overdue = mark_plans_overdue(db, today=day)
    result = enforce_stop(db, today=day)
    return {"date": day.isoformat(), "plansOverdue": overdue, **result}


# ---------------- 豁免单 ----------------


def list_exemptions(db: Session, *, active_only: bool = True) -> list[dict]:
    stmt = select(CalibrationExemption).where(CalibrationExemption.deleted == 0)
    if active_only:
        stmt = stmt.where(CalibrationExemption.status == "active")
    return [exemption_out(r) for r in db.scalars(stmt.order_by(CalibrationExemption.id.desc())).all()]


def create_exemption(db: Session, data: dict, user: Any) -> CalibrationExemption:
    instrument_id = _pick(data, "instrument_id")
    if not instrument_id:
        raise BizException(R.METROLOGY_EXEMPTION_INVALID, "请选择器具")
    inst = db.get(MetrologyInstrument, int(instrument_id))
    if inst is None or inst.deleted:
        raise BizException(R.METROLOGY_EXEMPTION_INVALID, "器具不存在")
    reason = (_pick(data, "reason", "") or "").strip()
    if not reason:
        raise BizException(R.METROLOGY_EXEMPTION_INVALID, "豁免理由必填")
    valid_to = _pick(data, "valid_to") or (date.today() + timedelta(days=30))
    row = CalibrationExemption(
        exemption_no=next_unique_no(db, "calibration_exemption", CalibrationExemption, "exemption_no"),
        instrument_id=inst.id,
        resource_id=inst.resource_id,
        reason=reason,
        valid_from=_pick(data, "valid_from") or date.today(),
        valid_to=valid_to,
        approved_by=_operator_name(user),
        status="active",
        remark=(_pick(data, "remark") or ""),
        create_by=getattr(user, "id", None),
    )
    db.add(row)
    db.flush()
    return row


def cancel_exemption(db: Session, row: CalibrationExemption, user: Any) -> CalibrationExemption:
    if row.status != "active":
        raise BizException(R.METROLOGY_EXEMPTION_INVALID, "豁免单已作废")
    row.status = "cancelled"
    bump(db, row)
    return row


# ---------------- 选项 ----------------


def resource_options(db: Session, q: str, limit: int = 20) -> dict:
    stmt = select(Resource).where(Resource.deleted == 0, Resource.status != "scrapped")
    kw = (q or "").strip()
    if kw:
        stmt = stmt.where(
            or_(Resource.name.like(f"%{kw}%"), Resource.legacy_code.like(f"%{kw}%"), Resource.code.like(f"%{kw}%"))
        )
    rows = db.scalars(stmt.order_by(Resource.name.asc()).limit(limit)).all()
    return {
        "items": [
            {
                "code": registry.resource_code_of(r),
                "name": r.name,
                "objectType": r.object_type,
                "deptName": r.dept_name or "",
                "status": r.status,
            }
            for r in rows
            if registry.resource_code_of(r)
        ]
    }


def instrument_options(db: Session, q: str, limit: int = 20) -> dict:
    stmt = select(MetrologyInstrument).where(MetrologyInstrument.deleted == 0)
    kw = (q or "").strip()
    if kw:
        stmt = stmt.where(
            or_(MetrologyInstrument.instrument_no.like(f"%{kw}%"), MetrologyInstrument.instrument_name.like(f"%{kw}%"))
        )
    rows = db.scalars(stmt.order_by(MetrologyInstrument.instrument_no.asc()).limit(limit)).all()
    return {
        "items": [
            {
                "id": r.id,
                "code": r.instrument_no,
                "name": r.instrument_name,
                "resourceCode": r.resource_code or "",
                "status": r.status,
                "statusText": METROLOGY_STATUS_CN.get(r.status or "", r.status or ""),
            }
            for r in rows
        ]
    }


def agency_options(db: Session, q: str, limit: int = 20) -> dict:
    stmt = select(MetrologyAgency).where(MetrologyAgency.deleted == 0)
    kw = (q or "").strip()
    if kw:
        stmt = stmt.where(or_(MetrologyAgency.code.like(f"%{kw}%"), MetrologyAgency.name.like(f"%{kw}%")))
    rows = db.scalars(stmt.order_by(MetrologyAgency.name.asc()).limit(limit)).all()
    return {
        "items": [
            {
                "code": r.code,
                "name": r.name,
                "type": r.type,
                "qualValidTo": _d(r.qual_valid_to),
                "status": r.status,
                "usable": bool(r.status == "active" and (r.qual_valid_to is None or r.qual_valid_to >= date.today())),
            }
            for r in rows
        ]
    }


def strong_standard_options(db: Session) -> dict:
    rows = db.scalars(
        select(StrongInspectStandard).where(
            StrongInspectStandard.deleted == 0, StrongInspectStandard.status == "enabled"
        )
    ).all()
    return {"items": [strong_standard_out(r) for r in rows]}


# ==================== B1b：期间核查 / 不确定度 / 标准物质 / 溯源链 ====================

CHECK_RESULT_CN = {"pass": "合格", "deviate": "偏离", "fail": "不合格"}
CHECK_STATUS_CN = {"pending": "待处理", "processing": "处理中", "closed": "已闭环"}
DIST_CN = {"normal": "正态", "rect": "矩形", "triangular": "三角形", "u_shape": "U 形", "other": "其他"}
UNC_STATUS_CN = {"draft": "草稿", "reviewing": "审核中", "effective": "已生效", "void": "已作废"}
CRM_STATUS_CN = {"active": "正常", "expired": "已过期", "disabled": "停用"}
CRM_REVIEW_CN = {"pending": "待复核", "approved": "已通过", "rejected": "已驳回"}
TRACE_TYPE_CN = {"instrument": "器具", "org": "校准机构", "std": "社会公用标准", "national": "国家基准"}

TRACE_LEVEL = {"instrument": 1, "org": 2, "std": 3, "national": 4}

CHECK_TEMPLATE_FIELDS = (
    Field("template_no", "模板编号", max_len=32),
    Field("name", "模板名称", required=True, max_len=128),
    Field(
        "instrument_type",
        "器具类型",
        kind="select",
        options={"verify": "检定", "calibrate": "校准", "check": "验证", "general": "通用"},
    ),
    Field("apply_scope", "适用范围", max_len=128),
    Field("method", "核查方法", kind="textarea"),
    Field("env_requirement", "环境要求", max_len=255),
    Field("criteria", "判定依据", kind="textarea"),
    Field("cycle_months", "建议周期(月)", kind="int"),
    Field("sdr", "SDR", kind="number"),
    Field("tpl_version", "模板版本", kind="int"),
    Field("remark", "备注", max_len=500),
)

CHECK_RECORD_FIELDS = (
    Field("check_no", "核查单号", max_len=32),
    Field("instrument_no", "器具", kind="ref_select", ref="metrology_instrument", required=True, max_len=32),
    Field("template_no", "核查模板", kind="ref_select", ref="check_template", max_len=32),
    Field("check_date", "核查日期", kind="date"),
    Field("next_date", "下次核查日期", kind="date"),
    Field(
        "trigger_type",
        "触发来源",
        kind="select",
        options={
            "manual": "手工",
            "maint_done": "维修完成",
            "location": "移位",
            "modify": "改装",
            "env_limit": "环境超限",
        },
    ),
    Field("env_temp", "环境温度", kind="number"),
    Field("env_humidity", "环境湿度", kind="number"),
    Field("env_pressure", "气压/其他", max_len=64),
    Field("measured_json", "逐项实测", kind="textarea"),
    Field("param_name", "参数名", max_len=64),
    Field("measured_value", "实测值", kind="number"),
    Field("reference_value", "参考值", kind="number"),
    Field("sdr", "SDR", kind="number"),
    Field("judge_mode", "判定方式", kind="select", options={"auto": "自动", "manual": "人工"}),
    Field("result", "结论", kind="select", options=CHECK_RESULT_CN),
    Field("conclusion", "说明", max_len=255),
    Field("deviation_desc", "偏差描述", kind="textarea"),
    Field("deviation_action", "偏差处置", kind="textarea"),
    Field("handler", "处理人", max_len=64),
    Field("remark", "备注", max_len=500),
)

CRM_BATCH_FIELDS = (
    Field("batch_no", "批次号", required=True, max_len=64),
    Field("material_name", "标准物质", required=True, max_len=128),
    Field("level", "等级", max_len=32),
    Field("certified_date", "定值日期", kind="date"),
    Field("expiry_date", "有效期至", kind="date"),
    Field("stock_qty", "库存", kind="number"),
    Field("initial_qty", "初始数量", kind="number"),
    Field("unit", "单位", max_len=16),
    Field("min_stock", "安全库存", kind="number"),
    Field("manufacturer", "研制/生产单位", max_len=128),
    Field("storage", "储存条件", max_len=128),
    Field("cert_no", "证书号", max_len=128),
    Field("remark", "备注", max_len=255),
)

CRM_ISSUE_FIELDS = (
    Field("issue_no", "领用单号", max_len=32),
    Field("batch_no", "批次", kind="ref_select", ref="crm_batch", required=True, max_len=64),
    Field("qty", "领用数量", kind="number", required=True),
    Field("unit", "单位", max_len=16),
    Field("purpose", "用途", max_len=255),
    Field("used_by", "领用人", max_len=64),
    Field("issue_date", "领用日期", kind="date"),
    Field("remark", "备注", max_len=255),
)

STRONG_STANDARD_FIELDS = (
    Field("category_code", "类别码", required=True, max_len=32),
    Field("category_name", "类别名称", required=True, max_len=64),
    Field("examples", "典型器具", max_len=256),
    Field("cycle_months", "法定周期(月)", kind="int"),
    Field("legal_org", "法定机构", max_len=128),
    Field("legal_org_code", "机构授权码", max_len=64),
    Field("basis", "法规依据", max_len=256),
    Field("remark", "备注", max_len=500),
)


def check_template_out(row: CheckTemplate) -> dict:
    return out_base(
        row,
        CHECK_TEMPLATE_FLOW,
        {
            "templateNo": row.template_no,
            "name": row.name or "",
            "instrumentType": row.instrument_type or "",
            "applyScope": row.apply_scope or "",
            "method": row.method or "",
            "envRequirement": row.env_requirement or "",
            "criteria": row.criteria or "",
            "cycleMonths": int(row.cycle_months or 0),
            "sdr": _n(row.sdr),
            "tplVersion": int(row.tpl_version or 1),
            "remark": row.remark or "",
        },
    )


def check_record_out(row: CheckRecord) -> dict:
    return out_base(
        row,
        CHECK_RECORD_FLOW,
        {
            "checkNo": row.check_no,
            "instrumentId": row.instrument_id,
            "instrumentNo": row.instrument_no or "",
            "instrumentName": row.instrument_name or "",
            "templateId": row.template_id,
            "templateName": row.template_name or "",
            "method": row.method or "",
            "checkDate": _d(row.check_date),
            "nextDate": _d(row.next_date),
            "triggerType": row.trigger_type or "",
            "envTemp": _n(row.env_temp),
            "envHumidity": _n(row.env_humidity),
            "envPressure": row.env_pressure or "",
            "measuredJson": row.measured_json or "",
            "paramName": row.param_name or "",
            "measuredValue": _n(row.measured_value),
            "referenceValue": _n(row.reference_value),
            "sdr": _n(row.sdr),
            "deviationRatio": _n(row.deviation_ratio),
            "judgeMode": row.judge_mode or "",
            "autoConclusion": row.auto_conclusion or "",
            "result": row.result or "",
            "resultText": CHECK_RESULT_CN.get(row.result or "", row.result or ""),
            "conclusion": row.conclusion or "",
            "deviationDesc": row.deviation_desc or "",
            "deviationAction": row.deviation_action or "",
            "deviationStatus": row.deviation_status or "",
            "handler": row.handler or "",
            "closeDate": _d(row.close_date),
            "remark": row.remark or "",
        },
    )


def uncertainty_component_out(row: UncertaintyComponent) -> dict:
    return {
        "id": row.id,
        "recordId": row.record_id,
        "sortNo": int(row.sort_no or 0),
        "name": row.name or "",
        "source": row.source or "",
        "type": row.type or "B",
        "distribution": row.distribution or "rect",
        "distributionText": DIST_CN.get(row.distribution or "", row.distribution or ""),
        "compValue": _n(row.comp_value),
        "divisor": _n(row.divisor),
        "sensitivity": _n(row.sensitivity),
        "stdU": _n(row.std_u),
        "freedom": _n(row.freedom),
        "contribution": _n(row.contribution),
        "remark": row.remark or "",
    }


def uncertainty_out(row: UncertaintyRecord, *, components: list[UncertaintyComponent] | None = None) -> dict:
    return out_base(
        row,
        UNCERTAINTY_FLOW,
        {
            "recordNo": row.record_no,
            "instrumentId": row.instrument_id,
            "instrumentNo": row.instrument_no or "",
            "instrumentName": row.instrument_name or "",
            "parameter": row.parameter or "",
            "method": row.method or "",
            "measureRange": row.measure_range or "",
            "measuredValue": row.measured_value or "",
            "unit": row.unit or "",
            "templateName": row.template_name or "",
            "uc": _n(row.uc),
            "expandedU": _n(row.expanded_u),
            "coverageFactor": _n(row.coverage_factor),
            "confidence": row.confidence or "",
            "relativeU": _n(row.relative_u),
            "evalDate": _d(row.eval_date),
            "evaluator": row.evaluator or "",
            "reviewer": row.reviewer or "",
            "components": [uncertainty_component_out(c) for c in (components or [])],
            "remark": row.remark or "",
        },
    )


def crm_batch_out(row: CrmBatch) -> dict:
    days = (row.expiry_date - date.today()).days if row.expiry_date else None
    if row.status == "disabled":
        level = "disabled"
    elif days is None:
        level = "normal"
    elif days < 0:
        level = "expired"
    elif days <= 7:
        level = "critical"
    elif days <= 30:
        level = "warn"
    elif days <= 90:
        level = "notice"
    else:
        level = "normal"
    stock = float(row.stock_qty or 0)
    min_stock = float(row.min_stock or 0)
    return out_base(
        row,
        CRM_BATCH_FLOW,
        {
            "batchNo": row.batch_no,
            "materialName": row.material_name or "",
            "level": row.level or "",
            "certifiedDate": _d(row.certified_date),
            "expiryDate": _d(row.expiry_date),
            "days": days,
            "expiryLevel": level,
            "stockQty": stock,
            "initialQty": _n(row.initial_qty),
            "unit": row.unit or "",
            "minStock": min_stock,
            "lowStock": min_stock > 0 and stock <= min_stock,
            "manufacturer": row.manufacturer or "",
            "storage": row.storage or "",
            "certNo": row.cert_no or "",
            "remark": row.remark or "",
        },
    )


def crm_issue_out(row: CrmIssue) -> dict:
    return out_base(
        row,
        CRM_ISSUE_FLOW,
        {
            "issueNo": row.issue_no,
            "batchId": row.batch_id,
            "batchNo": row.batch_no or "",
            "materialName": row.material_name or "",
            "qty": _n(row.qty),
            "unit": row.unit or "",
            "purpose": row.purpose or "",
            "usedBy": row.used_by or "",
            "issueDate": _d(row.issue_date),
            "reviewStatus": row.status or "",
            "reviewStatusText": CRM_REVIEW_CN.get(row.status or "", row.status or ""),
            "reviewer": row.reviewer or "",
            "reviewAt": _d(row.review_at),
            "reviewRemark": row.review_remark or "",
            "stockBefore": _n(row.stock_before),
            "stockAfter": _n(row.stock_after),
            "remark": row.remark or "",
            "status": row.status,
            "statusText": CRM_REVIEW_CN.get(row.status or "", row.status or ""),
        },
    )


def trace_node_out(row: TraceNode) -> dict:
    return {
        "id": row.id,
        "nodeType": row.node_type,
        "nodeTypeText": TRACE_TYPE_CN.get(row.node_type or "", row.node_type or ""),
        "level": TRACE_LEVEL.get(row.node_type or "", 0),
        "resourceId": row.resource_id,
        "code": row.code or "",
        "name": row.name or "",
        "orgType": row.org_type or "",
        "cnasNo": row.cnas_no or "",
        "scope": row.scope or "",
        "address": row.address or "",
        "contact": row.contact or "",
        "certNo": row.cert_no or "",
        "validFrom": _d(row.valid_from),
        "validTo": _d(row.valid_to),
        "enabled": bool(row.enabled),
        "remark": row.remark or "",
        "createTime": row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
    }


def trace_edge_out(row: TraceEdge) -> dict:
    return {
        "id": row.id,
        "fromNodeId": row.from_node_id,
        "toNodeId": row.to_node_id,
        "certNo": row.cert_no or "",
        "calDate": _d(row.cal_date),
        "validTo": _d(row.valid_to),
        "measureRange": row.measure_range or "",
        "uncertainty": row.uncertainty or "",
        "primaryEdge": bool(row.primary_edge),
        "remark": row.remark or "",
    }


# ---------------- 期间核查：模板 / 记录 ----------------


def _resolve_template(db: Session, template_no: str) -> CheckTemplate:
    row = db.scalar(
        select(CheckTemplate).where(
            CheckTemplate.template_no == (template_no or "").strip(),
            CheckTemplate.deleted == 0,
        )
    )
    if row is None:
        raise BizException(R.ASSET_MAINT_REF_INVALID, f"核查模板「{template_no}」不存在")
    return row


def create_check_template(db: Session, data: dict, user: Any) -> CheckTemplate:
    values = _validate(db, CHECK_TEMPLATE_FIELDS, data)
    no = _doc_no(db, values, "template_no", "check_template", CheckTemplate, label="模板编号")
    row = CheckTemplate(template_no=no, status="enabled", tpl_version=values.get("tpl_version") or 1)
    apply_values(row, values, user, is_new=True)
    if not row.cycle_months:
        row.cycle_months = 6
    db.add(row)
    db.flush()
    return row


def update_check_template(db: Session, row: CheckTemplate, data: dict, user: Any) -> None:
    values = _validate(db, CHECK_TEMPLATE_FIELDS, data, partial=True)
    values.pop("template_no", None)
    apply_values(row, values, user)
    bump(db, row)


def guard_check_template_delete(db: Session, row: CheckTemplate) -> None:
    used = db.scalar(
        select(CheckRecord.id).where(CheckRecord.template_id == row.id, CheckRecord.deleted == 0)
    )
    if used:
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "模板已被核查记录引用，不能删除；请改为停用")


def _judge_check(values: dict, row: CheckRecord) -> None:
    """按 `|实测 - 参考| / SDR` 自动判定。"""
    if row.judge_mode != "auto":
        return
    if row.measured_value is None or row.reference_value is None or not row.sdr or float(row.sdr) <= 0:
        raise BizException(R.METROLOGY_CHECK_INVALID, "自动判定需要实测值、参考值与大于 0 的 SDR")
    ratio = abs(float(row.measured_value) - float(row.reference_value)) / float(row.sdr)
    row.deviation_ratio = ratio
    if ratio <= 0.8:
        row.auto_conclusion = "pass"
        row.result = "pass"
    elif ratio <= 1.0:
        row.auto_conclusion = "suspect"
        row.result = "deviate"
    else:
        row.auto_conclusion = "fail"
        row.result = "fail"


def _fill_check_source(db: Session, row: CheckRecord, instrument_no: str, template_no: str) -> None:
    inst = _resolve_instrument(db, instrument_no)
    row.instrument_id = inst.id
    row.instrument_no = inst.instrument_no
    row.resource_id = inst.resource_id
    row.instrument_name = inst.instrument_name
    if template_no:
        tpl = _resolve_template(db, template_no)
        row.template_id = tpl.id
        row.template_name = tpl.name
        if not row.method:
            row.method = tpl.method or ""
        if row.sdr is None:
            row.sdr = tpl.sdr
        if not row.next_date and row.check_date and tpl.cycle_months:
            row.next_date = add_months(row.check_date, int(tpl.cycle_months))


def create_check_record(db: Session, data: dict, user: Any) -> CheckRecord:
    values = _validate(db, CHECK_RECORD_FIELDS, data)
    instrument_no = (values.pop("instrument_no", "") or "").strip()
    template_no = (values.pop("template_no", "") or "").strip()
    check_no = _doc_no(db, values, "check_no", "check_record", CheckRecord, label="核查单号")
    row = CheckRecord(
        check_no=check_no,
        instrument_id=0,
        status="pending",
        result=values.get("result") or "pass",
        judge_mode=values.get("judge_mode") or "manual",
        trigger_type=values.get("trigger_type") or "manual",
    )
    apply_values(row, values, user, is_new=True)
    _fill_check_source(db, row, instrument_no, template_no)
    _judge_check(values, row)
    if row.result != "pass":
        row.deviation_status = row.deviation_status or "open"
        row.status = "processing"
    else:
        row.deviation_status = "none"
        row.status = "pending"
    if not row.check_date:
        row.check_date = date.today()
    db.add(row)
    db.flush()
    return row


def update_check_record(db: Session, row: CheckRecord, data: dict, user: Any) -> None:
    values = _validate(db, CHECK_RECORD_FIELDS, data, partial=True)
    values.pop("check_no", None)
    instrument_no = (values.pop("instrument_no", "") or "").strip()
    template_no = (values.pop("template_no", "") or "").strip()
    apply_values(row, values, user)
    if instrument_no or template_no:
        _fill_check_source(db, row, instrument_no or row.instrument_no, template_no)
    if any(k in values for k in ("measured_value", "reference_value", "sdr", "judge_mode")):
        _judge_check(values, row)
    if row.result == "pass":
        row.deviation_status = "none"
    elif row.deviation_status in ("", "none"):
        row.deviation_status = "open"
        if row.status == "pending":
            row.status = "processing"
    bump(db, row)


def close_check_record(
    db: Session,
    row: CheckRecord,
    *,
    action: str,
    handler: str,
    conclusion: str,
    user: Any,
) -> CheckRecord:
    if row.status == "closed":
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "核查记录已闭环")
    if row.result != "pass" and not (action or "").strip():
        raise BizException(R.METROLOGY_CHECK_INVALID, "存在偏差时必须填写处置措施")
    row.deviation_action = action or row.deviation_action
    row.deviation_status = "closed"
    row.handler = handler or row.handler or _operator_name(user)
    row.conclusion = conclusion or row.conclusion
    row.close_date = date.today()
    row.status = "closed"
    bump(db, row)
    return row


def guard_check_record_delete(db: Session, row: CheckRecord) -> None:
    if row.deviation_status in ("open", "doing"):
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "偏差未闭环，不能删除；请先处理并闭环")


# ---------------- 标准物质：批次 / 领用 ----------------


def _resolve_crm_batch(db: Session, batch_no: str) -> CrmBatch:
    row = db.scalar(
        select(CrmBatch).where(CrmBatch.batch_no == (batch_no or "").strip(), CrmBatch.deleted == 0)
    )
    if row is None:
        raise BizException(R.METROLOGY_CRM_INVALID, f"标准物质批次「{batch_no}」不存在")
    return row


def _validate_crm_dates(certified: date | None, expiry: date | None) -> None:
    if certified and expiry and expiry < certified:
        raise BizException(R.METROLOGY_CRM_INVALID, "有效期不能早于定值日期")


def create_crm_batch(db: Session, data: dict, user: Any) -> CrmBatch:
    values = _validate(db, CRM_BATCH_FIELDS, data)
    assert_unique(db, CrmBatch, "batch_no", values["batch_no"], code=R.ASSET_MAINT_DUPLICATE, label="批次号")
    _validate_crm_dates(values.get("certified_date"), values.get("expiry_date"))
    stock = float(values.get("stock_qty") or 0)
    if stock < 0:
        raise BizException(R.METROLOGY_CRM_INVALID, "库存不能为负数")
    row = CrmBatch(batch_no=values["batch_no"], status="active", stock_qty=stock)
    apply_values(row, values, user, is_new=True)
    if not row.initial_qty:
        row.initial_qty = stock
    db.add(row)
    db.flush()
    return row


def update_crm_batch(db: Session, row: CrmBatch, data: dict, user: Any) -> None:
    values = _validate(db, CRM_BATCH_FIELDS, data, partial=True)
    if "batch_no" in values:
        assert_unique(
            db,
            CrmBatch,
            "batch_no",
            values["batch_no"],
            code=R.ASSET_MAINT_DUPLICATE,
            label="批次号",
            exclude_id=row.id,
        )
    _validate_crm_dates(values.get("certified_date", row.certified_date), values.get("expiry_date", row.expiry_date))
    apply_values(row, values, user)
    bump(db, row)


def guard_crm_batch_delete(db: Session, row: CrmBatch) -> None:
    if float(row.stock_qty or 0) > 0:
        raise BizException(R.METROLOGY_CRM_INVALID, "批次仍有库存，不能删除；请先领用或调整")
    pending = db.scalar(
        select(CrmIssue.id).where(
            CrmIssue.batch_id == row.id,
            CrmIssue.deleted == 0,
            CrmIssue.status == "pending",
        )
    )
    if pending:
        raise BizException(R.METROLOGY_CRM_INVALID, "批次存在待复核领用单，不能删除")


def create_crm_issue(db: Session, data: dict, user: Any) -> CrmIssue:
    values = _validate(db, CRM_ISSUE_FIELDS, data)
    batch_no = (values.pop("batch_no", "") or "").strip()
    batch = _resolve_crm_batch(db, batch_no)
    if batch.status != "active":
        raise BizException(R.METROLOGY_CRM_INVALID, "批次已过期或停用，不能领用")
    qty = float(values.get("qty") or 0)
    if qty <= 0:
        raise BizException(R.METROLOGY_CRM_INVALID, "领用数量必须大于 0")
    if qty > float(batch.stock_qty or 0):
        raise BizException(R.METROLOGY_CRM_INVALID, "领用数量超过库存")
    issue_no = _doc_no(db, values, "issue_no", "crm_issue", CrmIssue, label="领用单号")
    row = CrmIssue(
        issue_no=issue_no,
        batch_id=batch.id,
        batch_no=batch.batch_no,
        material_name=batch.material_name,
        qty=qty,
        unit=values.get("unit") or batch.unit,
        status="pending",
        issue_date=values.get("issue_date") or date.today(),
        stock_before=float(batch.stock_qty or 0),
    )
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_crm_issue(db: Session, row: CrmIssue, data: dict, user: Any) -> None:
    if row.status != "pending":
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "已复核的领用单不能修改")
    values = _validate(db, CRM_ISSUE_FIELDS, data, partial=True)
    values.pop("issue_no", None)
    batch_no = (values.pop("batch_no", "") or "").strip()
    if batch_no:
        batch = _resolve_crm_batch(db, batch_no)
        row.batch_id = batch.id
        row.batch_no = batch.batch_no
        row.material_name = batch.material_name
        row.stock_before = float(batch.stock_qty or 0)
    apply_values(row, values, user)
    if float(row.qty or 0) <= 0:
        raise BizException(R.METROLOGY_CRM_INVALID, "领用数量必须大于 0")
    bump(db, row)


def guard_crm_issue_delete(db: Session, row: CrmIssue) -> None:
    if row.status == "approved":
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "已通过的领用单不能删除（库存已扣减）")


def review_crm_issue(
    db: Session,
    row: CrmIssue,
    *,
    approve: bool,
    remark: str,
    reviewer: str,
) -> CrmIssue:
    if row.status != "pending":
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "领用单已复核")
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise BizException(R.METROLOGY_CRM_INVALID, "复核人不能为空")
    if row.used_by and reviewer == row.used_by:
        raise BizException(R.METROLOGY_CRM_INVALID, "复核人不能与领用人相同（ISO 17025 双人复核）")
    if not approve and not (remark or "").strip():
        raise BizException(R.METROLOGY_CRM_INVALID, "驳回必须填写原因")
    if approve:
        batch = db.get(CrmBatch, row.batch_id)
        if batch is None or batch.deleted:
            raise BizException(R.METROLOGY_CRM_INVALID, "批次不存在")
        if batch.status != "active":
            raise BizException(R.METROLOGY_CRM_INVALID, "批次已过期或停用")
        stock = float(batch.stock_qty or 0)
        if float(row.qty or 0) > stock:
            raise BizException(R.METROLOGY_CRM_INVALID, "库存不足，无法通过复核")
        row.stock_before = stock
        row.stock_after = stock - float(row.qty or 0)
        batch.stock_qty = row.stock_after
        row.status = "approved"
    else:
        row.status = "rejected"
    row.reviewer = reviewer
    row.review_at = date.today()
    row.review_remark = remark or ""
    bump(db, row)
    return row


def crm_summary(db: Session, *, warn_days: int = 90) -> dict:
    today = date.today()
    rows = db.scalars(select(CrmBatch).where(CrmBatch.deleted == 0)).all()
    total = len(rows)
    expiring = expired = disabled = 0
    for row in rows:
        if row.status == "disabled":
            disabled += 1
        elif row.expiry_date and row.expiry_date < today:
            expired += 1
        elif row.expiry_date and row.expiry_date <= today + timedelta(days=max(1, warn_days)):
            expiring += 1
    pending = len(
        db.scalars(
            select(CrmIssue.id).where(CrmIssue.deleted == 0, CrmIssue.status == "pending")
        ).all()
    )
    return {
        "totalBatches": total,
        "expiring90": expiring,
        "expired": expired,
        "disabled": disabled,
        "pendingReview": pending,
    }


# ---------------- 强检类别标准 ----------------


def create_strong_standard(db: Session, data: dict, user: Any) -> StrongInspectStandard:
    values = _validate(db, STRONG_STANDARD_FIELDS, data)
    assert_unique(
        db,
        StrongInspectStandard,
        "category_code",
        values["category_code"],
        code=R.ASSET_MAINT_DUPLICATE,
        label="强检类别码",
    )
    row = StrongInspectStandard(category_code=values["category_code"], status="enabled")
    apply_values(row, values, user, is_new=True)
    if not row.cycle_months:
        row.cycle_months = 12
    db.add(row)
    db.flush()
    return row


def update_strong_standard(db: Session, row: StrongInspectStandard, data: dict, user: Any) -> None:
    values = _validate(db, STRONG_STANDARD_FIELDS, data, partial=True)
    values.pop("category_code", None)
    apply_values(row, values, user)
    bump(db, row)


def guard_strong_standard_delete(db: Session, row: StrongInspectStandard) -> None:
    used = db.scalar(
        select(MetrologyInstrument.id).where(
            MetrologyInstrument.strong_category == row.category_code,
            MetrologyInstrument.deleted == 0,
            MetrologyInstrument.mandatory.is_(True),
        )
    )
    if used:
        raise BizException(R.ASSET_MAINT_INVALID_STATE, "该强检类别已被器具引用，不能删除；请改为停用")


# ---------------- 测量不确定度 ----------------


UNCERTAINTY_FIELDS = (
    Field("record_no", "评定单号", max_len=32),
    Field("instrument_no", "器具", kind="ref_select", ref="metrology_instrument", required=True, max_len=32),
    Field("parameter", "被测量/参数", required=True, max_len=128),
    Field("method", "评定方法", max_len=200),
    Field("measure_range", "测量范围", max_len=128),
    Field("measured_value", "测量结果", max_len=128),
    Field("unit", "单位", max_len=20),
    Field("template_name", "模板名", max_len=128),
    Field("coverage_factor", "包含因子 k", kind="number"),
    Field("confidence", "置信概率", max_len=20),
    Field("eval_date", "评定日期", kind="date"),
    Field("evaluator", "评定人", max_len=64),
    Field("reviewer", "审核人", max_len=64),
    Field("remark", "备注", kind="textarea"),
)


def _components_of(db: Session, record_id: int) -> list[UncertaintyComponent]:
    return list(
        db.scalars(
            select(UncertaintyComponent)
            .where(UncertaintyComponent.record_id == record_id, UncertaintyComponent.deleted == 0)
            .order_by(UncertaintyComponent.sort_no.asc(), UncertaintyComponent.id.asc())
        ).all()
    )


def _calc_uncertainty(
    components: list[dict], *, coverage_factor: float, measured_value: str
) -> tuple[list[dict], float, float, float | None]:
    """计算 u_c / U / 相对不确定度，并回填每个分量的 u_i 与贡献占比。"""
    prepared: list[dict] = []
    values: list[float] = []
    for item in components:
        value = float(_pick(item, "comp_value", 0) or 0)
        divisor = float(_pick(item, "divisor", 1) or 1)
        sensitivity = float(_pick(item, "sensitivity", 1) or 1)
        if divisor <= 0:
            divisor = 1
        std_u = abs(value / divisor) * abs(sensitivity)
        values.append(std_u)
        prepared.append(
            {
                "name": (_pick(item, "name", "") or "").strip(),
                "source": _pick(item, "source", "") or "",
                "type": (_pick(item, "type", "B") or "B").upper(),
                "distribution": _pick(item, "distribution", "rect") or "rect",
                "comp_value": value,
                "divisor": divisor,
                "sensitivity": sensitivity,
                "std_u": std_u,
                "freedom": _pick(item, "freedom"),
                "remark": _pick(item, "remark", "") or "",
            }
        )
    total_sq = sum(v * v for v in values)
    uc = math.sqrt(total_sq)
    k = float(coverage_factor or 2)
    expanded = uc * k
    relative: float | None = None
    try:
        measured = float(str(measured_value or "").strip())
        if measured:
            relative = abs(expanded / measured) * 100
    except (TypeError, ValueError):
        relative = None
    for idx, item in enumerate(prepared):
        item["contribution"] = round(values[idx] * values[idx] / total_sq * 100, 4) if total_sq else 0
        item["sort_no"] = idx
    return prepared, uc, expanded, relative


def _replace_components(db: Session, record_id: int, components: list[dict], user: Any) -> None:
    db.execute(
        delete(UncertaintyComponent).where(
            UncertaintyComponent.record_id == record_id, UncertaintyComponent.deleted == 0
        )
    )
    for item in components:
        db.add(
            UncertaintyComponent(
                record_id=record_id,
                sort_no=int(item.get("sort_no") or 0),
                name=item.get("name") or "分量",
                source=item.get("source") or "",
                type=item.get("type") or "B",
                distribution=item.get("distribution") or "rect",
                comp_value=item.get("comp_value") or 0,
                divisor=item.get("divisor") or 1,
                sensitivity=item.get("sensitivity") or 1,
                std_u=item.get("std_u") or 0,
                freedom=item.get("freedom"),
                contribution=item.get("contribution") or 0,
                remark=item.get("remark") or "",
                create_by=getattr(user, "id", None),
            )
        )
    db.flush()


def create_uncertainty(db: Session, data: dict, components: list[dict], user: Any) -> UncertaintyRecord:
    values = _validate(db, UNCERTAINTY_FIELDS, data)
    instrument_no = (values.pop("instrument_no", "") or "").strip()
    inst = _resolve_instrument(db, instrument_no)
    if not components:
        raise BizException(R.METROLOGY_UNCERTAINTY_INVALID, "至少需要一个不确定度分量")
    record_no = _doc_no(db, values, "record_no", "uncertainty", UncertaintyRecord, label="评定单号")
    k = float(values.get("coverage_factor") or 2)
    prepared, uc, expanded, relative = _calc_uncertainty(
        components, coverage_factor=k, measured_value=values.get("measured_value") or ""
    )
    row = UncertaintyRecord(
        record_no=record_no,
        instrument_id=inst.id,
        instrument_no=inst.instrument_no,
        resource_id=inst.resource_id,
        instrument_name=inst.instrument_name,
        parameter=values.get("parameter") or "",
        unit=values.get("unit") or "",
        coverage_factor=k,
        confidence=values.get("confidence") or "95%",
        uc=uc,
        expanded_u=expanded,
        relative_u=relative,
        status="draft",
    )
    apply_values(row, values, user, is_new=True)
    if not row.eval_date:
        row.eval_date = date.today()
    db.add(row)
    db.flush()
    _replace_components(db, row.id, prepared, user)
    return row


def update_uncertainty(
    db: Session,
    row: UncertaintyRecord,
    data: dict,
    components: list[dict] | None,
    user: Any,
) -> None:
    values = _validate(db, UNCERTAINTY_FIELDS, data, partial=True)
    values.pop("record_no", None)
    instrument_no = (values.pop("instrument_no", "") or "").strip()
    if instrument_no:
        inst = _resolve_instrument(db, instrument_no)
        row.instrument_id = inst.id
        row.instrument_no = inst.instrument_no
        row.resource_id = inst.resource_id
        row.instrument_name = inst.instrument_name
    apply_values(row, values, user)
    prepared = None
    if components is not None:
        if not components:
            raise BizException(R.METROLOGY_UNCERTAINTY_INVALID, "至少需要一个不确定度分量")
        prepared, uc, expanded, relative = _calc_uncertainty(
            components,
            coverage_factor=float(row.coverage_factor or 2),
            measured_value=row.measured_value or "",
        )
        row.uc = uc
        row.expanded_u = expanded
        row.relative_u = relative
    bump(db, row)
    if prepared is not None:
        _replace_components(db, row.id, prepared, user)


def delete_uncertainty(db: Session, row: UncertaintyRecord, user: Any) -> None:
    for comp in _components_of(db, row.id):
        recycle.soft_delete(db, UncertaintyComponent, comp, user=user, module="asset", resource="Uncertainty")
    recycle.soft_delete(
        db,
        UncertaintyRecord,
        row,
        user=user,
        module="asset",
        resource="Uncertainty",
        restore_fields={"record_no": row.record_no},
    )


def uncertainty_summary(db: Session) -> dict:
    rows = db.scalars(select(UncertaintyRecord).where(UncertaintyRecord.deleted == 0)).all()
    return {
        "total": len(rows),
        "effective": sum(1 for r in rows if r.status == "effective"),
        "draft": sum(1 for r in rows if r.status == "draft"),
        "reviewing": sum(1 for r in rows if r.status == "reviewing"),
        "void": sum(1 for r in rows if r.status == "void"),
    }


# ---------------- 量值溯源链 ----------------


TRACE_NODE_FIELDS = (
    Field("node_type", "节点类型", kind="select", options=TRACE_TYPE_CN, required=True),
    Field("instrument_no", "器具（器具节点必填）", kind="ref_select", ref="metrology_instrument", max_len=32),
    Field("code", "节点编码", max_len=80),
    Field("name", "节点名称", required=True, max_len=200),
    Field("org_type", "机构类型", max_len=40),
    Field("cnas_no", "CNAS/CMA 编号", max_len=60),
    Field("scope", "认可/授权范围", kind="textarea"),
    Field("address", "地址", max_len=200),
    Field("contact", "联系方式", max_len=60),
    Field("cert_no", "证书号", max_len=100),
    Field("valid_from", "有效期起", kind="date"),
    Field("valid_to", "有效期止", kind="date"),
    Field("remark", "备注", max_len=300),
)

TRACE_EDGE_FIELDS = (
    Field("from_node_id", "下级节点", kind="int", required=True),
    Field("to_node_id", "上级节点", kind="int", required=True),
    Field("cert_no", "校准证书号", max_len=100),
    Field("cal_date", "校准日期", kind="date"),
    Field("valid_to", "有效期至", kind="date"),
    Field("measure_range", "测量范围", max_len=120),
    Field("uncertainty", "不确定度", max_len=120),
    Field("remark", "备注", max_len=300),
)


def strong_standard_ledger_out(row: StrongInspectStandard) -> dict:
    return out_base(
        row,
        STRONG_STANDARD_FLOW,
        {
            "categoryCode": row.category_code,
            "categoryName": row.category_name,
            "examples": row.examples or "",
            "cycleMonths": int(row.cycle_months or 12),
            "legalOrg": row.legal_org or "",
            "legalOrgCode": row.legal_org_code or "",
            "basis": row.basis or "",
            "remark": row.remark or "",
        },
    )


def create_trace_node(db: Session, data: dict, user: Any) -> TraceNode:
    values = _validate(db, TRACE_NODE_FIELDS, data)
    node_type = (values.pop("node_type", "") or "").strip()
    if node_type not in TRACE_LEVEL:
        raise BizException(R.METROLOGY_TRACE_INVALID, "节点类型只能是 instrument/org/std/national")
    instrument_no = (values.pop("instrument_no", "") or "").strip()
    row = TraceNode(node_type=node_type, enabled=True)
    if node_type == "instrument":
        if not instrument_no:
            raise BizException(R.METROLOGY_TRACE_INVALID, "器具节点必须选择器具")
        inst = _resolve_instrument(db, instrument_no)
        row.resource_id = inst.resource_id
        row.code = inst.instrument_no
        row.name = values.get("name") or inst.instrument_name
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_trace_node(db: Session, row: TraceNode, data: dict, user: Any) -> None:
    values = _validate(db, TRACE_NODE_FIELDS, data, partial=True)
    values.pop("node_type", None)
    values.pop("instrument_no", None)
    apply_values(row, values, user)
    bump(db, row)


def delete_trace_node(db: Session, row: TraceNode) -> None:
    used = db.scalar(
        select(TraceEdge.id).where(
            TraceEdge.deleted == 0,
            or_(TraceEdge.from_node_id == row.id, TraceEdge.to_node_id == row.id),
        )
    )
    if used:
        raise BizException(R.METROLOGY_TRACE_INVALID, "节点被溯源边引用，不能删除")
    recycle.soft_delete(db, TraceNode, row, module="asset", resource="TraceNode")


def create_trace_edge(db: Session, data: dict, user: Any) -> TraceEdge:
    values = _validate(db, TRACE_EDGE_FIELDS, data)
    from_id = int(values["from_node_id"])
    to_id = int(values["to_node_id"])
    if from_id == to_id:
        raise BizException(R.METROLOGY_TRACE_INVALID, "不能自己指向自己")
    lower = db.get(TraceNode, from_id)
    upper = db.get(TraceNode, to_id)
    if lower is None or lower.deleted or upper is None or upper.deleted:
        raise BizException(R.METROLOGY_TRACE_INVALID, "节点不存在")
    if TRACE_LEVEL.get(upper.node_type, 0) != TRACE_LEVEL.get(lower.node_type, 0) + 1:
        raise BizException(R.METROLOGY_TRACE_INVALID, "溯源边只能连相邻层级（器具→机构→标准→国家基准）")
    # 同一 from 只保留一条主链边
    for other in db.scalars(
        select(TraceEdge).where(TraceEdge.from_node_id == from_id, TraceEdge.deleted == 0)
    ).all():
        other.primary_edge = False
    row = TraceEdge(from_node_id=from_id, to_node_id=to_id, primary_edge=True)
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def delete_trace_edge(db: Session, row: TraceEdge) -> None:
    recycle.soft_delete(db, TraceEdge, row, module="asset", resource="TraceEdge")


def trace_chain(db: Session, node_id: int) -> dict:
    start = db.get(TraceNode, node_id)
    if start is None or start.deleted:
        raise BizException(R.METROLOGY_TRACE_INVALID, "节点不存在")
    steps: list[dict] = []
    current = start
    seen: set[int] = set()
    for _ in range(12):
        if current.id in seen:
            break
        seen.add(current.id)
        edge = db.scalar(
            select(TraceEdge)
            .where(TraceEdge.from_node_id == current.id, TraceEdge.deleted == 0)
            .order_by(TraceEdge.primary_edge.desc(), TraceEdge.id.desc())
        )
        steps.append({**trace_node_out(current), "upEdge": trace_edge_out(edge) if edge else None})
        if edge is None:
            break
        nxt = db.get(TraceNode, edge.to_node_id)
        if nxt is None or nxt.deleted:
            break
        current = nxt
    missing = [
        TRACE_TYPE_CN[t]
        for t in ("instrument", "org", "std", "national")
        if TRACE_LEVEL[t] > TRACE_LEVEL.get(current.node_type, 0)
    ]
    return {
        "root": trace_node_out(current),
        "steps": steps,
        "missing": missing,
        "complete": not missing,
        "integrity": _integrity_of(db, start),
    }


def _integrity_of(db: Session, node: TraceNode) -> dict:
    gaps: list[str] = []
    warnings: list[str] = []
    current = node
    seen: set[int] = set()
    for _ in range(12):
        if current.id in seen:
            gaps.append("溯源链存在环")
            break
        seen.add(current.id)
        level = TRACE_LEVEL.get(current.node_type, 0)
        if level < 4:
            edge = db.scalar(
                select(TraceEdge)
                .where(TraceEdge.from_node_id == current.id, TraceEdge.deleted == 0)
                .order_by(TraceEdge.primary_edge.desc(), TraceEdge.id.desc())
            )
            if edge is None:
                gaps.append(f"缺少第 {level + 1} 级节点")
                break
            if edge.valid_to and edge.valid_to < date.today():
                warnings.append(f"溯源边证书已过期（至 {edge.valid_to}）")
            if not edge.cert_no:
                warnings.append("溯源边缺少证书号")
            current = db.get(TraceNode, edge.to_node_id) or current
            if current.id == edge.from_node_id:
                break
        else:
            break
    if node.node_type == "org" and not node.cnas_no:
        warnings.append("机构节点缺少 CNAS/CMA 编号")
    if node.valid_to and node.valid_to < date.today():
        warnings.append(f"节点资质已过期（至 {node.valid_to}）")
    return {"gaps": gaps, "warnings": warnings, "complete": not gaps, "ok": not gaps and not warnings}


def trace_integrity(db: Session) -> dict:
    nodes = db.scalars(
        select(TraceNode).where(TraceNode.deleted == 0, TraceNode.node_type == "instrument")
    ).all()
    rows = []
    for node in nodes:
        info = _integrity_of(db, node)
        rows.append({"node": trace_node_out(node), **info})
    return {
        "total": len(rows),
        "complete": sum(1 for r in rows if r["complete"]),
        "incomplete": sum(1 for r in rows if not r["complete"]),
        "risky": sum(1 for r in rows if r["warnings"]),
        "rows": rows,
    }


def trace_graph(db: Session, root_id: int | None = None) -> dict:
    nodes = db.scalars(select(TraceNode).where(TraceNode.deleted == 0)).all()
    edges = db.scalars(select(TraceEdge).where(TraceEdge.deleted == 0)).all()
    node_map = {n.id: trace_node_out(n) for n in nodes}
    links = [trace_edge_out(e) for e in edges]
    if root_id:
        keep = {root_id}
        current = root_id
        for _ in range(12):
            edge = next((e for e in edges if e.from_node_id == current and e.primary_edge), None)
            if edge is None:
                break
            keep.add(edge.to_node_id)
            current = edge.to_node_id
        downstream = {root_id}
        changed = True
        while changed:
            changed = False
            for e in edges:
                if e.from_node_id in downstream and e.to_node_id not in downstream:
                    downstream.add(e.to_node_id)
                if e.to_node_id in downstream and e.from_node_id not in downstream:
                    downstream.add(e.from_node_id)
                    changed = True
        keep |= downstream
        nodes = [n for n in nodes if n.id in keep]
        edges = [e for e in edges if e.from_node_id in keep and e.to_node_id in keep]
        node_map = {n.id: trace_node_out(n) for n in nodes}
        links = [trace_edge_out(e) for e in edges]
    return {"nodes": list(node_map.values()), "links": links}


def import_trace_from_certificates(db: Session, user: Any) -> dict:
    certs = db.scalars(
        select(CalibrationCert).where(
            CalibrationCert.deleted == 0,
            CalibrationCert.is_latest.is_(True),
            CalibrationCert.agency_name != "",
        )
    ).all()
    new_nodes = new_edges = skipped = 0
    for cert in certs:
        inst = db.get(MetrologyInstrument, cert.instrument_id)
        if inst is None or inst.deleted:
            skipped += 1
            continue
        org = db.scalar(
            select(TraceNode).where(
                TraceNode.deleted == 0,
                TraceNode.node_type == "org",
                TraceNode.name == cert.agency_name,
            )
        )
        if org is None:
            org = TraceNode(
                node_type="org",
                name=cert.agency_name,
                code="",
                enabled=True,
                create_by=getattr(user, "id", None),
            )
            db.add(org)
            db.flush()
            new_nodes += 1
        lower = db.scalar(
            select(TraceNode).where(
                TraceNode.deleted == 0,
                TraceNode.node_type == "instrument",
                TraceNode.resource_id == inst.resource_id,
            )
        )
        if lower is None:
            lower = TraceNode(
                node_type="instrument",
                resource_id=inst.resource_id,
                code=inst.instrument_no,
                name=inst.instrument_name,
                enabled=True,
                create_by=getattr(user, "id", None),
            )
            db.add(lower)
            db.flush()
            new_nodes += 1
        exists = db.scalar(
            select(TraceEdge.id).where(
                TraceEdge.deleted == 0,
                TraceEdge.from_node_id == lower.id,
                TraceEdge.to_node_id == org.id,
                TraceEdge.cert_no == cert.cert_no,
            )
        )
        if exists:
            skipped += 1
            continue
        for other in db.scalars(
            select(TraceEdge).where(TraceEdge.from_node_id == lower.id, TraceEdge.deleted == 0)
        ).all():
            other.primary_edge = False
        db.add(
            TraceEdge(
                from_node_id=lower.id,
                to_node_id=org.id,
                cert_no=cert.cert_no,
                cal_date=cert.issue_date,
                valid_to=cert.valid_to,
                primary_edge=True,
                create_by=getattr(user, "id", None),
            )
        )
        new_edges += 1
    db.flush()
    return {"newNodes": new_nodes, "newEdges": new_edges, "skipped": skipped}


def strong_ledger(db: Session, query_params: Any, page: PageParams) -> dict:
    """强检器具台账（`mandatory=true`），挂在 `asset:metrologyStrong:list` 上，不要求仪器权限。"""
    stmt, total = apply_list_filters(
        select(MetrologyInstrument),
        MetrologyInstrument,
        query_params,
        db,
        page,
        search_cols=["instrument_no", "instrument_name", "strong_category", "legal_org"],
        filter_cols={"status", "category"},
        range_cols={"next_date", "last_date"},
        sort_cols={"instrument_no", "next_date", "status", "update_time", "id"},
        extra_where=(MetrologyInstrument.mandatory.is_(True),),
    )
    rows = db.scalars(stmt).all()
    return page_result([instrument_out(r) for r in rows], total, page.page, page.size)


def strong_counts(db: Session) -> dict:
    rows = db.execute(
        select(MetrologyInstrument.status, func.count())
        .where(MetrologyInstrument.deleted == 0, MetrologyInstrument.mandatory.is_(True))
        .group_by(MetrologyInstrument.status)
    ).all()
    out = {"all": 0, "pending": 0, "qualified": 0, "limited": 0, "stopped": 0}
    for status, count in rows:
        out[status or ""] = int(count or 0)
        out["all"] += int(count or 0)
    return out
