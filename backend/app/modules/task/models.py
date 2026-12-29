"""任务 4 表：task_task / task_item / task_sample / task_sample_flow。"""

from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy import (
    BigInteger,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import BaseModel


class Task(BaseModel):
    """状态机：draft → in_progress → finished → settled；流程态 approving/rejected；终态 stopped。"""

    __tablename__ = "task_task"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (
        # 任务列表的高频组合：按负责人 / 客户 + 状态过滤，`deleted` 放末位
        Index("ix_task_task_owner_status", "owner_id", "status", "deleted"),
        Index("ix_task_task_customer_status", "customer_id", "status", "create_time"),
    )

    task_no: Mapped[str | None] = mapped_column(
        String(32), unique=True, index=True, nullable=True, comment="任务编号 RW...（提交审批时发放，草稿不占号）"
    )
    task_name: Mapped[str] = mapped_column(String(255), index=True)
    task_type: Mapped[str] = mapped_column(String(32), default="", index=True, comment="字典 task_type")
    contract_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    contract_no: Mapped[str] = mapped_column(String(32), default="", comment="合同号冗余")
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="", comment="客户名冗余")
    biz_block: Mapped[str] = mapped_column(String(32), default="", index=True, comment="字典 biz_block")
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(64), default="")
    owner_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="负责人")
    owner_name: Mapped[str] = mapped_column(String(64), default="")
    content: Mapped[str | None] = mapped_column(Text, nullable=True, comment="试验/工作内容")
    party_system: Mapped[str] = mapped_column(String(64), default="", comment="外部系统")
    receiver: Mapped[str] = mapped_column(String(64), default="", comment="接样人")
    receiver_unit: Mapped[str] = mapped_column(String(128), default="", comment="受检单位")
    plan_finish_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    flow_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    # --- B5 任务字段扩展（CSV 18–21）---
    plan_start_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="计划开始日期")
    duration_hours: Mapped[float] = mapped_column(
        Numeric(10, 2), default=8, comment="预计工时（小时），排程用", nullable=True
    )
    progress: Mapped[int] = mapped_column(Integer, default=0, comment="进度百分比 0-100", nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=5, comment="优先级 1(最高)~9(最低)", nullable=True)
    role_group: Mapped[str] = mapped_column(
        String(32),
        default="",
        index=True,
        comment="角色分组（字典 task_role_group）：sim/model/test/outsource",
        nullable=True,
    )
    process_stage: Mapped[str] = mapped_column(String(32), default="", comment="当前工序编码", nullable=True)
    # CFD 专属字段（CSV 19）
    mesh_count: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="网格数（万单元）")
    solver: Mapped[str] = mapped_column(String(32), default="", comment="求解器", nullable=True)
    compute_resource: Mapped[str] = mapped_column(String(64), default="", comment="算力资源池", nullable=True)
    compute_cores: Mapped[int] = mapped_column(Integer, default=0, comment="核数", nullable=True)
    compute_nodes: Mapped[int] = mapped_column(Integer, default=0, comment="节点数", nullable=True)
    entrust_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="来源委托 task_entrust.id"
    )
    parent_task_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="父任务 task_task.id"
    )
    project_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="所属项目 prj_project.id"
    )
    deliverable_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联合同交付物行")
    executor_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="执行责任人(区别于负责人)")
    executor_name: Mapped[str] = mapped_column(String(64), default="", comment="执行责任人姓名冗余")
    route_source: Mapped[str] = mapped_column(String(16), default="", comment="归属来源 auto/manual/template")
    route_request_id: Mapped[str] = mapped_column(String(64), default="", index=True, comment="拆单请求幂等键")
    items = relationship("TaskItem", foreign_keys="TaskItem.task_id", cascade="all, delete-orphan", lazy="selectin")
    samples = relationship(
        "TaskSample", foreign_keys="TaskSample.task_id", cascade="all, delete-orphan", lazy="selectin"
    )
    processes = relationship(
        "TaskProcess", foreign_keys="TaskProcess.task_id", cascade="all, delete-orphan", lazy="selectin"
    )
    # 0.108.0 F11 分包协同（独立业务子状态，不动任务 status 主状态机）
    subcontract_supplier_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="分包方 crm_customer.id"
    )
    client_consent_status: Mapped[str] = mapped_column(
        String(16), default="", nullable=False, index=True, comment="委托人同意状态"
    )
    client_consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="委托人同意时间")
    client_consent_by: Mapped[str] = mapped_column(String(128), default="", comment="同意人/确认方式说明")
    subcontract_agreement_no: Mapped[str] = mapped_column(String(64), default="", comment="分包协议/委托书编号")
    subcontract_result_status: Mapped[str] = mapped_column(
        String(16), default="", comment="分包结果状态 pending/in_progress/received/accepted/rejected"
    )
    subcontract_scope_confirmed: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False, comment="分包能力范围已人工核对确认 0/1"
    )


class TaskProcess(BaseModel):
    """工序流转（B5 CSV 19）：油泥 / CNC / 表面处理 等加工工序的流转记录。

    状态机：pending → running → done（可 skipped 跳过）；同一任务同一时刻只有一个
    `is_current=1` 的工序，用于在任务列表上直接展示"当前处于哪道工序"。
    """

    __tablename__ = "task_process"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (
        # 并发兜底：同一任务同时只能一道工序 running（60020 口径）。
        # 服务层 `extension.py::start_process` 已加 task_task 行锁，这是 DB 层最后一道闸门。
        Index("uq_task_process_running", "running_key", unique=True),
    )

    task_id: Mapped[int] = mapped_column(ForeignKey("task_task.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=1, comment="工序序号", nullable=True)
    process_code: Mapped[str] = mapped_column(
        String(32), default="", index=True, comment="字典 task_process", nullable=True
    )
    process_name: Mapped[str] = mapped_column(String(64), default="", comment="工序名称冗余", nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="pending", index=True, comment="pending/running/done/skipped", nullable=True
    )
    is_current: Mapped[int] = mapped_column(Integer, default=0, comment="是否当前工序", nullable=True)
    planned_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    planned_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    actual_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    dept_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    # 生成列（迁移 nk2b3c4d5e6）：running 且未删时为 task_id，否则 NULL
    # persisted=False（VIRTUAL）：task_id 上有 ON DELETE CASCADE 外键，MySQL 8.4 下
    # STORED 生成列与该外键互斥（ALTER 加列 1215 / 加外键 3192），见迁移内注释。
    # 唯一索引 uq_task_process_running 的并发强制力不因 VIRTUAL 而减弱。
    running_key: Mapped[int | None] = mapped_column(
        BigInteger,
        Computed("IF(status='running' AND deleted=0, task_id, NULL)", persisted=False),
        nullable=True,
    )


#: 有主数据可引用的维度（0.32.0）—— 落库到对应的类型化引用列，见 `app/services/resource_refs.py`
MASTER_DIMENSIONS: tuple[str, ...] = ("person", "equipment", "material", "vehicle")


class TaskAssignment(BaseModel):
    """任务分配（B5 CSV 20）：人 / 机 / 料 / 法 / 环 / 测 / 安 七维资源分配。

    `dimension` 取值：person 人员 · equipment 设备 · material 物料 ·
    method 方法 · env 环境 · test 试验条件 · safety 安全措施 · vehicle 样车。
    排程（production 域）会读取本表的 equipment / person / vehicle（时段独占）
    与 material（数量占用）维度做资源占用。

    **资源引用（0.32.0）**：`resource_id` 原本是多态列（同一个 id 在不同维度指向
    不同表），前端又只提交纯文本 → 排程的时段独占与 B9-C3 派工授权校验全部落空。
    现在人 / 机 / 料 / 样车四维各有一条**类型化引用列**，写入时由服务端校验存在性
    并从主数据派生 `resource_code` / `resource_name`；`method` / `env` / `test` /
    `safety` 四维没有主数据，保持纯文本且**不接受**资源 id。

    `resource_id` 保留为**兼容镜像**（主数据维度恒等于对应 `*_id`），读取一律走
    `ref_id`（类型化列优先，存量未回填的行回落 `resource_id`）。
    **不建 DB 外键**：跨域引用会把回收站彻底删除与「一键清空」的删除顺序绑死
    （`ast_equipment` 在清空清单里排在 `task_assignment` 之前），存在性由写入校验保证。
    """

    __tablename__ = "task_assignment"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    task_id: Mapped[int] = mapped_column(ForeignKey("task_task.id"), index=True)
    dimension: Mapped[str] = mapped_column(String(16), default="person", index=True, nullable=True)
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    resource_code: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    resource_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    person_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="人员 sys_user.id")
    equipment_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="设备 ast_equipment.id"
    )
    material_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="物料 ast_item.id")
    vehicle_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="样车 ast_prototype.id"
    )
    qty: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="需求量", nullable=True)
    doc_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="法：关联受控文件 id")
    instrument_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="测：关联计量器具 id")
    env_zone: Mapped[str] = mapped_column(String(64), default="", comment="环：环境区域/点位编码")
    unit: Mapped[str] = mapped_column(String(16), default="", nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="pending", index=True, comment="pending/allocated/confirmed/rejected", nullable=True
    )
    assigner_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    assigner_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    planned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)

    @property
    def ref_id(self) -> int | None:
        """本行实际指向的资源 id（类型化列优先，存量行回落兼容镜像）。"""
        if self.dimension in MASTER_DIMENSIONS:
            typed = getattr(self, f"{self.dimension}_id", None)
            return typed if typed is not None else self.resource_id
        return self.resource_id

    @property
    def ref_linked(self) -> bool:
        """资源是否已关联到主数据（类型化引用列有值）。"""
        return self.dimension in MASTER_DIMENSIONS and getattr(self, f"{self.dimension}_id", None) is not None


class TaskTrace(BaseModel):
    """任务全过程追溯（B5 CSV 19）：输入 → 报告输出 / 样车归还 / 模型车发运。

    `node_code` 取值：input 输入 · output_report 报告输出 · vehicle_return 样车归还 ·
    model_ship 模型车发运 · accept 验收 · settle 结算。
    """

    __tablename__ = "task_trace"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    task_id: Mapped[int] = mapped_column(ForeignKey("task_task.id"), index=True)
    node_code: Mapped[str] = mapped_column(String(32), default="input", index=True, nullable=True)
    node_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    seq: Mapped[int] = mapped_column(Integer, default=1, nullable=True)
    happen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ref_no: Mapped[str] = mapped_column(String(64), default="", comment="关联单号（报告号 / 样车 VIN）", nullable=True)
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)


class TaskItem(BaseModel):
    """任务子条目（报告挂 need_report）。"""

    __tablename__ = "task_item"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    task_id: Mapped[int] = mapped_column(ForeignKey("task_task.id"), index=True)
    item_code: Mapped[str] = mapped_column(String(32), default="", comment="条目编号")
    name: Mapped[str] = mapped_column(String(128), default="")
    std: Mapped[str] = mapped_column(String(128), default="", comment="依据标准")
    dept: Mapped[str] = mapped_column(String(64), default="", comment="试验室")
    inspector: Mapped[str] = mapped_column(String(64), default="", comment="试验人")
    qty: Mapped[int] = mapped_column(Integer, default=1, comment="数量")
    settle_type: Mapped[str] = mapped_column(String(32), default="", comment="结算方式")
    need_report: Mapped[int] = mapped_column(Integer, default=0)
    entrust_item_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="来源委托明细行 id")
    report_no: Mapped[str] = mapped_column(String(32), default="", comment="报告编号 BG...")
    report_status: Mapped[str] = mapped_column(String(16), default="", comment="报告状态")


class TaskSample(BaseModel):
    """样品：编号=任务号-01；in_stock: in/out。"""

    __tablename__ = "task_sample"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    task_id: Mapped[int] = mapped_column(ForeignKey("task_task.id"), index=True)
    sample_no: Mapped[str | None] = mapped_column(
        String(64), unique=True, index=True, nullable=True, comment="编号=任务号-01（随任务提交发放）"
    )
    name: Mapped[str] = mapped_column(String(128), default="")
    model: Mapped[str] = mapped_column(String(64), default="", comment="型号")
    vin: Mapped[str] = mapped_column(String(64), default="")
    vehicle_type: Mapped[str] = mapped_column(String(64), default="", comment="车型")
    sample_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    in_stock: Mapped[str] = mapped_column(String(8), default="in", comment="in=在库 out=出库")
    # 样品三台账收敛（0.27.0）：单向指向样件台账 ast_prototype.id（样件台账不反向写）
    prototype_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="样件 ast_prototype.id（显式指定或按 VIN/编号唯一匹配）"
    )
    prototype_code: Mapped[str] = mapped_column(String(64), default="", comment="样件编号冗余")
    # 0.110.0 F02：样品权属/保存条件/留样期/破坏性试验授权/处置时间（disposedAt 仅由处置动作写入）
    owner_type: Mapped[str] = mapped_column(String(16), default="customer", nullable=False)
    storage_condition: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    retention_until: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    destructive_allowed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    disposed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TaskSampleFlow(BaseModel):
    """样品出入库流水。"""

    __tablename__ = "task_sample_flow"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    sample_id: Mapped[int] = mapped_column(BigInteger, index=True)
    task_id: Mapped[int] = mapped_column(BigInteger, index=True)
    action: Mapped[str] = mapped_column(String(8), comment="in/out")
    operator_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    remark: Mapped[str] = mapped_column(String(255), default="")


class TaskProgressLog(BaseModel):
    """任务进度记录：拍照/AI 分析草稿必须人工确认后经 POST 落库（source=ai|manual）。"""

    __tablename__ = "task_progress_log"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    task_id: Mapped[int] = mapped_column(ForeignKey("task_task.id"), index=True)
    percent: Mapped[int] = mapped_column(Integer, default=0, comment="完成百分比 0-100")
    note: Mapped[str] = mapped_column(Text, default="", comment="进度描述", nullable=True)
    image_path: Mapped[str] = mapped_column(String(255), default="", comment="现场照片（相对 upload_dir）")
    source: Mapped[str] = mapped_column(String(8), default="manual", comment="ai/manual")
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="")


class TaskEntrust(BaseModel):
    """在线任务委托单（B2）：客户基于合同下单，业务经理可代提交。

    状态机：draft → submitted → accepted / rejected；accepted → dispatched → closed。
    submitted 由门户客户提交或业务经理代提交产生；accepted 表示客户经理已受理；
    dispatched 表示已按委托单生成任务草稿（task_id 回写）。
    """

    __tablename__ = "task_entrust"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    entrust_no: Mapped[str | None] = mapped_column(
        String(32), unique=True, index=True, nullable=True, comment="委托单号 WT...（受理时发放）"
    )
    title: Mapped[str] = mapped_column(String(255), index=True, comment="委托标题")
    entrust_type: Mapped[str] = mapped_column(
        String(32), default="", index=True, comment="字典 entrust_type：sim/model/test/outsource", nullable=True
    )
    contract_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    contract_no: Mapped[str] = mapped_column(String(32), default="", comment="合同号冗余", nullable=True)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="", index=True, nullable=True)
    biz_block: Mapped[str] = mapped_column(String(32), default="", index=True, comment="字典 biz_block", nullable=True)
    source: Mapped[str] = mapped_column(
        String(16), default="portal", index=True, comment="portal 客户自助 / staff 业务代提交", nullable=True
    )
    applicant_type: Mapped[str] = mapped_column(
        String(16), default="portal", comment="portal 客户 / internal 员工", nullable=True
    )
    applicant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="申请人 id")
    applicant_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    applicant_phone: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    requirement: Mapped[str | None] = mapped_column(Text, nullable=True, comment="技术要求 / 需求描述")
    sample_desc: Mapped[str] = mapped_column(String(500), default="", comment="送样 / 样车说明", nullable=True)
    plan_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    plan_end_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="期望完成日期")
    priority: Mapped[str] = mapped_column(String(16), default="normal", comment="normal / urgent", nullable=True)
    amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="预估金额")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, nullable=True)
    handler_id: Mapped[int | None] = mapped_column(BigInteger, index=True, comment="受理人（客户经理）")
    handler_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    biz_owner_id: Mapped[int | None] = mapped_column(BigInteger, index=True, comment="业务负责人（受理后抄送）")
    biz_owner_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    review_by: Mapped[int | None] = mapped_column(BigInteger)
    review_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    review_at: Mapped[datetime | None] = mapped_column(nullable=True)
    review_comment: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    task_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="生成的任务 task_task.id"
    )
    task_no: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    items = relationship(
        "TaskEntrustItem", foreign_keys="TaskEntrustItem.entrust_id", cascade="all, delete-orphan", lazy="selectin"
    )


class TaskEntrustItem(BaseModel):
    """委托明细行：受理后转为任务条目（试验项目 / 依据标准 / 数量 / 报告要求）。"""

    __tablename__ = "task_entrust_item"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    entrust_id: Mapped[int] = mapped_column(ForeignKey("task_entrust.id"), index=True)
    item_code: Mapped[str] = mapped_column(String(32), default="", comment="条目编号", nullable=True)
    name: Mapped[str] = mapped_column(String(128), default="", comment="试验项目", nullable=True)
    std: Mapped[str] = mapped_column(String(128), default="", comment="依据标准", nullable=True)
    qty: Mapped[int] = mapped_column(Integer, default=1, comment="数量 / 台次", nullable=True)
    need_report: Mapped[int] = mapped_column(Integer, default=1, comment="是否出报告", nullable=True)
    report_type: Mapped[str] = mapped_column(String(32), default="", comment="报告类型", nullable=True)
    remark: Mapped[str] = mapped_column(String(255), default="", nullable=True)
