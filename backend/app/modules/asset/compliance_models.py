"""资产合规（B3，0.47.0）：检测登记 / 影响追溯 / 安装验证 / 改装单。

- `ast_detection_task`：登记「哪台设备何时出了哪份报告」，登记即**合规拦截点**；
- `ast_impact_trace` / `ast_impact_trace_item`：设备异常 → 受影响报告 + 结论；
- `ast_install_record`：IQ / OQ / PQ 安装验证；
- `ast_modification_order`：改装单（draft→approved→doing→done）。
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import BigInteger, Date, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class DetectionTask(BaseModel):
    """检测任务 / 报告登记（`ast_detection_task`）。单号 `DT` 取号。"""

    __tablename__ = "ast_detection_task"
    __table_args__ = (UniqueConstraint("task_no", "deleted", name="uq_ast_detection_task_no"),)

    task_no: Mapped[str] = mapped_column(String(60), index=True, comment="检测任务号 DT-…")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="ast_resource.id")
    resource_code: Mapped[str] = mapped_column(String(64), default="", index=True, comment="资源编码冗余")
    resource_name: Mapped[str] = mapped_column(String(128), default="", comment="资源名称冗余")
    project: Mapped[str] = mapped_column(String(200), default="", comment="项目/委托")
    param_scope: Mapped[str] = mapped_column(String(200), default="", comment="本次使用参数 参数=值;…")
    started_at: Mapped[date | None] = mapped_column(Date, nullable=True, comment="开始日期")
    ended_at: Mapped[date | None] = mapped_column(Date, nullable=True, comment="结束日期")
    report_no: Mapped[str] = mapped_column(String(60), default="", index=True, comment="报告号")
    status: Mapped[str] = mapped_column(
        String(16), default="open", index=True, comment="open/closed/blocked"
    )
    block_reason: Mapped[str] = mapped_column(String(300), default="", comment="拦截原因")
    created_by_name: Mapped[str] = mapped_column(String(64), default="", comment="登记人")
    remark: Mapped[str] = mapped_column(String(300), default="")


class ImpactTrace(BaseModel):
    """影响追溯（`ast_impact_trace`）。单号 `YX` 取号。"""

    __tablename__ = "ast_impact_trace"
    __table_args__ = (UniqueConstraint("trace_no", "deleted", name="uq_ast_impact_trace_no"),)

    trace_no: Mapped[str] = mapped_column(String(60), index=True, comment="追溯单号 YX-…")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="ast_resource.id")
    resource_code: Mapped[str] = mapped_column(String(64), default="", index=True, comment="资源编码冗余")
    resource_name: Mapped[str] = mapped_column(String(128), default="", comment="资源名称冗余")
    source_type: Mapped[str] = mapped_column(String(16), default="other", comment="fault/check/nonconformity/other")
    source_ref: Mapped[str] = mapped_column(String(64), default="", comment="来源单号")
    window_from: Mapped[date | None] = mapped_column(Date, nullable=True, comment="影响窗口起")
    window_to: Mapped[date | None] = mapped_column(Date, nullable=True, comment="影响窗口止")
    owner: Mapped[str] = mapped_column(String(64), default="", comment="负责人")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True, comment="open/closed")
    conclusion: Mapped[str] = mapped_column(
        String(16), default="", index=True, comment="no_impact/remeasure/partial"
    )
    affected_reports: Mapped[str | None] = mapped_column(Text, nullable=True, comment="受影响报告（逗号）")
    remark: Mapped[str] = mapped_column(String(300), default="")


class ImpactTraceItem(BaseModel):
    """影响追溯明细（逐报告判定）。"""

    __tablename__ = "ast_impact_trace_item"

    trace_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_impact_trace.id")
    report_no: Mapped[str] = mapped_column(String(60), default="", index=True, comment="报告号")
    task_no: Mapped[str] = mapped_column(String(60), default="", comment="检测任务号")
    decision: Mapped[str] = mapped_column(
        String(16), default="pending", index=True, comment="pending/affected/unaffected"
    )
    remark: Mapped[str] = mapped_column(String(255), default="")


class InstallRecord(BaseModel):
    """安装验证 IQ / OQ / PQ（`ast_install_record`）。单号 `AZ` 取号。"""

    __tablename__ = "ast_install_record"
    __table_args__ = (UniqueConstraint("install_no", "deleted", name="uq_ast_install_record_no"),)

    install_no: Mapped[str] = mapped_column(String(60), index=True, comment="验证单号 AZ-…")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="ast_resource.id")
    resource_code: Mapped[str] = mapped_column(String(64), default="", index=True, comment="资源编码冗余")
    resource_name: Mapped[str] = mapped_column(String(128), default="", comment="资源名称冗余")
    stage: Mapped[str] = mapped_column(String(8), default="IQ", comment="IQ/OQ/PQ")
    plan_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="计划日期")
    execute_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="执行日期")
    conclusion: Mapped[str] = mapped_column(
        String(16), default="pending", index=True, comment="pending/pass/fail"
    )
    #: 状态机列（`out_base` / Ledger counts 依赖 `status`）；与 `conclusion` 同值
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="pending/pass/fail")
    report_no: Mapped[str] = mapped_column(String(120), default="", comment="验证报告号")
    content: Mapped[str | None] = mapped_column(Text, nullable=True, comment="验证内容")
    executed_by: Mapped[str] = mapped_column(String(64), default="", comment="执行人")
    reviewed_by: Mapped[str] = mapped_column(String(64), default="", comment="复核人")
    reviewed_at: Mapped[date | None] = mapped_column(Date, nullable=True, comment="复核日期")
    remark: Mapped[str] = mapped_column(String(300), default="")


class ModificationOrder(BaseModel):
    """改装单（`ast_modification_order`）。单号 `GG` 取号。"""

    __tablename__ = "ast_modification_order"
    __table_args__ = (UniqueConstraint("mod_no", "deleted", name="uq_ast_modification_order_no"),)

    mod_no: Mapped[str] = mapped_column(String(60), index=True, comment="改装单号 GG-…")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="ast_resource.id")
    resource_code: Mapped[str] = mapped_column(String(64), default="", index=True, comment="资源编码冗余")
    resource_name: Mapped[str] = mapped_column(String(128), default="", comment="资源名称冗余")
    reason: Mapped[str] = mapped_column(String(300), default="", comment="改装原因")
    content: Mapped[str | None] = mapped_column(Text, nullable=True, comment="改装内容")
    plan_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="计划日期")
    complete_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="完成日期")
    approver: Mapped[str] = mapped_column(String(64), default="", comment="批准人")
    status: Mapped[str] = mapped_column(
        String(16), default="draft", index=True, comment="draft/approved/doing/done/cancelled"
    )
    remark: Mapped[str] = mapped_column(String(300), default="")
