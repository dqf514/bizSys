"""资产计量与校准的状态机（B1a，0.45.0）。

三条 Flow（**只注册这三条**）：

- `ast_metrology_instrument`：计量结论 `pending / qualified / limited / stopped`；
- `ast_calibration_plan`：计划 `pending / arranged / done / overdue`；
- `ast_metrology_agency`：机构 `active / suspended / disabled`。

证书库 0.49.0 起有 `status` 列并注册 `ast_calibration_cert`（复核接审批引擎，三条边全部
`engine_bound`）；强检标准 / 豁免表有 `status` 但不出页面，不注册 Flow。

口径：

- `complete`（证书归档 / 计划完成）由自定义端点驱动，边声明为 `engine_bound=True`：
  `transitions_out` 不输出，前端「完成」按钮走独立接口。
- 状态值一律英文码；中文标签在 `modelcenter/status_canon.py::STATE_LABELS` 与本域 i18n。
- 由 `register_metrology_flows()` 注册，入口是 `asset/flows.py::register_asset_maint_flows()`
  （`modelcenter/wiring.py::install()` 显式调用，幂等）。
"""

from __future__ import annotations

from app.common.transitions import Edge, Flow, register_flows
from app.core import response as R

VERIFY = "asset:metrologyInstrument:verify"
PLAN_ASSIGN = "asset:metrologyPlan:assign"
PLAN_EDIT = "asset:metrologyPlan:edit"
AGENCY_EDIT = "asset:metrologyAgency:edit"

METROLOGY_INSTRUMENT_FLOW = Flow(
    code="ast_metrology_instrument",
    model="MetrologyInstrument",
    label="计量器具",
    doc_no_field="instrument_no",
    states=("pending", "qualified", "limited", "stopped"),
    edges=(
        Edge(
            src="pending",
            dst="qualified",
            action="qualify",
            label="合格",
            label_key="asset.metrologyInstrument.action.qualify",
            perm=VERIFY,
        ),
        Edge(
            src="limited",
            dst="qualified",
            action="qualify",
            label="转为合格",
            label_key="asset.metrologyInstrument.action.qualify",
            perm=VERIFY,
        ),
        Edge(
            src="pending",
            dst="limited",
            action="limit",
            label="准用",
            label_key="asset.metrologyInstrument.action.limit",
            perm=VERIFY,
            need=("limit_params",),
            need_labels={"limit_params": "限用量程"},
        ),
        Edge(
            src="qualified",
            dst="limited",
            action="limit",
            label="转为准用",
            label_key="asset.metrologyInstrument.action.limit",
            perm=VERIFY,
            need=("limit_params",),
            need_labels={"limit_params": "限用量程"},
        ),
        Edge(
            src="pending",
            dst="stopped",
            action="stop",
            label="停用",
            label_key="asset.metrologyInstrument.action.stop",
            perm=VERIFY,
            need=("stop_reason",),
            need_labels={"stop_reason": "停用原因"},
        ),
        Edge(
            src="qualified",
            dst="stopped",
            action="stop",
            label="停用",
            label_key="asset.metrologyInstrument.action.stop",
            perm=VERIFY,
            need=("stop_reason",),
            need_labels={"stop_reason": "停用原因"},
        ),
        Edge(
            src="limited",
            dst="stopped",
            action="stop",
            label="停用",
            label_key="asset.metrologyInstrument.action.stop",
            perm=VERIFY,
            need=("stop_reason",),
            need_labels={"stop_reason": "停用原因"},
        ),
        Edge(
            src="stopped",
            dst="pending",
            action="reset",
            label="恢复待检",
            label_key="asset.metrologyInstrument.action.reset",
            perm=VERIFY,
        ),
        # 证书归档触发的状态推进：由 `POST /instruments/{id}/complete` 驱动，不对前端暴露
        Edge(
            src="pending",
            dst="qualified",
            action="complete",
            label="证书归档合格",
            label_key="asset.metrologyInstrument.action.complete",
            perm=VERIFY,
            engine_bound=True,
        ),
    ),
)

CALIBRATION_PLAN_FLOW = Flow(
    code="ast_calibration_plan",
    model="CalibrationPlan",
    label="检定校准计划",
    doc_no_field="plan_no",
    states=("pending", "arranged", "done", "overdue"),
    edges=(
        Edge(
            src="pending",
            dst="arranged",
            action="arrange",
            label="安排计划",
            label_key="asset.metrologyPlan.action.arrange",
            perm=PLAN_ASSIGN,
        ),
        Edge(
            src="overdue",
            dst="arranged",
            action="resume",
            label="重新安排",
            label_key="asset.metrologyPlan.action.resume",
            perm=PLAN_ASSIGN,
        ),
        Edge(
            src="pending",
            dst="overdue",
            action="mark_overdue",
            label="标记逾期",
            label_key="asset.metrologyPlan.action.markOverdue",
            perm=PLAN_EDIT,
        ),
        Edge(
            src="arranged",
            dst="overdue",
            action="mark_overdue",
            label="标记逾期",
            label_key="asset.metrologyPlan.action.markOverdue",
            perm=PLAN_EDIT,
        ),
        # 完成计划：由 `PUT /plans/{id}/complete` 驱动（建证书新版本 + 回写器具），不对前端暴露
        Edge(
            src="arranged",
            dst="done",
            action="complete",
            label="完成",
            label_key="asset.metrologyPlan.action.complete",
            perm=PLAN_EDIT,
            guard_code=R.ASSET_MAINT_GUARD_BLOCKED,
            engine_bound=True,
        ),
    ),
)

METROLOGY_AGENCY_FLOW = Flow(
    code="ast_metrology_agency",
    model="MetrologyAgency",
    label="计量机构",
    doc_no_field="code",
    states=("active", "suspended", "disabled"),
    edges=(
        Edge(
            src="active",
            dst="suspended",
            action="suspend",
            label="暂停",
            label_key="asset.metrologyAgency.action.suspend",
            perm=AGENCY_EDIT,
        ),
        Edge(
            src="suspended",
            dst="active",
            action="resume",
            label="恢复",
            label_key="asset.metrologyAgency.action.resume",
            perm=AGENCY_EDIT,
        ),
        Edge(
            src="active",
            dst="disabled",
            action="disable",
            label="停用",
            label_key="asset.metrologyAgency.action.disable",
            perm=AGENCY_EDIT,
        ),
        Edge(
            src="suspended",
            dst="disabled",
            action="disable",
            label="停用",
            label_key="asset.metrologyAgency.action.disable",
            perm=AGENCY_EDIT,
        ),
        Edge(
            src="disabled",
            dst="active",
            action="enable",
            label="启用",
            label_key="asset.metrologyAgency.action.enable",
            perm=AGENCY_EDIT,
        ),
    ),
)


CERT_SUBMIT = "asset:calibration:submit"
CERT_APPROVE = "asset:calibration:approve"
CERT_REJECT = "asset:calibration:reject"

CERT_REVIEW_FLOW = Flow(
    code="ast_calibration_cert",
    model="CalibrationCert",
    label="校准证书复核",
    doc_no_field="cert_no",
    states=("draft", "approving", "effective", "rejected"),
    edges=(
        # 三条边全部由审批引擎驱动（`registry.submit_flow` / `apply_result`）：
        # 人工流转端点一律 67007，`transitions_out` 也不输出。
        Edge(src="draft", dst="approving", action="submit", label="提交复核",
             label_key="asset.calibration.action.submit", perm=CERT_SUBMIT, engine_bound=True),
        Edge(src="approving", dst="effective", action="approve", label="复核通过",
             label_key="asset.calibration.action.approve", perm=CERT_APPROVE, engine_bound=True),
        Edge(src="approving", dst="rejected", action="reject", label="驳回",
             label_key="asset.calibration.action.reject", perm=CERT_REJECT, engine_bound=True),
    ),
)


def register_metrology_flows() -> None:
    """注册计量状态机（幂等）。由 `register_asset_maint_flows()` 调用。"""
    register_flows(
        METROLOGY_INSTRUMENT_FLOW,
        CALIBRATION_PLAN_FLOW,
        METROLOGY_AGENCY_FLOW,
        CERT_REVIEW_FLOW,
    )
    register_metrology_b1b_flows()


# ==================== B1b：核查 / 不确定度 / 标准物质 / 强检标准 ====================

CHECK_EDIT = "asset:metrologyCheck:edit"
CHECK_CLOSE = "asset:metrologyCheck:close"
UNC_EDIT = "asset:metrologyUncertainty:edit"
CRM_EDIT = "asset:metrologyCrm:edit"
STRONG_EDIT = "asset:metrologyStrong:edit"

CHECK_TEMPLATE_FLOW = Flow(
    code="ast_check_template",
    model="CheckTemplate",
    label="期间核查模板",
    doc_no_field="template_no",
    states=("enabled", "disabled"),
    edges=(
        Edge(src="enabled", dst="disabled", action="disable", label="停用",
             label_key="asset.metrologyCheck.action.disableTemplate", perm=CHECK_EDIT),
        Edge(src="disabled", dst="enabled", action="enable", label="启用",
             label_key="asset.metrologyCheck.action.enableTemplate", perm=CHECK_EDIT),
    ),
)

CHECK_RECORD_FLOW = Flow(
    code="ast_check_record",
    model="CheckRecord",
    label="期间核查记录",
    doc_no_field="check_no",
    states=("pending", "processing", "closed"),
    edges=(
        Edge(src="pending", dst="processing", action="handle", label="开始处理",
             label_key="asset.metrologyCheck.action.handle", perm=CHECK_EDIT),
        # 关闭会写 deviation_status / close_date，由 `PUT /check-records/{id}/close` 驱动
        Edge(src="pending", dst="closed", action="close", label="闭环",
             label_key="asset.metrologyCheck.action.close", perm=CHECK_CLOSE, engine_bound=True),
        Edge(src="processing", dst="closed", action="close", label="闭环",
             label_key="asset.metrologyCheck.action.close", perm=CHECK_CLOSE, engine_bound=True),
        Edge(src="closed", dst="processing", action="reopen", label="重新处理",
             label_key="asset.metrologyCheck.action.reopen", perm=CHECK_EDIT),
    ),
)

UNCERTAINTY_FLOW = Flow(
    code="ast_uncertainty_record",
    model="UncertaintyRecord",
    label="测量不确定度",
    doc_no_field="record_no",
    states=("draft", "reviewing", "effective", "void"),
    edges=(
        Edge(src="draft", dst="reviewing", action="submit", label="提交审核",
             label_key="asset.metrologyUncertainty.action.submit", perm=UNC_EDIT),
        Edge(src="reviewing", dst="draft", action="withdraw", label="退回草稿",
             label_key="asset.metrologyUncertainty.action.withdraw", perm=UNC_EDIT),
        Edge(src="reviewing", dst="effective", action="approve", label="批准生效",
             label_key="asset.metrologyUncertainty.action.approve", perm=UNC_EDIT),
        Edge(src="draft", dst="void", action="void", label="作废",
             label_key="asset.metrologyUncertainty.action.void", perm=UNC_EDIT),
        Edge(src="reviewing", dst="void", action="void", label="作废",
             label_key="asset.metrologyUncertainty.action.void", perm=UNC_EDIT),
        Edge(src="void", dst="draft", action="restore", label="恢复草稿",
             label_key="asset.metrologyUncertainty.action.restore", perm=UNC_EDIT),
    ),
)

CRM_BATCH_FLOW = Flow(
    code="ast_crm_batch",
    model="CrmBatch",
    label="标准物质批次",
    doc_no_field="batch_no",
    states=("active", "expired", "disabled"),
    edges=(
        Edge(src="active", dst="expired", action="expire", label="标记过期",
             label_key="asset.metrologyCrm.action.expire", perm=CRM_EDIT),
        Edge(src="active", dst="disabled", action="disable", label="停用",
             label_key="asset.metrologyCrm.action.disable", perm=CRM_EDIT),
        Edge(src="expired", dst="disabled", action="disable", label="停用",
             label_key="asset.metrologyCrm.action.disable", perm=CRM_EDIT),
        Edge(src="disabled", dst="active", action="enable", label="启用",
             label_key="asset.metrologyCrm.action.enable", perm=CRM_EDIT),
    ),
)

CRM_ISSUE_FLOW = Flow(
    code="ast_crm_issue",
    model="CrmIssue",
    label="标准物质领用",
    doc_no_field="issue_no",
    states=("pending", "approved", "rejected"),
    edges=(
        # 复核会扣库存且要求复核人 ≠ 领用人，由 `POST /crm-issues/{id}/review` 驱动
        Edge(src="pending", dst="approved", action="approve", label="复核通过",
             label_key="asset.metrologyCrm.action.approve", perm=CRM_EDIT, engine_bound=True),
        Edge(src="pending", dst="rejected", action="reject", label="驳回",
             label_key="asset.metrologyCrm.action.reject", perm=CRM_EDIT, engine_bound=True),
    ),
)

STRONG_STANDARD_FLOW = Flow(
    code="ast_strong_inspect_standard",
    model="StrongInspectStandard",
    label="强检类别标准",
    doc_no_field="category_code",
    states=("enabled", "disabled"),
    edges=(
        Edge(src="enabled", dst="disabled", action="disable", label="停用",
             label_key="asset.metrologyStrong.action.disable", perm=STRONG_EDIT),
        Edge(src="disabled", dst="enabled", action="enable", label="启用",
             label_key="asset.metrologyStrong.action.enable", perm=STRONG_EDIT),
    ),
)


def register_metrology_b1b_flows() -> None:
    """注册 B1b 状态机（幂等）。由 `register_metrology_flows()` 调用。"""
    register_flows(
        CHECK_TEMPLATE_FLOW,
        CHECK_RECORD_FLOW,
        UNCERTAINTY_FLOW,
        CRM_BATCH_FLOW,
        CRM_ISSUE_FLOW,
        STRONG_STANDARD_FLOW,
    )
