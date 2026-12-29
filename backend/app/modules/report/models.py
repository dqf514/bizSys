"""报告单表 `rpt_report`（文件实体 0.30.0 起并入全站统一附件表 `sys_attachment`，`domain='report'`）。

`file_id` / `pdf_file_id` 仍存**附件 id**（域内 id，迁移时原样保留）：
原件 / 转换后的 PDF / 签章后的 PDF 各占统一附件表的一行，`category` 区分
（`source` / `pdf` / `sealed`）。
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import BigInteger, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class Report(BaseModel):
    """报告：uploaded 已上传待审 → approving 审批中 → approved 批准通过 → sealed 签章完成；rejected 已驳回。"""

    __tablename__ = "rpt_report"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (Index("ix_rpt_report_status_update_time", "status", "update_time"),)

    report_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="报告编号 BG...（取自条目）")
    task_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="task_task.id")
    task_item_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="task_item.id（一条目一未删报告）")
    file_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="原件 sys_attachment.id（domain=report）")
    file_name: Mapped[str] = mapped_column(String(255), default="", comment="原件文件名冗余")
    status: Mapped[str] = mapped_column(
        String(16), default="uploaded", index=True, comment="uploaded/approving/approved/rejected/sealed"
    )
    pdf_file_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, comment="转换后 / 签章后 PDF 的 sys_attachment.id"
    )
    has_subcontract: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False, comment="报告含分包 0/1")
    subcontract_note: Mapped[str] = mapped_column(String(1000), default="", comment="分包声明文本（签章前写 PDF）")
    seal_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="签章人")
    seal_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="签章时间")
    # —— B9 签章密码学绑定 + 三级审核角色 ——
    seal_by_name: Mapped[str] = mapped_column(String(64), default="", comment="签章人姓名")
    seal_content_hash: Mapped[str] = mapped_column(
        String(64), default="", comment="签章内容哈希（最终 PDF + 单号 + 条目 + 结论）"
    )
    seal_signature: Mapped[str] = mapped_column(String(64), default="", comment="签章签名（HMAC-SHA256）")
    seal_alg: Mapped[str] = mapped_column(String(16), default="", comment="签名算法")
    preparer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="编制人 id")
    preparer_name: Mapped[str] = mapped_column(String(64), default="", comment="编制人姓名")
    reviewer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="复核人 id")
    reviewer_name: Mapped[str] = mapped_column(String(64), default="", comment="复核人姓名")
    approver_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="批准人 id")
    approver_name: Mapped[str] = mapped_column(String(64), default="", comment="批准人姓名")
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    conclusion: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="结论与不确定度段（AI 草稿人工采用后落库）"
    )
    approval_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="最近一次签批审批实例"
    )
    seal_flow_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="用章申请审批实例 approval_instance.id"
    )
