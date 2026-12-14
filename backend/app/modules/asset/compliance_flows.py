"""资产合规状态机（B3，0.47.0）：检测登记 / 影响追溯 / 安装验证 / 改装单。"""

from __future__ import annotations

from app.common.transitions import Edge, Flow, register_flows

DETECTION_EDIT = "asset:metrologyDetection:edit"
IMPACT_EDIT = "asset:metrologyImpact:edit"
LIFECYCLE_EDIT = "asset:metrologyLifecycle:edit"

DETECTION_TASK_FLOW = Flow(
    code="ast_detection_task",
    model="DetectionTask",
    label="检测任务",
    doc_no_field="task_no",
    states=("open", "closed", "blocked"),
    edges=(
        Edge(
            src="open",
            dst="closed",
            action="close",
            label="关闭",
            label_key="asset.metrologyDetection.action.close",
            perm=DETECTION_EDIT,
        ),
        Edge(
            src="open",
            dst="blocked",
            action="block",
            label="标记拦截",
            label_key="asset.metrologyDetection.action.block",
            perm=DETECTION_EDIT,
        ),
        Edge(
            src="blocked",
            dst="open",
            action="reopen",
            label="重新登记",
            label_key="asset.metrologyDetection.action.reopen",
            perm=DETECTION_EDIT,
        ),
    ),
)

IMPACT_TRACE_FLOW = Flow(
    code="ast_impact_trace",
    model="ImpactTrace",
    label="影响追溯",
    doc_no_field="trace_no",
    states=("open", "closed"),
    edges=(
        Edge(
            src="open",
            dst="closed",
            action="close",
            label="判定关闭",
            label_key="asset.metrologyImpact.action.close",
            perm=IMPACT_EDIT,
            engine_bound=True,
        ),
    ),
)

INSTALL_RECORD_FLOW = Flow(
    code="ast_install_record",
    model="InstallRecord",
    label="安装验证",
    doc_no_field="install_no",
    states=("pending", "pass", "fail"),
    edges=(
        Edge(
            src="pending",
            dst="pass",
            action="pass",
            label="通过",
            label_key="asset.metrologyLifecycle.action.pass",
            perm=LIFECYCLE_EDIT,
        ),
        Edge(
            src="pending",
            dst="fail",
            action="fail",
            label="不通过",
            label_key="asset.metrologyLifecycle.action.fail",
            perm=LIFECYCLE_EDIT,
        ),
        Edge(
            src="fail",
            dst="pending",
            action="retry",
            label="重新验证",
            label_key="asset.metrologyLifecycle.action.retry",
            perm=LIFECYCLE_EDIT,
        ),
    ),
)

MODIFICATION_ORDER_FLOW = Flow(
    code="ast_modification_order",
    model="ModificationOrder",
    label="改装单",
    doc_no_field="mod_no",
    states=("draft", "approved", "doing", "done", "cancelled"),
    edges=(
        Edge(
            src="draft",
            dst="approved",
            action="approve",
            label="批准",
            label_key="asset.metrologyLifecycle.action.approve",
            perm=LIFECYCLE_EDIT,
        ),
        Edge(
            src="approved",
            dst="doing",
            action="start",
            label="开始改装",
            label_key="asset.metrologyLifecycle.action.start",
            perm=LIFECYCLE_EDIT,
        ),
        Edge(
            src="doing",
            dst="done",
            action="complete",
            label="完成",
            label_key="asset.metrologyLifecycle.action.complete",
            perm=LIFECYCLE_EDIT,
        ),
        Edge(
            src="draft",
            dst="cancelled",
            action="cancel",
            label="取消",
            label_key="asset.metrologyLifecycle.action.cancel",
            perm=LIFECYCLE_EDIT,
        ),
        Edge(
            src="approved",
            dst="cancelled",
            action="cancel",
            label="取消",
            label_key="asset.metrologyLifecycle.action.cancel",
            perm=LIFECYCLE_EDIT,
        ),
    ),
)


def register_compliance_flows() -> None:
    register_flows(
        DETECTION_TASK_FLOW,
        IMPACT_TRACE_FLOW,
        INSTALL_RECORD_FLOW,
        MODIFICATION_ORDER_FLOW,
    )
