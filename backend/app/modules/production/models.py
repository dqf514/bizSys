"""智能排程域（B5 CSV 22）模型。

排程落点：方案（prd_plan，一次自动排期生成的可发布批次）+ 排程行（prd_schedule，
一个任务在一组资源上的时段占用）。

约束来源：任务上的「人 / 机 / 料 / 环」分配（task_assignment）与设备台账、
样车档案、存货库存 —— 排程求解时按资源维度做时段冲突检测。
"""

from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import BaseModel


class ProdPlan(BaseModel):
    """排程方案：一次自动排期生成的批次，人工调整后发布。

    状态机：draft（草稿，可调）→ published（已发布，占用资源）→ confirmed（已确认开工）
    ；draft / published 可 cancelled。
    """

    __tablename__ = "prd_plan"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    plan_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="方案号 PL...")
    name: Mapped[str] = mapped_column(String(128), default="", comment="方案名称", nullable=True)
    plan_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="排期基准日")
    status: Mapped[str] = mapped_column(
        String(16), default="draft", index=True, comment="draft/published/confirmed/cancelled", nullable=True
    )
    auto_generated: Mapped[int] = mapped_column(Integer, default=0, comment="是否自动生成", nullable=True)
    task_count: Mapped[int] = mapped_column(Integer, default=0, comment="排程任务数", nullable=True)
    conflict_count: Mapped[int] = mapped_column(Integer, default=0, comment="冲突行数", nullable=True)
    generated_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    generated_by_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_by_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    schedules = relationship(
        "ProdSchedule", foreign_keys="ProdSchedule.plan_id", cascade="all, delete-orphan", lazy="selectin"
    )
    # --- 模型中心扩列（0.34.0）：排程方案的项目归属与齐套检查 ---
    project_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="所属项目 prj_project.id"
    )
    check_item: Mapped[str | None] = mapped_column(Text, nullable=True, comment="齐套/产能检查项 JSON 文本")
    check_result: Mapped[str] = mapped_column(String(16), default="", comment="字典 mc_check_result（pass/fail/warn）")
    check_detail: Mapped[str | None] = mapped_column(Text, nullable=True, comment="检查明细")
    base_plan_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="修订来源方案 id")
    revision_no: Mapped[int] = mapped_column(Integer, default=1, comment="计划版本号")
    change_reason: Mapped[str] = mapped_column(String(500), default="", comment="修订原因")
    dirty_flag: Mapped[int] = mapped_column(Integer, default=0, comment="手动改过待重算 0/1")
    calendar_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True, comment="排程日历快照 JSON")


class ProdSchedule(BaseModel):
    """排程行：任务 × 资源 × 时段。

    `resource_type` 取值：equipment 设备 · person 人员 · vehicle 样车 · material 物料。
    同一资源在同一时段的占用不允许重叠 —— 发布时按 (resource_type, resource_id) 做冲突检测。
    """

    __tablename__ = "prd_schedule"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (
        # 冲突检测与产能看板都按 (resource_type, resource_id) + 时段过滤，
        # 原来只有各自的单列索引。
        Index("ix_prd_sched_res_time", "resource_type", "resource_id", "plan_start", "plan_end"),
    )

    schedule_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="排程编号 SC...")
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("prd_plan.id"), index=True)
    plan_no_text: Mapped[str] = mapped_column(String(32), default="", comment="方案号冗余", nullable=True)
    task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    task_no: Mapped[str] = mapped_column(String(32), default="", index=True, nullable=True)
    task_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    wbs_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="关联 WBS 行 prj_project_task.id"
    )
    process_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联工序 task_process.id")
    project_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    project_no: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    resource_type: Mapped[str] = mapped_column(String(16), default="equipment", index=True, nullable=True)
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    resource_code: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    resource_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    quantity: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="占用数量", nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="", nullable=True)
    plan_start: Mapped[datetime] = mapped_column(DateTime, index=True, comment="计划开始", nullable=True)
    plan_end: Mapped[datetime] = mapped_column(DateTime, index=True, comment="计划结束", nullable=True)
    duration_hours: Mapped[float] = mapped_column(Numeric(10, 2), default=0, comment="时长（小时）", nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=5, comment="优先级 1(最高)~9(最低)", nullable=True)
    seq: Mapped[int] = mapped_column(Integer, default=0, comment="方案内顺序", nullable=True)
    status: Mapped[str] = mapped_column(
        String(16),
        default="scheduled",
        index=True,
        comment="scheduled/published/confirmed/done/conflict/cancelled",
        nullable=True,
    )
    source: Mapped[str] = mapped_column(String(8), default="auto", comment="auto 自动 / manual 人工调整", nullable=True)
    conflict_reason: Mapped[str] = mapped_column(String(255), default="", comment="冲突原因", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)


class PlanRevision(BaseModel):
    """排程方案修订快照（每次手动改期/重算留存修改前后依据，只追加不覆盖）。"""

    __tablename__ = "prd_plan_revision"

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)

    plan_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="prd_plan.id")
    revision_no: Mapped[int] = mapped_column(Integer, default=1)
    change_reason: Mapped[str] = mapped_column(String(500), default="")
    snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True, comment="排程行快照 JSON")
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="")
