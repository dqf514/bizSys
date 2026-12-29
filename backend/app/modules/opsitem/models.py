"""统一运营事项模型：ops_action_item。

把缺料、待申领、待借用、计量风险、排程冲突、跨中心移交、集成异常等「需要有人盯到办完的事」
收敛到一张表，与只负责「通知送达」的 sys_notify 分工。

幂等核心：`active_key`（仅活跃状态非空 = `item_type:dedupe_key`）建唯一索引 ——
利用 MySQL 唯一索引允许多个 NULL 的特性，未关闭事项最多一条，关闭后可再次生成新事项。
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import BigInteger, DateTime, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel

ACTIVE_STATUSES = ("open", "processing", "resolved")
STATUSES = ("open", "processing", "resolved", "closed", "cancelled")


class OpsActionItem(BaseModel):
    __tablename__ = "ops_action_item"
    __table_args__ = (
        Index("uq_ops_action_item_active", "active_key", unique=True),
        Index("ix_ops_item_type_status", "item_type", "status"),
        Index("ix_ops_item_assignee_status", "assignee_id", "status"),
    )

    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=True)
    item_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="事项编号")
    item_type: Mapped[str] = mapped_column(String(32), comment="事项类型码")
    biz_type: Mapped[str] = mapped_column(String(32), default="", comment="主业务类型")
    biz_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="主业务ID")
    biz_no: Mapped[str] = mapped_column(String(64), default="", comment="主业务单号快照")
    dedupe_key: Mapped[str] = mapped_column(String(128), default="", comment="业务去重键")
    active_key: Mapped[str | None] = mapped_column(String(180), nullable=True, comment="活跃去重键(关闭置空)")
    title: Mapped[str] = mapped_column(String(255), default="")
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(16), default="normal")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    assignee_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    assignee_name: Mapped[str] = mapped_column(String(64), default="")
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    center: Mapped[str] = mapped_column(String(32), default="")
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolution: Mapped[str] = mapped_column(String(1000), default="")
    link: Mapped[str] = mapped_column(String(255), default="")
    quantity: Mapped[float | None] = mapped_column(Numeric(18, 4), nullable=True, comment="缺口/需求数量")
