"""计量与校准的自定义动作入参（B1a，0.45.0）。

Ledger 九件套的 CRUD 走自由字典 + `modelcenter/fieldspec.py`；这里只定义动作端点与
证书库（非 Ledger）的 `CamelModel` 入参。出参一律由 service 手工构造成 camelCase。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field

from app.core.schemas import CamelModel


class InstrumentInitiateIn(CamelModel):
    """批量发起检定 / 校准。"""

    ids: list[int] = Field(default_factory=list)
    owner_id: int | None = None
    owner_name: str = ""
    plan_date: date | None = None
    plan_type: str = ""


class PlanGenerateIn(CamelModel):
    """按年度生成计划。"""

    year: int
    include_overdue: bool = False


class PlanAssignIn(CamelModel):
    owner_id: int | None = None
    owner_name: str = ""


class PlanSendIn(CamelModel):
    agency_code: str
    sent_date: date | None = None
    expect_back_at: date | None = None


class PlanRemindIn(CamelModel):
    ids: list[int] = Field(default_factory=list)


class PlanCompleteIn(CamelModel):
    """完成计划：可同时提交证书字段（不存在则新建版本）。"""

    done_date: date | None = None
    cert_no: str
    cert_data: dict[str, Any] | None = None


class AlertSendIn(CamelModel):
    threshold: int = 30
    ids: list[int] = Field(default_factory=list)
    force: bool = False


class ExemptionIn(CamelModel):
    instrument_id: int
    reason: str
    valid_from: date | None = None
    valid_to: date | None = None
    remark: str = ""


class CertIn(CamelModel):
    """新建证书 / 修订版本。`archiveAsNewVersion=true` 时同号必须新建版本。"""

    cert_no: str
    instrument_no: str
    cert_type: str = "calibrate"
    agency_id: int | None = None
    agency_name: str = ""
    conclusion: str = "qualified"
    issue_date: date
    valid_to: date | None = None
    uncertainty: str = ""
    limit_scope: str = ""
    plan_id: int | None = None
    archive_as_new_version: bool = True
    ocr_extracted: bool = False
    ocr_text: str = ""
    remark: str = ""


class CertMetaIn(CamelModel):
    """只允许改当前版本的说明性字段；编号/版本/日期/结论/器具走新版本。"""

    uncertainty: str | None = None
    limit_scope: str | None = None
    agency_name: str | None = None
    remark: str | None = None


# ---------------- B1b 动作 / 定制端点 ----------------


class CheckCloseIn(CamelModel):
    action: str = ""
    handler: str = ""
    conclusion: str = ""


class CrmReviewIn(CamelModel):
    approve: bool
    remark: str = ""


class UncertaintyIn(CamelModel):
    instrument_no: str
    parameter: str
    method: str = ""
    measure_range: str = ""
    measured_value: str = ""
    unit: str = ""
    template_name: str = ""
    coverage_factor: float = 2
    confidence: str = "95%"
    eval_date: date | None = None
    evaluator: str = ""
    reviewer: str = ""
    remark: str = ""
    components: list[dict[str, Any]] = Field(default_factory=list)


class TraceNodeIn(CamelModel):
    node_type: str
    instrument_no: str = ""
    code: str = ""
    name: str
    org_type: str = ""
    cnas_no: str = ""
    scope: str = ""
    address: str = ""
    contact: str = ""
    cert_no: str = ""
    valid_from: date | None = None
    valid_to: date | None = None
    remark: str = ""


class TraceEdgeIn(CamelModel):
    from_node_id: int
    to_node_id: int
    cert_no: str = ""
    cal_date: date | None = None
    valid_to: date | None = None
    measure_range: str = ""
    uncertainty: str = ""
    remark: str = ""
