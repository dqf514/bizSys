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

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import BaseModel


class Project(BaseModel):
    """项目：大型项目全生命周期。

    状态机：draft 立项 → planning 策划（排程中）→ executing 执行中 →
    accepting 验收中 → closed 已结项；draft / planning / executing 可 cancelled。
    """

    __tablename__ = "prj_project"

    project_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="项目编号 PJ...")
    name: Mapped[str] = mapped_column(String(255), index=True, comment="项目名称")
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="", index=True)
    contract_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    contract_no: Mapped[str] = mapped_column(String(32), default="")
    manager_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="项目经理")
    manager_name: Mapped[str] = mapped_column(String(64), default="")
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(64), default="")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="计划开始")
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="计划完成")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    flow_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="立项审批实例 approval_instance.id"
    )
    progress: Mapped[int] = mapped_column(Integer, default=0, comment="整体进度百分比")
    budget_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="预算金额")
    actual_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="实际发生额")
    description: Mapped[str] = mapped_column(Text, default="", comment="项目说明")
    remark: Mapped[str] = mapped_column(String(500), default="")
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

    project_id: Mapped[int] = mapped_column(ForeignKey("prj_project.id"), index=True)
    task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联 task_task.id")
    task_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    task_name: Mapped[str] = mapped_column(String(255), default="")
    seq: Mapped[int] = mapped_column(Integer, default=1, comment="序号 / 排序")
    group_code: Mapped[str] = mapped_column(
        String(32), default="", index=True, comment="任务分组：sim/model/test/outsource"
    )
    owner_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    owner_name: Mapped[str] = mapped_column(String(64), default="")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    progress: Mapped[int] = mapped_column(Integer, default=0, comment="进度百分比")
    milestone: Mapped[int] = mapped_column(Integer, default=0, comment="是否里程碑")
    weight: Mapped[float] = mapped_column(Numeric(8, 2), default=0, comment="权重（进度加权）")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="pending/doing/done/delayed")
    depends_on: Mapped[str] = mapped_column(String(255), default="", comment="前置项目任务 id，逗号分隔")
    source: Mapped[str] = mapped_column(String(8), default="manual", comment="auto 自动生成 / manual 手工")
    remark: Mapped[str] = mapped_column(String(500), default="")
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
    work_catalog: Mapped[str | None] = mapped_column(Text, nullable=True, comment="工种/设备清单 JSON 文本")
