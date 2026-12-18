"""质量体系域的业务规则（模型中心 0.37.0）。

**service 不 commit**（事务边界在 router）；首参是同步 `Session`。

六类单据的写入规则：

- **检验单**：`QC` 自动取号（`inspection_type='iqc'` 时走 `IQC` 分类）；`report_id` 指向
  `rpt_report.id`，只存 id、不建外键，存在性由写入时校验（报告表不存在时降级放行）。
  `result` / `nc_handling` 是**可写字段** —— 判定守卫认的是**已存储**的处置方式，
  所以「先填处置、再判定」必须走编辑接口落库。
- **受控文件**：`doc_no` **手填、不发号**（文件号是体系编号）；`status` / `flow_instance_id` /
  `reject_reason` **不在字段规格里**（由审批引擎写，堵住 PUT 伪造审批状态）。
- **不合格品 NCR / CAPA / 内审**：分别取 `NCR` / `CAPA` / `IA` 号。
- **质量 KPI**：`kpi_code` 手填，唯一键是 `(kpi_code, period)` 复合键。

删除保护：被 CAPA 引用的 NCR 禁删（`qms_capa.ncr_no`）。

本文件另提供两个**联动构造器**（由 `modelcenter/wiring.py` 登记 / 调用，幂等靠先查后插）：

- `build_inspection_draft` —— 外协回厂 → 来料检验草稿（E07）；
- `build_ncr_from_inspection` —— 检验判定不合格且处置 ∈ {退货 / 让步接收 / 报废} → NCR（E09）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.modelcenter import refs
from app.modules.modelcenter.crud import apply_values, assert_unique, bump, check_relative_path
from app.modules.modelcenter.fieldspec import Field, validate_fields
from app.modules.modelcenter.ledger import out_base
from app.modules.modelcenter.numbers import next_unique_no
from app.modules.quality.flows import (
    CAPA_FLOW,
    CONTROLLED_DOC_FLOW,
    INSPECTION_FLOW,
    INTERNAL_AUDIT_FLOW,
    KPI_FLOW,
    NONCONFORMITY_FLOW,
)
from app.modules.quality.models import Capa, ControlledDoc, Inspection, InternalAudit, Nonconformity, QualityKpi

# ---------------- 枚举（英文码 → 中文标签；界面文案走 i18n） ----------------

INSPECTION_TYPES = {"iqc": "来料", "first_article": "首件", "process": "过程", "final": "终检", "cmm": "三坐标"}
# `wbs`：WBS 工序完工自动生成的检验单（0.53.0，构造器见 quality/autodocs.py）
INSPECTION_SOURCES = {
    "work_order": "工单",
    "outsourcing": "外协",
    "purchase": "采购",
    "audit": "内审",
    "wbs": "WBS 工序",
}
JUDGE_RESULTS = {"pass": "合格", "fail": "不合格"}
#: 不合格处置（字典 `mc_disposition`；`return` 退货由本批次追加）
DISPOSITIONS = {
    "rework": "返工",
    "repair": "返修",
    "concession": "让步接收",
    "downgrade": "降级使用",
    "scrap": "报废",
    "return": "退货",
}
#: 判定后**必须开 NCR** 的处置方式（E09）
NCR_TRIGGER_DISPOSITIONS = ("return", "concession", "scrap")
NCR_SOURCES = {"inspection": "检验", "audit": "内审", "customer": "客户", "internal": "内部"}
SEVERITIES = {"minor": "轻微", "major": "严重", "critical": "致命"}
VERIFY_RESULTS = {"pass": "通过", "fail": "不通过"}
DOC_TYPES = {
    "manual": "手册",
    "procedure": "程序",
    "instruction": "作业指导书",
    "form": "表单",
    "record": "记录",
    "policy": "方针",
}
SECRECY_LEVELS = {"public": "公开", "internal": "内部", "secret": "机密", "top_secret": "高密"}
CAPA_SOURCES = {"ncr": "不合格品", "audit": "内审", "customer": "客户", "internal": "内部"}
AUDIT_TYPES = {"system": "体系", "process": "过程", "product": "产品", "supplier": "供应商"}

_PATH_LEN = 500

# ---------------- 字段规格 ----------------

INSPECTION_FIELDS = (
    Field("inspection_no", "检验单号", max_len=32),
    Field("inspection_type", "检验类型", kind="select", required=True, options=INSPECTION_TYPES),
    Field("project_no", "项目编号", ref="project", max_len=32),
    Field("task_id", "关联任务", kind="ref_select", ref="task_id"),
    Field("part_no", "零件号", ref="part", max_len=64),
    Field("revision", "版本号", max_len=32),
    Field("source_type", "来源类型", kind="select", options=INSPECTION_SOURCES),
    Field("source_no", "来源单号", max_len=64),
    Field("qty", "送检数量", kind="number"),
    Field("sample_qty", "抽样数量", kind="int"),
    Field("result", "检验结论", kind="select", options=JUDGE_RESULTS),
    Field("nc_handling", "不合格处置", kind="select", options=DISPOSITIONS),
    Field("inspector", "检验人", ref="person", max_len=64),
    Field("inspect_date", "检验日期", kind="date"),
    Field("report_id", "关联报告", kind="int"),
    Field("remark", "备注", max_len=500),
)

CONTROLLED_DOC_FIELDS = (
    Field("doc_no", "文件编号", required=True, max_len=64),
    Field("doc_name", "文件名称", required=True, max_len=128),
    Field("doc_type", "文件类型", kind="select", options=DOC_TYPES),
    Field("doc_version", "版本号", max_len=32),
    Field("secrecy_level", "保密等级", kind="select", options=SECRECY_LEVELS),
    Field("owner", "归口人", ref="person", max_len=64),
    Field("approve_date", "批准日期", kind="date"),
    Field("effective_date", "生效日期", kind="date"),
    Field("expire_date", "到期日期", kind="date"),
    Field("review_cycle_days", "评审周期(天)", kind="int"),
    Field("file_path", "文件路径", max_len=_PATH_LEN),
    Field("distribution", "发放范围", kind="textarea"),
    Field("remark", "备注", max_len=500),
)

NONCONFORMITY_FIELDS = (
    Field("ncr_no", "不合格单号", max_len=32),
    Field("source_type", "来源类型", kind="select", options=NCR_SOURCES),
    Field("source_no", "来源单号", max_len=64),
    Field("project_no", "项目编号", ref="project", max_len=32),
    Field("part_no", "零件号", ref="part", max_len=64),
    Field("severity", "严重度", kind="select", options=SEVERITIES),
    Field("description", "问题描述", kind="textarea", required=True),
    Field("containment", "围堵措施", kind="textarea"),
    Field("root_cause", "根因分析", kind="textarea"),
    Field("disposition", "处置方式", kind="select", options=DISPOSITIONS),
    Field("repair_order_no", "返修工单号", ref="work_order", max_len=64),
    Field("qty", "不合格数量", kind="number"),
    Field("responsible", "责任人", ref="person", max_len=64),
    Field("due_date", "整改期限", kind="date"),
    Field("verify_result", "验证结论", kind="select", options=VERIFY_RESULTS),
    Field("remark", "备注", max_len=500),
)

CAPA_FIELDS = (
    Field("capa_no", "CAPA 单号", max_len=32),
    Field("ncr_no", "关联 NCR", ref="ncr", max_len=64),
    Field("source_type", "来源类型", kind="select", options=CAPA_SOURCES),
    Field("project_no", "项目编号", ref="project", max_len=32),
    Field("d1_team", "D1 成立团队", kind="textarea"),
    Field("d2_problem", "D2 问题描述", kind="textarea"),
    Field("d3_containment", "D3 临时围堵", kind="textarea"),
    Field("d4_root_cause", "D4 根因分析", kind="textarea"),
    Field("d5_corrective", "D5 纠正措施", kind="textarea"),
    Field("d6_implement", "D6 实施与验证", kind="textarea"),
    Field("d7_prevent", "D7 预防再发", kind="textarea"),
    Field("d8_closeout", "D8 结案与表彰", kind="textarea"),
    Field("owner", "责任人", ref="person", max_len=64),
    Field("due_date", "完成期限", kind="date"),
    Field("verify_result", "验证结论", kind="select", options=VERIFY_RESULTS),
    Field("verify_date", "验证日期", kind="date"),
    Field("remark", "备注", max_len=500),
)

INTERNAL_AUDIT_FIELDS = (
    Field("audit_no", "内审单号", max_len=32),
    Field("audit_type", "审核类型", kind="select", options=AUDIT_TYPES),
    Field("scope", "审核范围", kind="textarea"),
    Field("audit_date", "审核日期", kind="date"),
    Field("auditor", "审核员", ref="person", max_len=64),
    Field("auditee", "受审核方", max_len=128),
    Field("findings_count", "发现项数", kind="int"),
    Field("nc_count", "不合格项数", kind="int"),
    Field("report_path", "审核报告", max_len=_PATH_LEN),
    Field("remark", "备注", max_len=500),
)

KPI_FIELDS = (
    Field("kpi_code", "KPI 编码", required=True, max_len=64),
    Field("kpi_name", "KPI 名称", required=True, max_len=128),
    Field("period", "统计期间", required=True, max_len=8),
    Field("target", "目标值", kind="number"),
    Field("actual", "实际值", kind="number"),
    Field("unit", "单位", max_len=16),
    Field("owner", "责任人", ref="person", max_len=64),
    Field("remark", "备注", max_len=500),
)


# ---------------- 内部工具 ----------------


def _f(value: Any) -> float | None:
    return float(value) if value is not None else None


def _d(value: Any) -> str:
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else (value or "")


def _validate(db: Session, fields: tuple[Field, ...], data: dict, *, partial: bool = False) -> dict:
    return validate_fields(db, fields, data, code=R.GENERIC_PARAM, ref_code=R.QMS_REF_INVALID, partial=partial)


def _coerce_task_id(values: dict) -> None:
    """task_id 是 ref_select 产出的字符串 id —— INT 列写回前显式转换（同发运单
    project_id 口径）；partial 更新未提交该键则不动，提交空值 = 清除关联。"""
    if "task_id" not in values:
        return
    raw = values.get("task_id")
    if isinstance(raw, str):
        raw = raw.strip()
    values["task_id"] = int(raw) if raw else None


def _doc_no(db: Session, values: dict, key: str, biz_type: str, model: Any, *, label: str) -> str:
    """取号：**一律按编号规则自动发放**（0.60.0 起忽略客户端传来的编号 —— 封死人工通道）。"""
    values.pop(key, None)
    no = next_unique_no(db, biz_type, model, key)
    assert_unique(db, model, key, no, code=R.QMS_DUPLICATE, label=label)
    return no


def _check_report(db: Session, report_id: Any) -> None:
    """`report_id` 指向的报告必须存在（只存 id、不建外键；报告表不存在时降级放行）。"""
    if report_id in (None, "", 0):
        return
    if not refs.table_exists(db, "rpt_report"):
        return
    try:
        hit = db.execute(
            sa.text("SELECT 1 FROM rpt_report WHERE id = :i AND deleted = 0 LIMIT 1"),
            {"i": int(report_id)},
        ).first()
    except Exception:  # noqa: BLE001 —— 列漂移时降级放行，不因报告域结构未定型而 500
        return
    if hit is None:
        raise BizException(R.QMS_REF_INVALID, f"关联报告 {report_id} 不存在")


@dataclass(frozen=True)
class _EventActor:
    """联动构造器写库时 `apply_values` 需要的最小用户对象（事件里只有 `operator_id`）。"""

    id: int


def _actor(event: Any) -> _EventActor:
    return _EventActor(id=int(getattr(event, "operator_id", 0) or 0))


# ---------------- 出参 ----------------


def inspection_out(row: Inspection) -> dict:
    return out_base(
        row,
        INSPECTION_FLOW,
        {
            "inspectionNo": row.inspection_no,
            "inspectionType": row.inspection_type or "",
            "projectNo": row.project_no or "",
            "taskId": row.task_id,
            "partNo": row.part_no or "",
            "revision": row.revision or "",
            "sourceType": row.source_type or "",
            "sourceNo": row.source_no or "",
            "qty": _f(row.qty),
            "sampleQty": row.sample_qty,
            "result": row.result or "",
            "ncHandling": row.nc_handling or "",
            "inspector": row.inspector or "",
            "inspectDate": _d(row.inspect_date),
            "reportId": row.report_id,
            "remark": row.remark or "",
        },
    )


def controlled_doc_out(row: ControlledDoc) -> dict:
    return out_base(
        row,
        CONTROLLED_DOC_FLOW,
        {
            "docNo": row.doc_no,
            "docName": row.doc_name or "",
            "docType": row.doc_type or "",
            "docVersion": row.doc_version or "",
            "secrecyLevel": row.secrecy_level or "",
            "owner": row.owner or "",
            "approveDate": _d(row.approve_date),
            "effectiveDate": _d(row.effective_date),
            "expireDate": _d(row.expire_date),
            "reviewCycleDays": row.review_cycle_days,
            "filePath": row.file_path or "",
            "distribution": row.distribution or "",
            "flowInstanceId": row.flow_instance_id,
            "rejectReason": row.reject_reason or "",
            "remark": row.remark or "",
        },
    )


def nonconformity_out(row: Nonconformity) -> dict:
    return out_base(
        row,
        NONCONFORMITY_FLOW,
        {
            "ncrNo": row.ncr_no,
            "sourceType": row.source_type or "",
            "sourceNo": row.source_no or "",
            "projectNo": row.project_no or "",
            "partNo": row.part_no or "",
            "severity": row.severity or "",
            "description": row.description or "",
            "containment": row.containment or "",
            "rootCause": row.root_cause or "",
            "disposition": row.disposition or "",
            "repairOrderNo": row.repair_order_no or "",
            "qty": _f(row.qty),
            "responsible": row.responsible or "",
            "dueDate": _d(row.due_date),
            "verifyResult": row.verify_result or "",
            "remark": row.remark or "",
        },
    )


def capa_out(row: Capa) -> dict:
    return out_base(
        row,
        CAPA_FLOW,
        {
            "capaNo": row.capa_no,
            "ncrNo": row.ncr_no or "",
            "sourceType": row.source_type or "",
            "projectNo": row.project_no or "",
            "d1Team": row.d1_team or "",
            "d2Problem": row.d2_problem or "",
            "d3Containment": row.d3_containment or "",
            "d4RootCause": row.d4_root_cause or "",
            "d5Corrective": row.d5_corrective or "",
            "d6Implement": row.d6_implement or "",
            "d7Prevent": row.d7_prevent or "",
            "d8Closeout": row.d8_closeout or "",
            "owner": row.owner or "",
            "dueDate": _d(row.due_date),
            "verifyResult": row.verify_result or "",
            "verifyDate": _d(row.verify_date),
            "remark": row.remark or "",
        },
    )


def internal_audit_out(row: InternalAudit) -> dict:
    return out_base(
        row,
        INTERNAL_AUDIT_FLOW,
        {
            "auditNo": row.audit_no,
            "auditType": row.audit_type or "",
            "scope": row.scope or "",
            "auditDate": _d(row.audit_date),
            "auditor": row.auditor or "",
            "auditee": row.auditee or "",
            "findingsCount": row.findings_count,
            "ncCount": row.nc_count,
            "reportPath": row.report_path or "",
            "remark": row.remark or "",
        },
    )


def kpi_out(row: QualityKpi) -> dict:
    return out_base(
        row,
        KPI_FLOW,
        {
            "kpiCode": row.kpi_code,
            "kpiName": row.kpi_name or "",
            "period": row.period or "",
            "target": _f(row.target),
            "actual": _f(row.actual),
            "unit": row.unit or "",
            "owner": row.owner or "",
            "remark": row.remark or "",
        },
    )


# ---------------- 检验单 ----------------


def create_inspection(db: Session, data: dict, user: Any) -> Inspection:
    values = _validate(db, INSPECTION_FIELDS, data)
    _coerce_task_id(values)
    _check_report(db, values.get("report_id"))
    category = "iqc" if (values.get("inspection_type") or "") == "iqc" else None
    # 单号一律按编号规则自动发放（0.60.0：忽略客户端传来的编号）
    values.pop("inspection_no", None)
    no = next_unique_no(db, "qms_inspection", Inspection, "inspection_no", category=category)
    assert_unique(db, Inspection, "inspection_no", no, code=R.QMS_DUPLICATE, label="检验单号")

    row = Inspection(inspection_no=no, status="pending")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_inspection(db: Session, row: Inspection, data: dict, user: Any) -> None:
    values = _validate(db, INSPECTION_FIELDS, data, partial=True)
    values.pop("inspection_no", None)  # 单号不允许改
    _coerce_task_id(values)
    _check_report(db, values.get("report_id", row.report_id))
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 受控文件 ----------------


def create_controlled_doc(db: Session, data: dict, user: Any) -> ControlledDoc:
    values = _validate(db, CONTROLLED_DOC_FIELDS, data)
    assert_unique(db, ControlledDoc, "doc_no", values["doc_no"], code=R.QMS_DUPLICATE, label="文件编号")
    check_relative_path(values.get("file_path") or "", code=R.QMS_REF_INVALID, label="文件路径")

    row = ControlledDoc(doc_no=values["doc_no"], status="draft")
    apply_values(row, values, user, is_new=True)
    if row.review_cycle_days is None:
        row.review_cycle_days = 365
    db.add(row)
    db.flush()
    return row


def update_controlled_doc(db: Session, row: ControlledDoc, data: dict, user: Any) -> None:
    values = _validate(db, CONTROLLED_DOC_FIELDS, data, partial=True)
    if "doc_no" in values:
        assert_unique(
            db, ControlledDoc, "doc_no", values["doc_no"], code=R.QMS_DUPLICATE, label="文件编号", exclude_id=row.id
        )
    check_relative_path(values.get("file_path") or row.file_path or "", code=R.QMS_REF_INVALID, label="文件路径")
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 不合格品 NCR ----------------


def _assert_inspection_source(db: Session, source_type: str, source_no: str, part_no: str) -> None:
    """NCR 绑定检验单时的一致性闸门（FB202612150013）。

    NCR-26-0001（零件 P-VW33-002）曾绑到 QC-26-0001（零件 P-VW33-001、判定合格）——
    `source_no` 是自由文本，此前存在性 / 零件一致性 / 判定结论零校验。现在
    `source_type='inspection'` 且给了单号时：
    - 检验单必须存在（不存在 → `QMS_REF_INVALID`）；
    - 两侧零件号都非空时必须一致（不一致 → `QMS_GUARD_BLOCKED`）；
    - 已判定「合格」的检验单不得建不合格单。
    `qms_inspection` 表不存在时降级放行（与 mes 守卫同口径）。
    """
    if (source_type or "") != "inspection":
        return
    no = (source_no or "").strip()
    if not no or not refs.table_exists(db, "qms_inspection"):
        return
    try:
        row = db.execute(
            sa.text(
                "SELECT status, result, part_no FROM qms_inspection "
                "WHERE inspection_no = :no AND deleted = 0 ORDER BY id DESC LIMIT 1"
            ),
            {"no": no},
        ).first()
    except Exception:  # noqa: BLE001 —— 列漂移时降级，不让 NCR 写入 500
        return
    if row is None:
        raise BizException(R.QMS_REF_INVALID, f"来源检验单 {no} 不存在，请核对单号")
    status, result, insp_part = str(row[0] or ""), str(row[1] or ""), str(row[2] or "")
    want_part = (part_no or "").strip()
    if want_part and insp_part and want_part != insp_part:
        raise BizException(
            R.QMS_GUARD_BLOCKED,
            f"NCR 零件号 {want_part} 与来源检验单 {no} 的零件号 {insp_part} 不一致",
        )
    if status == "judged" and result == "pass":
        raise BizException(R.QMS_GUARD_BLOCKED, f"来源检验单 {no} 判定结论为「合格」，不能对其创建不合格单")


def create_nonconformity(db: Session, data: dict, user: Any) -> Nonconformity:
    values = _validate(db, NONCONFORMITY_FIELDS, data)
    _assert_inspection_source(
        db,
        str(values.get("source_type", "") or ""),
        str(values.get("source_no", "") or ""),
        str(values.get("part_no", "") or ""),
    )
    no = _doc_no(db, values, "ncr_no", "nonconformity", Nonconformity, label="不合格单号")

    row = Nonconformity(ncr_no=no, status="open")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_nonconformity(db: Session, row: Nonconformity, data: dict, user: Any) -> None:
    values = _validate(db, NONCONFORMITY_FIELDS, data, partial=True)
    values.pop("ncr_no", None)  # 单号不允许改
    if {"source_type", "source_no", "part_no"} & set(values):
        # 绑定三要素任一变化都重新过一致性闸门（合并库中现值，partial 语义）
        _assert_inspection_source(
            db,
            str(values.get("source_type", row.source_type) or ""),
            str(values.get("source_no", row.source_no) or ""),
            str(values.get("part_no", row.part_no) or ""),
        )
    apply_values(row, values, user)
    bump(db, row)


def guard_nonconformity_delete(db: Session, row: Nonconformity) -> None:
    """被 CAPA 引用的 NCR 禁删（`qms_capa.ncr_no`）。"""
    hit = db.scalar(select(Capa.id).where(Capa.ncr_no == row.ncr_no, Capa.deleted == 0))
    if hit:
        raise BizException(R.QMS_INVALID_STATE, f"不合格单 {row.ncr_no} 已被 CAPA 引用，不能删除")


# ---------------- CAPA ----------------


def create_capa(db: Session, data: dict, user: Any) -> Capa:
    values = _validate(db, CAPA_FIELDS, data)
    no = _doc_no(db, values, "capa_no", "capa", Capa, label="CAPA 单号")

    row = Capa(capa_no=no, status="open")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_capa(db: Session, row: Capa, data: dict, user: Any) -> None:
    values = _validate(db, CAPA_FIELDS, data, partial=True)
    values.pop("capa_no", None)  # 单号不允许改
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 内部审核 ----------------


def create_internal_audit(db: Session, data: dict, user: Any) -> InternalAudit:
    values = _validate(db, INTERNAL_AUDIT_FIELDS, data)
    no = _doc_no(db, values, "audit_no", "internal_audit", InternalAudit, label="内审单号")
    check_relative_path(values.get("report_path") or "", code=R.QMS_REF_INVALID, label="审核报告路径")

    row = InternalAudit(audit_no=no, status="planned")
    apply_values(row, values, user, is_new=True)
    for col in ("findings_count", "nc_count"):
        if getattr(row, col) is None:
            setattr(row, col, 0)
    db.add(row)
    db.flush()
    return row


def update_internal_audit(db: Session, row: InternalAudit, data: dict, user: Any) -> None:
    values = _validate(db, INTERNAL_AUDIT_FIELDS, data, partial=True)
    values.pop("audit_no", None)  # 单号不允许改
    check_relative_path(
        values.get("report_path") or row.report_path or "", code=R.QMS_REF_INVALID, label="审核报告路径"
    )
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 质量 KPI ----------------


def _assert_kpi_unique(db: Session, code: str, period: str, *, exclude_id: int = 0) -> None:
    stmt = select(QualityKpi.id).where(
        QualityKpi.kpi_code == code, QualityKpi.period == period, QualityKpi.deleted == 0
    )
    if exclude_id:
        stmt = stmt.where(QualityKpi.id != exclude_id)
    if db.scalar(stmt):
        raise BizException(R.QMS_DUPLICATE, f"KPI {code} 在期间 {period} 已存在")


def create_kpi(db: Session, data: dict, user: Any) -> QualityKpi:
    values = _validate(db, KPI_FIELDS, data)
    _assert_kpi_unique(db, values["kpi_code"], values["period"])

    row = QualityKpi(kpi_code=values["kpi_code"], period=values["period"], status="draft")
    apply_values(row, values, user, is_new=True)
    db.add(row)
    db.flush()
    return row


def update_kpi(db: Session, row: QualityKpi, data: dict, user: Any) -> None:
    values = _validate(db, KPI_FIELDS, data, partial=True)
    _assert_kpi_unique(
        db,
        values.get("kpi_code") or row.kpi_code,
        values.get("period") or row.period,
        exclude_id=row.id,
    )
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 联动构造器（由 `modelcenter/wiring.py` 调用） ----------------


def build_inspection_draft(db: Session, row: Any, event: Any) -> Inspection | None:
    """外协回厂 → 来料检验草稿（E07）。

    幂等按 `(source_type='outsourcing', source_no=外协单号)` —— 重放同一事件不会重复建单。
    `row` 是 `mes_outsourcing` 行，本域只读它的属性、不 import MES 模型（跨域只走 service）。
    """
    order_no = str(getattr(row, "order_no", "") or "").strip()
    part_no = str(getattr(row, "part_no", "") or "").strip()
    if not order_no or not part_no:
        return None
    dup = db.scalar(
        select(Inspection.id).where(
            Inspection.source_type == "outsourcing",
            Inspection.source_no == order_no,
            Inspection.deleted == 0,
        )
    )
    if dup:
        return None
    return create_inspection(
        db,
        {
            "inspectionType": "iqc",
            "projectNo": str(getattr(row, "project_no", "") or ""),
            "partNo": part_no,
            "revision": str(getattr(row, "revision", "") or ""),
            "sourceType": "outsourcing",
            "sourceNo": order_no,
            "qty": getattr(row, "qty", None),
            "remark": f"由外协单 {order_no} 回厂自动生成",
        },
        _actor(event),
    )


def build_ncr_from_inspection(db: Session, row: Any, event: Any) -> Nonconformity | None:
    """检验判定不合格且处置 ∈ {退货 / 让步接收 / 报废} → 生成 NCR（E09）。

    幂等按 `(source_type='inspection', source_no=检验单号)`。
    """
    inspection_no = str(getattr(row, "inspection_no", "") or "").strip()
    handling = str(getattr(row, "nc_handling", "") or "").strip()
    # FB202612150013：E09 的语义是「判定**不合格**且需处置」——`nc_handling` 是普通可编辑
    # 字段，先填处置再判「合格」也曾合法触发建 NCR。判定结论必须是 fail。
    result = str(getattr(row, "result", "") or "").strip()
    if not inspection_no or result != "fail" or handling not in NCR_TRIGGER_DISPOSITIONS:
        return None
    dup = db.scalar(
        select(Nonconformity.id).where(
            Nonconformity.source_type == "inspection",
            Nonconformity.source_no == inspection_no,
            Nonconformity.deleted == 0,
        )
    )
    if dup:
        return None
    return create_nonconformity(
        db,
        {
            "sourceType": "inspection",
            "sourceNo": inspection_no,
            "projectNo": str(getattr(row, "project_no", "") or ""),
            "partNo": str(getattr(row, "part_no", "") or ""),
            "severity": "major",
            "description": f"检验单 {inspection_no} 判定不合格（处置：{DISPOSITIONS.get(handling, handling)}）",
            "disposition": handling,
            "qty": getattr(row, "qty", None),
            "responsible": str(getattr(row, "inspector", "") or ""),
            "remark": f"由检验单 {inspection_no} 自动生成",
        },
        _actor(event),
    )
