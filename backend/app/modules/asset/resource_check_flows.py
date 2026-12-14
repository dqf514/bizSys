"""资源扫码盘点的状态机（B5，0.48.0）。

一条 Flow：`ast_resource_check`（`draft → counting → done`）。

口径：

- **建单即快照**（明细行在 `draft` 就落库），之后范围不可改；`counting` 期间才允许扫码；
- `done` 的副作用（写资源生命周期事件 + 通知）**挂在 `modelcenter/wiring.py` 的
  `DocumentStatusChanged` 订阅上**（写库 → critical），不写在流转端点里 ——
  否则「人工流转端点」与「业务动作」会分叉成两套口径；
- 状态值一律英文码，中文标签在 `modelcenter/status_canon.py::STATE_LABELS`。
"""

from __future__ import annotations

from app.common.transitions import Edge, Flow, register_flows

START = "asset:resourceCheck:start"
FINISH = "asset:resourceCheck:finish"

RESOURCE_CHECK_FLOW = Flow(
    code="ast_resource_check",
    model="ResourceCheck",
    label="资源盘点单",
    doc_no_field="check_no",
    states=("draft", "counting", "done"),
    edges=(
        Edge(
            src="draft",
            dst="counting",
            action="start",
            label="开始盘点",
            label_key="asset.resourceCheck.action.start",
            perm=START,
        ),
        Edge(
            src="counting",
            dst="done",
            action="finish",
            label="结盘",
            label_key="asset.resourceCheck.action.finish",
            perm=FINISH,
        ),
    ),
)


def register_resource_check_flows() -> None:
    """注册资源盘点状态机（幂等）。由 `asset/flows.py::register_asset_maint_flows()` 调用。"""
    register_flows(RESOURCE_CHECK_FLOW)
