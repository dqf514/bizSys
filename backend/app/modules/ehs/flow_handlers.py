"""EHS 域的**审批引擎回调**（模型中心 0.38.0）。

只有销毁单（`ehs_destroy_record`）接审批引擎，所以本文件只放两个钩子。

**为什么副作用不能挂 `DocumentStatusChanged`**：`registry.apply_result` 发布事件时用的
`biz_type` 是**绑定名**（`mc_destroy_record`），而状态机的 `flow.code` 是
`ehs_destroy_record` —— 两个键不是一回事，订阅永远匹配不上。所以批准 / 驳回后的副作用
一律挂在 `FlowBinding.on_approved` / `on_rejected` 上。

**钩子抛异常 = 整笔审批回滚**（`apply_result` 不吞异常，审批 router 也不会 commit），
是 fail-closed 的：状态仍停在 `approving`、待办仍 pending，审批人可以重做。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.modules.modelcenter.recipients import notify_by_perm

_LINK = "/modelcenter/destroy-records"


def on_destroy_approved(db: Session, row: Any, event: Any) -> None:
    """销毁单批准：通知有「执行销毁」权限的人去现场执行。

    **不自动销毁** —— 批准只是许可，实际销毁必须有人登记见证人后走「执行销毁」边
    （`ehs/guards.py::witness_required`），这样不可逆动作永远留有执行人与见证人。
    """
    destroy_no = str(getattr(row, "destroy_no", "") or "")
    notify_by_perm(
        db,
        "ehs:destroy:execute",
        f"销毁单 {destroy_no} 已批准",
        f"销毁对象「{getattr(row, 'object_ref', '') or '未填'}」已获批，请登记见证人后执行销毁。",
        biz_type="ehs_destroy_record",
        biz_id=getattr(row, "id", None),
        link=_LINK,
        exclude_user_id=int(getattr(event, "operator_id", 0) or 0) or None,
        create_by=int(getattr(event, "operator_id", 0) or 0) or None,
    )


def on_destroy_rejected(db: Session, row: Any, event: Any) -> None:
    """销毁单被驳回：把审批意见写回 `reject_reason`（审批引擎要求驳回必填意见）+ 通知。"""
    comment = str(getattr(event, "comment", "") or "").strip()
    if comment:
        row.reject_reason = comment[:500]
        db.flush()

    destroy_no = str(getattr(row, "destroy_no", "") or "")
    content = f"销毁对象「{getattr(row, 'object_ref', '') or '未填'}」被驳回"
    content += f"：{comment}" if comment else "，请查看审批意见后修改。"
    notify_by_perm(
        db,
        "ehs:destroy:edit",
        f"销毁单 {destroy_no} 被驳回",
        content,
        biz_type="ehs_destroy_record",
        biz_id=getattr(row, "id", None),
        link=_LINK,
        exclude_user_id=int(getattr(event, "operator_id", 0) or 0) or None,
        create_by=int(getattr(event, "operator_id", 0) or 0) or None,
    )
