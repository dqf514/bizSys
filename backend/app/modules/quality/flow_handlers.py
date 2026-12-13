"""质量体系域的**审批引擎回调**（模型中心 0.37.0）。

只有受控文件（`qms_controlled_doc`）接审批引擎，所以本文件只放两个钩子。

**为什么副作用不能挂 `DocumentStatusChanged`**：`registry.apply_result` 发布事件时用的
`biz_type` 是**绑定名**（`mc_controlled_doc`），而状态机的 `flow.code` 是
`qms_controlled_doc` —— 两个键不是一回事，订阅永远匹配不上。所以批准 / 驳回后的副作用
一律挂在 `FlowBinding.on_approved` / `on_rejected` 上。

**钩子抛异常 = 整笔审批回滚**（`apply_result` 不吞异常，审批 router 也不会 commit），
是 fail-closed 的：状态仍停在 `approving`、待办仍 pending，审批人可以重做。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.modules.modelcenter.recipients import notify_by_perm

_LINK = "/modelcenter/controlled-docs"


def on_doc_approved(db: Session, row: Any, event: Any) -> None:
    """受控文件批准：批准日期没填就补今天 + 通知文件归口人。

    批准日期只**补空**、不覆盖 —— 体系文件上写的批准日期是文控员填的权威值，
    审批通过不该改它。
    """
    if getattr(row, "approve_date", None) is None:
        row.approve_date = date.today()
        db.flush()

    doc_no = str(getattr(row, "doc_no", "") or "")
    notify_by_perm(
        db,
        "quality:doc:edit",
        f"受控文件 {doc_no} 已批准",
        f"《{getattr(row, 'doc_name', '') or '未命名'}》已批准生效，请按发放范围分发并回收旧版。",
        biz_type="qms_controlled_doc",
        biz_id=getattr(row, "id", None),
        link=_LINK,
        exclude_user_id=int(getattr(event, "operator_id", 0) or 0) or None,
        create_by=int(getattr(event, "operator_id", 0) or 0) or None,
    )


def on_doc_rejected(db: Session, row: Any, event: Any) -> None:
    """受控文件被驳回：把审批意见写回 `reject_reason`（审批引擎要求驳回必填意见）+ 通知。"""
    comment = str(getattr(event, "comment", "") or "").strip()
    if comment:
        row.reject_reason = comment[:500]
        db.flush()

    doc_no = str(getattr(row, "doc_no", "") or "")
    content = f"《{getattr(row, 'doc_name', '') or '未命名'}》被驳回"
    content += f"：{comment}" if comment else "，请查看审批意见后修改。"
    notify_by_perm(
        db,
        "quality:doc:edit",
        f"受控文件 {doc_no} 被驳回",
        content,
        biz_type="qms_controlled_doc",
        biz_id=getattr(row, "id", None),
        link=_LINK,
        exclude_user_id=int(getattr(event, "operator_id", 0) or 0) or None,
        create_by=int(getattr(event, "operator_id", 0) or 0) or None,
    )
