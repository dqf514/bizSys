"""项目域的状态机声明（模型中心 0.34.0 起）。

统一状态机框架在 `app/common/transitions.py`；这里只声明**本域单据的边**，
由 `approval/wiring.py::install()` 显式幂等注册（不靠模块级 import 副作用）。

0.34.0 只有项目报价；评审 / 发运 / 结项等单据的状态机在 0.35.0 随表一起加。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from app.common.transitions import Edge, Flow, register_flows
from app.core import response as R

#: 报价驳回意见的字段名（`need` 会把它写回 `prj_quote.reject_reason`）
REJECT_REASON = "reject_reason"


def _not_self_approval(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """SoD：报价编制人不得审批自己的报价（`create_by` 是 BaseModel 的创建人列）。"""
    creator = int(getattr(obj, "create_by", 0) or 0)
    uid = int(getattr(user, "id", 0) or 0)
    if creator and uid and creator == uid:
        return "报价编制人不得审批自己的报价"
    return None


#: 项目报价：draft → approving → approved / rejected；rejected → draft（改稿）；approved → void。
#: 0.35.0 接入审批引擎后，submit / approve / reject 由 `registry.submit_flow` 与
#: `apply_result` 驱动，状态口径保持不变。
QUOTE_FLOW = Flow(
    code="prj_quote",
    model="ProjectQuote",
    label="项目报价",
    field="status",
    states=("draft", "approving", "approved", "rejected", "void"),
    doc_no_field="version_no",
    edges=(
        Edge(
            src="draft",
            dst="approving",
            action="submit",
            label="提交审批",
            label_key="project.quote.action.submit",
            perm="project:quote:submit",
        ),
        Edge(
            src="approving",
            dst="approved",
            action="approve",
            label="批准",
            label_key="project.quote.action.approve",
            perm="project:quote:approve",
            guard=_not_self_approval,
            guard_code=R.PROJECT_QUOTE_SOD,
        ),
        Edge(
            src="approving",
            dst="rejected",
            action="reject",
            label="驳回",
            label_key="project.quote.action.reject",
            perm="project:quote:approve",
            need=(REJECT_REASON,),
            need_labels={REJECT_REASON: "驳回意见"},
        ),
        Edge(
            src="rejected",
            dst="draft",
            action="revise",
            label="重新编制",
            label_key="project.quote.action.revise",
            perm="project:quote:edit",
        ),
        Edge(
            src="approved",
            dst="void",
            action="void",
            label="作废",
            label_key="project.quote.action.void",
            perm="project:quote:void",
        ),
    ),
)


def register_project_flows() -> None:
    """注册本域状态机（幂等）。由 `approval/wiring.py::install()` 调用。"""
    register_flows(QUOTE_FLOW)
