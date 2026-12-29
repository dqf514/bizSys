"""项目域的状态机声明（模型中心 0.34.0 起）。

统一状态机框架在 `app/common/transitions.py`；这里只声明**本域单据的边**，
由 `approval/wiring.py::install()` 显式幂等注册（不靠模块级 import 副作用）。

0.34.0 只有项目报价；0.35.0 起补评审 / 结项，并把报价的提交 / 批准 / 驳回三条边
**交给审批引擎驱动**（`engine_bound=True`）：人工流转端点会直接报 67007，
`GET …/transitions` 也不再输出它们（前端按钮由「提交审批」+ 审批中心承载）。
0.38.0 补项目发运（`SHIPMENT_FLOW`，**不接审批引擎** —— 签收即闭环）。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.transitions import Edge, Flow, register_flows
from app.core import response as R
from app.modules.project.models import ProjectReviewItem

#: 报价驳回意见的字段名（`need` 会把它写回 `prj_quote.reject_reason`）
REJECT_REASON = "reject_reason"

#: 项目生命周期状态标签 —— **单一来源**（0.39.0 起从 `project/router.py` 挪过来）。
#:
#: 项目的状态机不走 `common/transitions.py`（立项阶段由审批流程驱动、之后人工推进），
#: 所以它没有 `flow.code`、不能登记进 `modelcenter/status_canon.py::STATE_LABELS`
#: （那里要求「词表里有、状态机里没有」即报错）。但标签仍然只能有一份：
#: `project/router.py::STATUS_CN` 与模型中心 BI（`modelcenter/bi.py`）都从这里取，
#: **别再在别处抄一份**。
PROJECT_STATUS_LABELS: dict[str, str] = {
    "draft": "立项中",
    "approving": "立项审批中",
    "rejected": "立项已驳回",
    "planning": "策划中",
    "executing": "执行中",
    "accepting": "验收中",
    "closed": "已结项",
    "cancelled": "已取消",
}

#: 甘特行（WBS）状态标签 —— 同上，单一来源
TASK_STATUS_LABELS: dict[str, str] = {
    "pending": "未开始",
    "doing": "进行中",
    "done": "已完成",
    "delayed": "已延期",
}


def open_review_items(db: Session, obj: Any) -> int:
    """本轮评审下**未关闭**的意见条数（评审关闭守卫与结项门禁共用同一口径）。"""
    return int(
        db.scalar(
            select(func.count())
            .select_from(ProjectReviewItem)
            .where(ProjectReviewItem.review_id == int(getattr(obj, "id", 0) or 0), ProjectReviewItem.deleted == 0)
            .where(ProjectReviewItem.status != "closed")
        )
        or 0
    )


#: 评审结论取值（字典 `mc_review_conclusion`）；`pending` 只用于「还没关闭」
REVIEW_CONCLUSIONS = ("pass", "conditional", "fail")


def _no_open_items(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """守卫：评审意见未全部关闭不得关闭本轮评审。"""
    n = open_review_items(db, obj)
    if n > 0:
        return f"还有 {n} 条评审意见未关闭，不能关闭本轮评审"
    return None


def _conclusion_valid(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """守卫：关闭评审必须给**有效结论**（P1-8；旧实现关闭后 conclusion 仍是 pending）。"""
    value = str(values.get("conclusion") or values.get("conclusion") or "").strip()
    if value not in REVIEW_CONCLUSIONS:
        return f"关闭评审必须选择结论（{' / '.join(REVIEW_CONCLUSIONS)}）"
    return None


def _review_close_guard(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """关闭评审 = 意见全闭环 + 结论有效（两个守卫合成一个，边上只挂一个）。"""
    return _no_open_items(db, obj, user, values) or _conclusion_valid(db, obj, user, values)


#: 项目报价：draft → approving → approved / rejected；rejected → draft（改稿）；approved → void。
#:
#: **submit / approve / reject 由审批引擎驱动**（`registry` 绑定 `project_quote`）：
#: - `submit`   → `POST /project/quotes/{id}/submit` → `registry.submit_flow`；
#: - `approve`  → `apply_result` 写 `approved`，副作用在 `on_quote_approved`
#:   （SoD「编制人不得自批」在钩子里判，违规抛 99105 → 整笔审批回滚，fail-closed）；
#: - `reject`   → `apply_result` 写 `rejected`，驳回意见取审批记录里的意见。
#:
#: 这三条边仍要声明，是为了让 `flow_states` / 状态全集完整（前端状态页签按它排）。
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
            engine_bound=True,
        ),
        Edge(
            src="approving",
            dst="approved",
            action="approve",
            label="批准",
            label_key="project.quote.action.approve",
            perm="project:quote:approve",
            engine_bound=True,
        ),
        Edge(
            src="approving",
            dst="rejected",
            action="reject",
            label="驳回",
            label_key="project.quote.action.reject",
            perm="project:quote:approve",
            engine_bound=True,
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

#: 评审轮次：open → closed（关闭守卫 = 无未关闭意见）。
#: 评审意见的关闭不走状态机（独立端点，必须填关闭证据）。
REVIEW_FLOW = Flow(
    code="prj_review",
    model="ProjectReview",
    label="项目评审",
    field="status",
    states=("open", "closed"),
    edges=(
        Edge(
            src="open",
            dst="closed",
            action="close",
            label="关闭评审",
            label_key="project.review.action.close",
            perm="project:review:close",
            # 关闭必须落结论（`need` 机制会把它写回 `prj_review.conclusion`）
            need=("conclusion",),
            need_labels={"conclusion": "评审结论"},
            guard=_review_close_guard,
            guard_code=R.PROJECT_REVIEW_INVALID_STATE,
        ),
    ),
)

#: 项目结项：docs_ready → approving → archived。
#: **三条边全部由审批引擎驱动**（`registry` 绑定 `mc_project_closure`，`pass_through=False`）：
#: 结项是「资料齐套 + 评审闭环 + 发运签收」之后的正式归档动作，不允许人工直通。
#: 驳回 / 撤回都退回 `docs_ready`（重新补资料再提）。
CLOSURE_FLOW = Flow(
    code="prj_closure",
    model="ProjectClosure",
    label="项目结项",
    field="status",
    states=("docs_ready", "approving", "archived"),
    edges=(
        Edge(
            src="docs_ready",
            dst="approving",
            action="submit",
            label="提交审批",
            label_key="project.closure.action.submit",
            perm="project:closure:submit",
            engine_bound=True,
        ),
        Edge(
            src="approving",
            dst="archived",
            action="approve",
            label="批准归档",
            label_key="project.closure.action.approve",
            perm="project:closure:approve",
            engine_bound=True,
        ),
        Edge(
            src="approving",
            dst="docs_ready",
            action="reject",
            label="驳回",
            label_key="project.closure.action.reject",
            perm="project:closure:approve",
            engine_bound=True,
        ),
    ),
)


#: 项目发运（模型中心 0.38.0）：pending → shipped → signed；pending → void。
#:
#: **不接审批引擎** —— 发运是对客户的交付动作，签收即闭环；需要审批的是它之后的
#: 项目结项（`prj_closure`，其门禁 `shipment_signed` 就是读本表）。
def _shipment_readiness_guard(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """发运前齐套就绪守卫（开关 shipment.ready_gate_enabled 默认 False）。"""
    from app.modules.project.shipment_ext import shipment_ship_readiness_guard

    return shipment_ship_readiness_guard(db, obj, user, dict(values))


def _shipment_sign_guard(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """签收异常闭环与部分签收数量守卫（开关 shipment.strict_sign_gate 默认 False）。"""
    from app.modules.project.shipment_ext import shipment_sign_guard

    return shipment_sign_guard(db, obj, user, dict(values))


SHIPMENT_FLOW = Flow(
    code="prj_shipment",
    model="ProjectShipment",
    label="项目发运",
    field="status",
    states=("pending", "shipped", "signed", "void"),
    doc_no_field="shipment_no",
    edges=(
        Edge(
            src="pending",
            dst="shipped",
            action="ship",
            label="发运",
            label_key="project.shipment.action.ship",
            perm="project:shipment:ship",
            guard=_shipment_readiness_guard,
            guard_code=R.PROJECT_SHIPMENT_INVALID_STATE,
            need=("ship_date",),
            need_labels={"ship_date": "实际发运日期"},
        ),
        Edge(
            src="shipped",
            dst="signed",
            action="sign",
            label="客户签收",
            label_key="project.shipment.action.sign",
            perm="project:shipment:sign",
            guard=_shipment_sign_guard,
            guard_code=R.PROJECT_SHIPMENT_INVALID_STATE,
            need=("sign_date", "signer"),
            need_labels={"sign_date": "签收日期", "signer": "签收人"},
        ),
        Edge(
            src="pending",
            dst="void",
            action="void",
            label="作废",
            label_key="project.shipment.action.void",
            perm="project:shipment:void",
        ),
    ),
)


def register_project_flows() -> None:
    """注册本域状态机（幂等）。由 `approval/wiring.py::install()` 调用。"""
    register_flows(QUOTE_FLOW, REVIEW_FLOW, CLOSURE_FLOW, SHIPMENT_FLOW)
