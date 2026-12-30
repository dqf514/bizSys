"""项目管理域（B5 CSV 31）模型。

项目（prj_project）+ 项目任务（prj_project_task）。项目任务可以挂接已有业务任务
（task_task.id），也可以是纯项目内节点（里程碑 / 阶段）。甘特图数据由项目任务
的起止日期与进度直接推导。

模型中心（0.34.0 起）在本域新增四张表：**项目报价**（prj_quote，独立于销售域的
`sales_quotation`）、**工时费率卡**（prj_rate_card）、**工艺模板**（prj_process_template /
prj_process_template_item），并给项目与项目任务扩了模型中心需要的列（保密等级 / 项目类型 /
预算工时 / 当前版本 / WBS 编码 / 阶段 / 关键路径 / 门禁 / 自动单据）。
"""

from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AppendOnlyModel, BaseModel


class Project(BaseModel):
    """项目：大型项目全生命周期。

    状态机：draft 立项 → planning 策划（排程中）→ executing 执行中 →
    accepting 验收中 → closed 已结项；draft / planning / executing 可 cancelled。
    """

    __tablename__ = "prj_project"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    project_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="项目编号 PJ...")
    name: Mapped[str] = mapped_column(String(255), index=True, comment="项目名称", nullable=True)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="", index=True, nullable=True)
    contract_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    contract_no: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    manager_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="项目经理")
    manager_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="计划开始")
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="计划完成")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, nullable=True)
    flow_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="立项审批实例 approval_instance.id"
    )
    progress: Mapped[int] = mapped_column(Integer, default=0, comment="整体进度百分比", nullable=True)
    budget_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="预算金额")
    actual_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="实际发生额")
    description: Mapped[str] = mapped_column(Text, default="", comment="项目说明", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    # --- 模型中心扩列（0.34.0） ---
    # 合同金额 / 合同日期刻意不加列：由 ctr_contract 派生，不双写（重复真相裁定）。
    secrecy_level: Mapped[str] = mapped_column(String(16), default="", comment="字典 mc_secrecy_level")
    project_type: Mapped[str] = mapped_column(
        String(32), default="", index=True, comment="字典 mc_project_type（clay_full/showcar_mod/prototype_part）"
    )
    budget_man_hour: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="预算人工工时（人时）")
    budget_cnc_hour: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="预算 CNC 工时（机时）")
    current_revision: Mapped[str] = mapped_column(String(32), default="R0", comment="当前数模/方案版本号")
    tasks = relationship(
        "ProjectTask", foreign_keys="ProjectTask.project_id", cascade="all, delete-orphan", lazy="selectin"
    )


class ProjectTask(BaseModel):
    """项目任务（甘特行）：可挂接业务任务，也可作为项目内阶段 / 里程碑。"""

    __tablename__ = "prj_project_task"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    project_id: Mapped[int] = mapped_column(ForeignKey("prj_project.id"), index=True)
    task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联 task_task.id")
    task_no: Mapped[str] = mapped_column(String(32), default="", index=True, nullable=True)
    task_name: Mapped[str] = mapped_column(String(255), default="", nullable=True)
    seq: Mapped[int] = mapped_column(Integer, default=1, comment="序号 / 排序", nullable=True)
    group_code: Mapped[str] = mapped_column(
        String(32), default="", index=True, comment="任务分组：sim/model/test/outsource", nullable=True
    )
    owner_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    owner_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    progress: Mapped[int] = mapped_column(Integer, default=0, comment="进度百分比", nullable=True)
    milestone: Mapped[int] = mapped_column(Integer, default=0, comment="是否里程碑", nullable=True)
    weight: Mapped[float] = mapped_column(Numeric(8, 2), default=0, comment="权重（进度加权）", nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="pending", index=True, comment="pending/doing/done/delayed", nullable=True
    )
    depends_on: Mapped[str] = mapped_column(String(255), default="", comment="前置项目任务 id，逗号分隔", nullable=True)
    source: Mapped[str] = mapped_column(
        String(8), default="manual", comment="auto 自动生成 / manual 手工", nullable=True
    )
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    # --- 模型中心扩列（0.34.0）：WBS 语义 ---
    wbs_code: Mapped[str] = mapped_column(String(32), default="", index=True, comment="WBS 编码（如 0100）")
    phase: Mapped[str] = mapped_column(String(32), default="", comment="字典 mc_phase（设计/加工/评审/发运）")
    is_critical: Mapped[int] = mapped_column(Integer, default=0, comment="关键路径 0/1")
    gate: Mapped[int] = mapped_column(Integer, default=0, comment="门禁节点 0/1（门禁行同时是里程碑）")
    auto_docs: Mapped[str] = mapped_column(
        String(255), default="", comment="该行完工时自动生成的单据类型，逗号分隔（work_order/inspection/shipment）"
    )
    template_code: Mapped[str] = mapped_column(String(32), default="", comment="来源工艺模板 code（手工行为空）")
    actual_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="实际完成日期")
    # --- 工序流转（0.51.0，对齐塑车云脑 WBS 行：接收 / 提交 / 回退）---
    actual_man_hours: Mapped[float] = mapped_column(Numeric(10, 2), default=0, comment="实际人员工时（h，提交时累加）")
    actual_cnc_hours: Mapped[float] = mapped_column(Numeric(10, 2), default=0, comment="实际设备工时（h，提交时累加）")
    last_progress_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="最近一次进度更新时间")
    last_progress_by: Mapped[str] = mapped_column(String(64), default="", comment="最近一次进度更新人")
    # --- 工时日报建议工时（0.55.0）：管理员 / 项目经理可改 ---
    suggested_man_hours: Mapped[float] = mapped_column(
        Numeric(10, 2), default=0, comment="建议人员工时（h，工时日报展示）"
    )
    suggested_cnc_hours: Mapped[float] = mapped_column(
        Numeric(10, 2), default=0, comment="建议设备工时（h，工时日报展示）"
    )


class ProjectQuote(BaseModel):
    """项目报价（模型中心 0.34.0）。

    **与销售域的 `sales_quotation` 是两回事**：销售报价面向客户（打印 / 邮件 / AI 辅助），
    项目报价面向内部（费率卡驱动、挂项目、接评审与成本归集、自带「编制人不得自批」）。
    本轮已拍板新建本表，**不碰** `sales_quotation`。

    合计口径（与规格一致，前端不另算）：
    ``total = (labor_hours + fixture_hours + part_hours) × rate_labor + cnc_hours × rate_cnc
    + material_cost + outsourced_cost + other_cost``

    状态机见 `project/flows.py::QUOTE_FLOW`（draft → approving → approved / rejected，
    approved → void）。版本号唯一性**由 service 校验**（不建 DB 唯一键，软删后同版本可重建）。
    """

    __tablename__ = "prj_quote"

    project_id: Mapped[int] = mapped_column(ForeignKey("prj_project.id"), index=True, comment="所属项目")
    project_no: Mapped[str] = mapped_column(String(32), default="", comment="项目编号冗余")
    project_name: Mapped[str] = mapped_column(String(255), default="", comment="项目名称冗余")
    version_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="报价版本号（如 V1）")
    labor_hours: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="手工工时（人时）")
    cnc_hours: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="CNC 工时（机时）")
    fixture_hours: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="改制工位工时（人时）")
    part_hours: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="样件工序工时（人时）")
    rate_labor: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="人时费率（元/时）")
    rate_cnc: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="机时费率（元/时）")
    material_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0, comment="材料费")
    outsourced_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0, comment="外协费")
    other_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0, comment="其他费用")
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, comment="合计（服务端算，不信前端）")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, comment="见 QUOTE_FLOW")
    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="备注")
    create_by_name: Mapped[str] = mapped_column(String(64), default="", comment="编制人姓名冗余")
    approved_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="审批人 sys_user.id")
    approved_by_name: Mapped[str] = mapped_column(String(64), default="", comment="审批人姓名冗余")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="审批时间")
    reject_reason: Mapped[str] = mapped_column(String(500), default="", comment="驳回意见（reject 边必填）")
    flow_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="审批实例 approval_instance.id（0.35.0 接入审批引擎）"
    )


class RateCard(BaseModel):
    """工时费率卡（模型中心 0.34.0）：按「类别 + 工种/设备」配元/小时，用于工时成本折算。

    - 类别 `person` / `equipment`（英文码，中文标签走字典 `mc_rate_category`）。
    - **目录是派生的**：费率卡的可选条目 = 工艺模板工序上的工种/设备清单
      （`project/work_catalog.py`），本表只存「已配置」的行；未配置 = 没有行。
    - 唯一键 `(category, name, deleted)` 且 `prj_rate_card` 已登记进
      `recycle.DELETED_AS_ID_TABLES` —— 软删时 `deleted` 写自身 id，同名可重建。
    """

    __tablename__ = "prj_rate_card"
    __table_args__ = (UniqueConstraint("category", "name", "deleted", name="uq_prj_rate_card_category_name"),)

    category: Mapped[str] = mapped_column(String(16), default="", index=True, comment="person/equipment")
    name: Mapped[str] = mapped_column(String(100), default="", index=True, comment="工种 / 设备名称")
    hour_rate: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="小时费率（元/h）")
    note: Mapped[str] = mapped_column(String(200), default="", comment="备注")


class ProcessTemplate(BaseModel):
    """工艺模板（模型中心 0.34.0）：一类项目的标准 WBS 工序清单。

    三个内置模板由种子写入（`init_data.py::_seed_process_templates`，逐行抄自规格的
    甘特模板，**不推断**）：`clay_full` 整车油泥模型制作（12 行）/ `showcar_mod` 展车改制（11 行）/
    `prototype_part` 样件制作（9 行）。
    """

    __tablename__ = "prj_process_template"

    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="模板 code")
    name: Mapped[str] = mapped_column(String(64), default="", comment="模板名称")
    project_type: Mapped[str] = mapped_column(String(32), default="", comment="字典 mc_project_type")
    item_count: Mapped[int] = mapped_column(Integer, default=0, comment="工序行数（冗余）")
    fixed_days: Mapped[int] = mapped_column(Integer, default=0, comment="固定工期合计（天）")
    remark: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(16), default="enabled", index=True, comment="enabled/disabled")

    items = relationship(
        "ProcessTemplateItem",
        foreign_keys="ProcessTemplateItem.template_id",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="ProcessTemplateItem.seq",
    )


class ProcessTemplateItem(BaseModel):
    """工艺模板工序行。

    `days` = 固定工期；`days=0` 的行按 `weight` 分摊剩余工期（与规格的 `_durations` 口径一致，
    排期算法在 0.35.0 的 `project/gantt.py` 落地）。`work_catalog` 是该工序可填报的
    工种/设备清单（JSON 文本 `[{"name":…,"category":"person|equipment"}]`），费率卡目录由它派生。
    """

    __tablename__ = "prj_process_template_item"

    template_id: Mapped[int] = mapped_column(ForeignKey("prj_process_template.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=1, comment="序号")
    code: Mapped[str] = mapped_column(String(32), default="", comment="WBS 编码（如 0100）")
    name: Mapped[str] = mapped_column(String(128), default="", comment="工序名称")
    days: Mapped[int] = mapped_column(Integer, default=0, comment="固定工期（天，0=按权重分摊）")
    weight: Mapped[float] = mapped_column(Numeric(8, 2), default=1, comment="分摊权重")
    depends_on: Mapped[str] = mapped_column(String(255), default="", comment="前置 WBS 编码，逗号分隔")
    is_critical: Mapped[int] = mapped_column(Integer, default=0, comment="关键路径 0/1")
    gate: Mapped[int] = mapped_column(Integer, default=0, comment="门禁 0/1")
    phase: Mapped[str] = mapped_column(String(32), default="", comment="字典 mc_phase")
    auto_docs: Mapped[str] = mapped_column(String(255), default="", comment="自动单据类型，逗号分隔")
    task_type: Mapped[str] = mapped_column(String(32), default="", comment="生成任务的任务类型(空按模板默认)")
    biz_block: Mapped[str] = mapped_column(String(32), default="", comment="生成任务的业务板块")
    center: Mapped[str] = mapped_column(String(32), default="", comment="生成任务的归属中心(字典 biz_center)")
    work_catalog: Mapped[str | None] = mapped_column(Text, nullable=True, comment="工种/设备清单 JSON 文本")


# ---------------- 模型中心（0.35.0）：评审 / 进度日志 / 成本归集 / 结项 ----------------


class ProjectReview(BaseModel):
    """项目评审轮次（模型中心 0.35.0）。

    一轮评审 = 一次内部评审会（可挂在某个 WBS 节点上）。**意见未全部关闭不得关闭本轮**
    （`REVIEW_FLOW` 的 `close` 边守卫，违规报 `PROJECT_REVIEW_INVALID_STATE`）。
    状态机见 `project/flows.py::REVIEW_FLOW`（`open → closed`）。

    唯一键 `(project_id, round_no, deleted)` 且已登记 `recycle.DELETED_AS_ID_TABLES` ——
    软删时 `deleted` 写自身 id，同项目同轮次可重建。
    """

    __tablename__ = "prj_review"
    __table_args__ = (UniqueConstraint("project_id", "round_no", "deleted", name="uq_prj_review_project_round"),)

    project_id: Mapped[int] = mapped_column(ForeignKey("prj_project.id"), index=True, comment="所属项目")
    project_no: Mapped[str] = mapped_column(String(32), default="", comment="项目编号冗余")
    round_no: Mapped[int] = mapped_column(Integer, default=1, comment="评审轮次（同项目内唯一）")
    revision: Mapped[str] = mapped_column(String(32), default="", comment="评审对象版本号（R0 / R1 …）")
    title: Mapped[str] = mapped_column(String(255), default="", comment="评审主题")
    wbs_code: Mapped[str] = mapped_column(String(32), default="", comment="关联 WBS 编码（可空 = 整项目评审）")
    review_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="评审日期")
    participants: Mapped[str] = mapped_column(String(500), default="", comment="参与人（姓名，逗号分隔）")
    customer_participants: Mapped[str] = mapped_column(
        String(500), default="", server_default="", comment="客户方参与人（姓名，逗号分隔）"
    )
    internal_participant_ids: Mapped[str] = mapped_column(
        String(500), default="", server_default="", comment="HMVIC 内部参与人 sys_user.id CSV"
    )
    conclusion: Mapped[str] = mapped_column(
        String(16),
        default="",
        index=True,
        comment="评审结论：空 = 未关闭；关闭时必填 pass/conditional/fail（字典 mc_review_conclusion）",
    )
    status: Mapped[str] = mapped_column(String(16), default="open", index=True, comment="open/closed，见 REVIEW_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="关闭时间")
    closed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关闭人 sys_user.id")
    closed_by_name: Mapped[str] = mapped_column(String(64), default="")

    items = relationship(
        "ProjectReviewItem",
        foreign_keys="ProjectReviewItem.review_id",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="ProjectReviewItem.id",
    )


class ProjectReviewItem(BaseModel):
    """评审意见（模型中心 0.35.0）。

    意见是评审的**闭环单元**：关闭意见必须填关闭证据（`close_evidence`），
    关闭证据同时是「意见未关闭不得关闭轮次」的判定依据来源。
    """

    __tablename__ = "prj_review_item"

    review_id: Mapped[int] = mapped_column(ForeignKey("prj_review.id"), index=True, comment="所属评审轮次")
    project_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="项目 id 冗余（跨轮次按项目查）")
    part_location: Mapped[str] = mapped_column(String(128), default="", comment="部位 / 区域")
    view_name: Mapped[str] = mapped_column(String(64), default="", comment="视图 / 视角")
    description: Mapped[str] = mapped_column(Text, default="", comment="意见描述", nullable=True)
    owner_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="责任人 sys_user.id")
    owner_name: Mapped[str] = mapped_column(String(64), default="")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="整改期限")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True, comment="open/closed")
    close_evidence: Mapped[str] = mapped_column(String(500), default="", comment="关闭证据（关闭时必填）")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    closed_by_name: Mapped[str] = mapped_column(String(64), default="")


class ProjectTaskProgressLog(BaseModel):
    """WBS 进度日志（模型中心 0.35.0）。

    项目任务（甘特行）的每次进度变更留一条轨迹：改前 / 改后 / 实际完成日期 / 操作人。
    进度本身仍是 `prj_project_task.progress`（**单一真相**），本表只是审计轨迹 ——
    项目整体进度仍走 `project/service.py::recompute_progress` 的加权实现。
    """

    __tablename__ = "prj_task_progress_log"

    project_task_id: Mapped[int] = mapped_column(ForeignKey("prj_project_task.id"), index=True, comment="甘特行 id")
    project_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="项目 id 冗余")
    wbs_code: Mapped[str] = mapped_column(String(32), default="", comment="WBS 编码冗余")
    progress_before: Mapped[int] = mapped_column(Integer, default=0, comment="变更前进度")
    progress_after: Mapped[int] = mapped_column(Integer, default=0, comment="变更后进度")
    actual_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="实际完成日期")
    note: Mapped[str] = mapped_column(String(500), default="", comment="说明")
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="")


class ProjectCostLedger(BaseModel):
    """项目成本归集台账（模型中心 0.35.0）。

    **永不与 `fin_settlement` 合并**（成本是内部口径，结算单是对客户口径）。
    `source_type` 记录这条成本从哪来：
    `quote`（报价通过后的预算基线）/ `timesheet`（工时填报）/ `work_order`（工单）/ `outsourcing`（外协）/
    `manual`（人工录入）。工时类成本 = 工时 × 费率卡，由归集端点按费率卡折算后落一条汇总行
    （不逐条工时落一行，避免台账被工时淹没）。
    """

    __tablename__ = "prj_cost_ledger"

    project_id: Mapped[int] = mapped_column(ForeignKey("prj_project.id"), index=True, comment="所属项目")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="项目编号冗余")
    wbs_code: Mapped[str] = mapped_column(String(32), default="", index=True, comment="归属 WBS 编码（可空 = 整项目）")
    cost_type: Mapped[str] = mapped_column(
        String(16), default="", index=True, comment="字典 mc_cost_type：labor/machine/material/outsourced/other"
    )
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, comment="金额（元）")
    period: Mapped[str] = mapped_column(String(7), default="", index=True, comment="归期 YYYY-MM")
    source_type: Mapped[str] = mapped_column(
        String(16), default="manual", index=True, comment="quote/timesheet/work_order/outsourcing/manual"
    )
    source_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="来源单号（幂等判重用）")
    note: Mapped[str] = mapped_column(String(500), default="")


class ProjectClosure(BaseModel):
    """项目结项（模型中心 0.35.0）。

    状态机 `docs_ready → approving → archived`（`project/flows.py::CLOSURE_FLOW`），
    **由审批引擎驱动**（`registry` 绑定 `mc_project_closure`，`pass_through=False`）：
    结项不允许人工直通 —— 归档是「资料齐套 + 评审闭环 + 发运签收」之后的正式动作。

    唯一键 `(project_id, deleted)` 且已登记 `recycle.DELETED_AS_ID_TABLES`：
    一个项目同一时刻只有一张生效的结项单，软删后可重建。
    """

    __tablename__ = "prj_closure"
    __table_args__ = (UniqueConstraint("project_id", "deleted", name="uq_prj_closure_project"),)

    project_id: Mapped[int] = mapped_column(ForeignKey("prj_project.id"), index=True, comment="所属项目")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="项目编号冗余")
    close_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="结项日期（审批通过时落）")
    archive_list: Mapped[str] = mapped_column(
        Text, default="", comment="归档资料清单（JSON 文本或纯文本）", nullable=True
    )
    cost_summary: Mapped[str] = mapped_column(Text, default="", comment="成本汇总快照（JSON 文本）", nullable=True)
    final_revision: Mapped[str] = mapped_column(String(32), default="", comment="最终版本号（R3 …）")
    status: Mapped[str] = mapped_column(String(16), default="docs_ready", index=True, comment="见 CLOSURE_FLOW")
    flow_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="审批实例 approval_instance.id"
    )
    reject_reason: Mapped[str] = mapped_column(String(500), default="", comment="驳回意见")
    remark: Mapped[str] = mapped_column(String(500), default="")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="归档时间")
    archived_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    archived_by_name: Mapped[str] = mapped_column(String(64), default="")


class ProjectShipment(BaseModel):
    """项目发运单（模型中心 0.38.0）。

    状态机 `pending → shipped → signed`（另有 `pending → void` 作废），
    见 `project/flows.py::SHIPMENT_FLOW`。**不接审批引擎** —— 发运是对客户的交付动作，
    签收即闭环；真正需要审批的是它之后的项目结项（`prj_closure`）。

    三个下游依赖：

    - 结项门禁 `project/gates.py::shipment_signed`（项目下至少一张已签收的发运单）；
    - 自动单据 `project/autodocs.py` 的 `shipment` 构造器（按 `(project_id, wbs_code)` 幂等）;
    - 门户 `GET /portal/mc/shipments`（客户只看得到自己的发运单）。

    `wbs_code` 只用于自动单据幂等判重，人工建单时可空。
    """

    __tablename__ = "prj_shipment"
    __table_args__ = (UniqueConstraint("shipment_no", "deleted", name="uq_prj_shipment_no"),)

    shipment_no: Mapped[str] = mapped_column(String(32), index=True, comment="发运单号 FY-…")
    project_id: Mapped[int] = mapped_column(ForeignKey("prj_project.id"), index=True, comment="所属项目")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="项目编号冗余")
    wbs_code: Mapped[str] = mapped_column(String(32), default="", index=True, comment="归属 WBS 编码（自动单据幂等用）")
    customer_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="客户 id（门户过滤用）"
    )
    customer_name: Mapped[str] = mapped_column(String(128), default="", comment="客户名称冗余")
    plan_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="计划发运日期")
    ship_date: Mapped[date | None] = mapped_column(
        Date, nullable=True, index=True, comment="实际发运日期（发运时必填）"
    )
    carrier: Mapped[str] = mapped_column(String(64), default="", comment="承运商")
    tracking_no: Mapped[str] = mapped_column(String(64), default="", comment="运单号")
    address: Mapped[str] = mapped_column(String(255), default="", comment="收货地址")
    contact: Mapped[str] = mapped_column(String(64), default="", comment="收货联系人")
    contact_phone: Mapped[str] = mapped_column(String(32), default="", comment="联系电话")
    qty: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="数量")
    weight: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="重量(kg)")
    package_count: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="件数")
    sign_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="签收日期（签收时必填）")
    signer: Mapped[str] = mapped_column(String(64), default="", comment="签收人（签收时必填）")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="见 SHIPMENT_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class ProjectTaskChangeLog(BaseModel):
    """WBS 工序更新履历（0.55.0）。

    记录工序新增 / 编辑（含负责人、日期、进度等字段级差异）/ 接收 / 进度 / 提交 / 回退 /
    删除 / 建议工时修改等全部变更，供「最近更新 + 更新履历明细」展示。
    """

    __tablename__ = "prj_task_change_log"

    project_task_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="prj_project_task.id")
    project_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="项目 id 冗余")
    wbs_code: Mapped[str] = mapped_column(String(32), default="", index=True, comment="WBS 编码冗余")
    action: Mapped[str] = mapped_column(
        String(24), default="", index=True, comment="变更动作（见 change_log.write_change）"
    )
    field_name: Mapped[str] = mapped_column(String(32), default="", comment="字段（字段级更新时）")
    old_value: Mapped[str] = mapped_column(String(255), default="", comment="变更前")
    new_value: Mapped[str] = mapped_column(String(255), default="", comment="变更后")
    summary: Mapped[str] = mapped_column(String(500), default="", comment="可读摘要")
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="操作人 sys_user.id")
    operator_name: Mapped[str] = mapped_column(String(64), default="", comment="操作人姓名")


class ProjectShipmentLeg(BaseModel):
    """发运运单段（`prj_shipment_leg`）：一单多车/多承运商运输子表，行状态独立不动主单 4 态。"""

    __tablename__ = "prj_shipment_leg"
    __table_args__ = (UniqueConstraint("leg_no", "deleted", name="uq_prj_shipment_leg_no"),)

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    leg_no: Mapped[str] = mapped_column(String(32), index=True)
    shipment_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    leg_seq: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    origin: Mapped[str] = mapped_column(String(255), default="")
    destination: Mapped[str] = mapped_column(String(255), default="")
    carrier: Mapped[str] = mapped_column(String(64), default="")
    tracking_no: Mapped[str] = mapped_column(String(64), default="")
    vehicle_no: Mapped[str] = mapped_column(String(32), default="")
    driver_name: Mapped[str] = mapped_column(String(64), default="")
    driver_phone: Mapped[str] = mapped_column(String(32), default="")
    plan_depart_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    actual_depart_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    eta: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False, index=True)
    remark: Mapped[str] = mapped_column(String(500), default="")


class ProjectShipmentEvent(AppendOnlyModel):
    """发运在途/签收/异常事件（`prj_shipment_event`）：**只追加**，不改删、不进一键清空。

    异常闭环用纯追加方式：`exception_resolved` 事件的 `ref_event_id` 指向原 `reject`/`damage` 事件 id。
    """

    __tablename__ = "prj_shipment_event"

    shipment_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    leg_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    ref_event_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    happen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    location_text: Mapped[str] = mapped_column(String(255), default="")
    quantity: Mapped[float | None] = mapped_column(sa.Numeric(12, 2), nullable=True)
    description: Mapped[str] = mapped_column(String(1000), default="")
    operator_name: Mapped[str] = mapped_column(String(64), default="")
