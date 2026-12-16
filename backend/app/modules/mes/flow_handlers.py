"""MES 执行域的**审批引擎回调**（模型中心 0.36.0）。

只有工程变更（`mes_change_request`）接审批引擎，所以本文件只放一个钩子。

**为什么副作用不能挂 `DocumentStatusChanged`**：`registry.apply_result` 发布事件时用的
`biz_type` 是**绑定名**（`mc_change_request`），而状态机的 `flow.code` 是
`mes_change_request` —— 两个键不是一回事。订阅 `DocumentStatusChanged` 会永远匹配不上。
所以变更单批准后的副作用一律挂在 `FlowBinding.on_approved` 上。

**钩子抛异常 = 整笔审批回滚**（`apply_result` 不吞异常，审批 router 也不会 commit），
是 fail-closed 的：状态仍停在 `approving`、待办仍 pending，审批人可以重做。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.events import DocumentStatusChanged, publish
from app.modules.mes.models import WorkOrder
from app.modules.modelcenter.recipients import notify_by_role

#: 变更批准后要通知的岗位（`mc_*` 角色由 0.34.0 种子建好，**不建用户** —— 管理员自行绑定）
ROLE_PM = "mc_pm"
ROLE_EQUIPMENT = "mc_equipment"

#: 变更批准后需要打异常标记的在制工单状态
IMPACTED_WORK_ORDER_STATUSES = ("pending", "in_progress")

_LINK = "/modelcenter/change-requests"


def on_change_approved(db: Session, row: Any, event: Any) -> None:
    """工程变更审批通过：同项目在制工单打异常标记，**在制（in_progress）的直接冻结** + 通知。

    口径：只动 `status ∈ {pending, in_progress}` 且 `anomaly_flag != 'yes'` 的工单 ——
    已完工 / 已冻结的不追溯，已标记过的不重复处理（重放同一事件不会二次置标）。

    FB202612150013：ECN 此前「仅供参考」——批准后只打标记，在制工单照常开工，
    极易按旧数模铣废模型。现在 in_progress 一律置 `frozen`（状态机既有状态：
    冻结后禁编辑/删除 + `refs` 阻断引用），并发 `DocumentStatusChanged` 让既有
    `_on_work_order_frozen` 订阅去通知。`pending` 工单尚未领料开工，维持打标记
    （状态机没有 pending→frozen 边，开工前复核由标记 + 通知承担）。
    """
    operator_id = int(getattr(event, "operator_id", 0) or 0)
    project_no = str(getattr(row, "project_no", "") or "")

    impacted = 0
    frozen = 0
    if project_no:
        orders = db.scalars(
            select(WorkOrder).where(
                WorkOrder.project_no == project_no,
                WorkOrder.status.in_(IMPACTED_WORK_ORDER_STATUSES),
                WorkOrder.anomaly_flag != "yes",
                WorkOrder.deleted == 0,
            )
        ).all()
        change_no = str(getattr(row, "change_no", "") or "")
        summary = str(getattr(row, "change_content", "") or "").strip()
        reason = f"{change_no}：{summary[:60]}" if summary else f"{change_no} 已批准，请复核"
        for wo in orders:
            wo.anomaly_flag = "yes"
            # P1-9：只打标记不写原因，现场不知道「为什么异常」；把变更单号与摘要写进 hold_reason
            wo.hold_reason = reason[:500]
            wo.version = (wo.version or 0) + 1
            if wo.status == "in_progress":
                wo.status = "frozen"
                publish(
                    DocumentStatusChanged(
                        biz_type="mes_work_order",
                        biz_id=wo.id,
                        doc_label=wo.work_order_no,
                        from_status="in_progress",
                        to_status="frozen",
                        operator_id=operator_id,
                        db=db,
                    )
                )
                frozen += 1
            impacted += 1
        db.flush()

    change_no = str(getattr(row, "change_no", "") or "")
    content = f"工程变更 {change_no}（项目 {project_no or '未指定'}）已批准"
    if impacted:
        content += f"，同项目 {impacted} 张在制工单已标记异常"
        if frozen:
            content += f"（其中 {frozen} 张已自动冻结，复核刀路与程序前不得开工）"
        content += "，请复核"
    else:
        content += "，当前没有需要标记的在制工单"

    notify_by_role(
        db,
        ROLE_PM,
        f"工程变更 {change_no} 已批准",
        content,
        biz_type="mes_change_request",
        biz_id=getattr(row, "id", None),
        link=_LINK,
        exclude_user_id=operator_id or None,
        create_by=operator_id or None,
    )
    notify_by_role(
        db,
        ROLE_EQUIPMENT,
        f"工程变更 {change_no} 已批准",
        "变更可能影响在用机台程序与工装，请确认是否需要重新校验。",
        biz_type="mes_change_request",
        biz_id=getattr(row, "id", None),
        link=_LINK,
        exclude_user_id=operator_id or None,
        create_by=operator_id or None,
    )


def on_change_rejected(db: Session, row: Any, event: Any) -> None:
    """变更被驳回：把审批意见写回 `reject_reason`（审批引擎要求驳回必填意见）。"""
    comment = str(getattr(event, "comment", "") or "").strip()
    if comment:
        row.reject_reason = comment[:500]
        db.flush()
