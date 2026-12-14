"""资产计量与校准的状态机（B1a，0.45.0）。

三条 Flow（**只注册这三条**）：

- `ast_metrology_instrument`：计量结论 `pending / qualified / limited / stopped`；
- `ast_calibration_plan`：计划 `pending / arranged / done / overdue`；
- `ast_metrology_agency`：机构 `active / suspended / disabled`。

证书库没有 `status` 列（版本 + 结论 + `is_latest` 表达生命周期），**不注册 Flow**；
强检标准 / 豁免表有 `status` 但 B1a 不出页面，也不注册 Flow（B1b 再补）。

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


def register_metrology_flows() -> None:
    """注册计量状态机（幂等）。由 `register_asset_maint_flows()` 调用。"""
    register_flows(
        METROLOGY_INSTRUMENT_FLOW,
        CALIBRATION_PLAN_FLOW,
        METROLOGY_AGENCY_FLOW,
    )
