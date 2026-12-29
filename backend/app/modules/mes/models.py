"""MES 执行域模型（模型中心 0.36.0）。"""

from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class ClayBatch(BaseModel):
    """油泥批次与工序报工（`mes_clay_batch`）。单号 `CB` 自动取号。

    `capture_device` 是**过程取证设备**口径：只允许受控设备，私人设备服务端硬拒
    （规格里叫「私人设备（拦截）」—— 本仓不把「拦截」当枚举值落库，改为显式拒绝）。
    """

    __tablename__ = "mes_clay_batch"
    __table_args__ = (UniqueConstraint("clay_batch_no", "deleted", name="uq_mes_clay_batch_no"),)

    clay_batch_no: Mapped[str] = mapped_column(String(32), index=True, comment="批次单号 CB-…")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    # 0.62.0 制造域追溯链（FB202612170001 P1-1）：软引用 task_task.id，不建外键
    task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联任务 id")
    core_material: Mapped[str] = mapped_column(String(16), default="", comment="wood/foam")
    oven_temp_curve: Mapped[str | None] = mapped_column(Text, nullable=True, comment="烘烤温度曲线")
    recycle_rate: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="回收率 %")
    process_step: Mapped[str] = mapped_column(
        String(32), default="", comment="clay_apply/cnc_rough/hand_scrape/film/paint"
    )
    labor_hour: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True, comment="人工工时")
    cnc_hour: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True, comment="CNC 工时")
    revision_snapshot: Mapped[str] = mapped_column(String(64), default="", comment="版本快照（自由文本）")
    photo_evidence: Mapped[str] = mapped_column(String(500), default="", comment="照片取证路径")
    capture_device: Mapped[str] = mapped_column(String(16), default="", comment="controlled（personal 服务端硬拒）")
    status: Mapped[str] = mapped_column(String(16), default="in_progress", index=True, comment="见 CLAY_BATCH_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class ClayMaterial(BaseModel):
    """油泥材料与回收台账（`mes_clay_material`）。

    `material_grade` **不自动取号**（牌号是采购侧的物理标识），唯一键建在它上面 ——
    一个牌号同时只有一行生效记录（规格如此；多批次靠 `lot_no` 字段记录）。
    """

    __tablename__ = "mes_clay_material"
    __table_args__ = (UniqueConstraint("material_grade", "deleted", name="uq_mes_clay_material_grade"),)

    material_grade: Mapped[str] = mapped_column(String(64), index=True, comment="材料牌号（手填）")
    lot_no: Mapped[str] = mapped_column(String(64), default="", comment="批号")
    stock_kg: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="库存 kg")
    recycle_rate: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="回收率 %")
    supplier: Mapped[str] = mapped_column(String(64), default="", comment="供应商编号（crm_customer.customer_no）")
    in_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="入库日期")
    status: Mapped[str] = mapped_column(String(16), default="in_stock", index=True, comment="见 CLAY_MATERIAL_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class WorkOrder(BaseModel):
    """工单执行与报工（`mes_work_order`）。单号 `WO` 自动取号。

    `start_time` / `end_time` 按规格是**文本口径**（`2026-11-19 14:00`），不落 DATETIME ——
    开工 / 完工的「当时」由审计与状态机轨迹承载，这里只记业务上填的时间。
    `first_piece_result` 空 = 未判定；**未判定禁止完工**（超规格增强，已拍板）。
    """

    __tablename__ = "mes_work_order"
    __table_args__ = (UniqueConstraint("work_order_no", "deleted", name="uq_mes_work_order_no"),)

    work_order_no: Mapped[str] = mapped_column(String(32), index=True, comment="工单号 WO-…")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    # 0.62.0 制造域追溯链（FB202612170001 P1-1）：软引用 task_task.id，不建外键
    task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联任务 id")
    part_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="零件号（ast_item.code）")
    revision: Mapped[str] = mapped_column(String(32), default="", comment="版本号（锁定不漂移）")
    process_step_no: Mapped[str] = mapped_column(String(32), default="", comment="工序号（如 0410）")
    station_id: Mapped[str] = mapped_column(String(60), default="", comment="工位（软引用）")
    operator_id: Mapped[str] = mapped_column(
        String(64), default="", index=True, comment="操作工账号（sys_user.username）"
    )
    machine_id: Mapped[str] = mapped_column(String(60), default="", index=True, comment="机台（软引用）")
    program_no: Mapped[str] = mapped_column(String(64), default="", comment="程序号")
    nc_checksum: Mapped[str] = mapped_column(String(64), default="", index=True, comment="NC 校验和")
    tool_no: Mapped[str] = mapped_column(String(64), default="", comment="刀具编号")
    asset_id: Mapped[str] = mapped_column(String(64), default="", comment="数模资产码")
    asset_revision: Mapped[str] = mapped_column(String(32), default="", comment="数模版本号")
    start_time: Mapped[str] = mapped_column(String(32), default="", comment="开工时间（文本 2026-11-19 14:00）")
    end_time: Mapped[str] = mapped_column(String(32), default="", comment="完工时间（文本）")
    quantity_good: Mapped[int] = mapped_column(Integer, default=0, comment="合格数")
    quantity_scrap: Mapped[int] = mapped_column(Integer, default=0, comment="报废数")
    anomaly_flag: Mapped[str] = mapped_column(String(8), default="no", index=True, comment="yes/no（异常标记）")
    hold_reason: Mapped[str] = mapped_column(String(500), default="", comment="暂停 / 冻结原因")
    first_piece_result: Mapped[str] = mapped_column(String(16), default="", comment="pending/pass/fail（空 = 未判定）")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="见 WORK_ORDER_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class ChangeRequest(BaseModel):
    """工程变更 ECR/ECO（`mes_change_request`）。单号 `ECR` 自动取号。

    **接审批引擎**：`mc_change_request` 绑定（`pass_through=False`），提交 / 批准 / 驳回
    三条边 engine-bound，人工流转端点一律 67007。
    """

    __tablename__ = "mes_change_request"
    __table_args__ = (UniqueConstraint("change_no", "deleted", name="uq_mes_change_request_no"),)

    change_no: Mapped[str] = mapped_column(String(32), index=True, comment="变更单号 ECR-…")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    # 0.62.0 制造域追溯链（FB202612170001 P1-1）：软引用 task_task.id，不建外键
    task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联任务 id")
    change_source: Mapped[str] = mapped_column(String(16), default="", comment="internal/customer/supplier")
    change_content: Mapped[str | None] = mapped_column(Text, nullable=True, comment="变更内容")
    scope: Mapped[str] = mapped_column(String(32), default="", comment="bom/process/fixture/inspection_std")
    risk_level: Mapped[str] = mapped_column(String(16), default="", comment="simple/medium/complex")
    ctq_impact: Mapped[str] = mapped_column(String(8), default="", comment="yes/no（影响关键特性）")
    fmea_ref: Mapped[str] = mapped_column(String(128), default="", comment="FMEA 引用")
    approval_path: Mapped[str] = mapped_column(
        String(32), default="", comment="pm/quality_tech/ccb_customer（仅供参考）"
    )
    affected_orders: Mapped[str | None] = mapped_column(Text, nullable=True, comment="受影响工单（仅供参考）")
    post_review_days: Mapped[int] = mapped_column(Integer, default=30, comment="批准后复核天数")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, comment="见 CHANGE_REQUEST_FLOW")
    flow_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="审批实例 id")
    reject_reason: Mapped[str] = mapped_column(String(500), default="", comment="驳回意见")
    remark: Mapped[str] = mapped_column(String(500), default="")


class AmJob(BaseModel):
    """增材制造任务（`mes_am_job`）。单号 `AM` 自动取号。"""

    __tablename__ = "mes_am_job"
    __table_args__ = (UniqueConstraint("am_job_no", "deleted", name="uq_mes_am_job_no"),)

    am_job_no: Mapped[str] = mapped_column(String(32), index=True, comment="任务单号 AM-…")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    am_process_type: Mapped[str] = mapped_column(String(32), default="", comment="sla/sls/fdm")
    slice_file_no: Mapped[str] = mapped_column(String(64), default="", comment="切片文件号")
    slice_ver: Mapped[str] = mapped_column(String(32), default="", comment="切片版本")
    asset_id: Mapped[str] = mapped_column(String(64), default="", comment="数模资产码")
    asset_revision: Mapped[str] = mapped_column(String(32), default="", comment="数模版本号")
    material_grade: Mapped[str] = mapped_column(String(64), default="", comment="材料牌号")
    material_lot: Mapped[str] = mapped_column(String(64), default="", comment="材料批号")
    shrink_comp: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True, comment="收缩补偿")
    build_orientation: Mapped[str | None] = mapped_column(Text, nullable=True, comment="摆放方向")
    am_post_process: Mapped[str] = mapped_column(
        String(32), default="", comment="support_removal/curing/polishing/cleaning/pre_assembly"
    )
    am_result: Mapped[str] = mapped_column(String(32), default="", comment="pass/out_of_tolerance/print_failed")
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True, comment="见 AM_JOB_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class CoatJob(BaseModel):
    """喷涂与烘烤作业（`mes_coat_job`）。单号 `CJ` 自动取号。

    `spray_permit` 是**动火 / 喷涂放行**口径：只有 `pass` 才允许进入喷涂
    （规格只校验「填了没」，本仓把标签承诺的校验真正实现）。
    """

    __tablename__ = "mes_coat_job"
    __table_args__ = (UniqueConstraint("coat_job_no", "deleted", name="uq_mes_coat_job_no"),)

    coat_job_no: Mapped[str] = mapped_column(String(32), index=True, comment="作业单号 CJ-…")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    paint_color_no: Mapped[str] = mapped_column(String(64), default="", comment="色号")
    film_thickness: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True, comment="膜厚 μm")
    bake_curve_id: Mapped[str] = mapped_column(String(64), default="", comment="烘烤曲线编号")
    cure_release: Mapped[str] = mapped_column(String(64), default="", comment="固化放行")
    spray_permit: Mapped[str] = mapped_column(String(16), default="", comment="pass/fail")
    operator: Mapped[str] = mapped_column(String(64), default="", comment="操作人账号")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="见 COAT_JOB_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class Kitting(BaseModel):
    """齐套检查（`mes_kitting`）。单号 `KT` 自动取号。

    **默认状态是 `shortage`（缺件）**：新建即缺件，齐套要显式走流转 ——
    与其它单据「新建即草稿」不同，这里保留规格口径。
    """

    __tablename__ = "mes_kitting"
    __table_args__ = (UniqueConstraint("kitting_no", "deleted", name="uq_mes_kitting_no"),)

    kitting_no: Mapped[str] = mapped_column(String(32), index=True, comment="齐套单号 KT-…")
    task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联任务 task_task.id")
    plan_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="排程方案号（prd_plan.plan_no）")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    status: Mapped[str] = mapped_column(String(16), default="shortage", index=True, comment="见 KITTING_FLOW")
    shortage_list: Mapped[str | None] = mapped_column(Text, nullable=True, comment="缺件清单")
    manual_note: Mapped[str] = mapped_column(String(500), default="", comment="人工补充缺件/说明")
    last_recalc_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="最近自动重算时间")
    confirm_note: Mapped[str] = mapped_column(String(500), default="", comment="齐套确认解锁备注")
    checker: Mapped[str] = mapped_column(String(64), default="", comment="检查人账号")
    check_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="检查日期")
    remark: Mapped[str] = mapped_column(String(500), default="")


class Outsourcing(BaseModel):
    """外协加工与验收（`mes_outsourcing`）。单号 `OS` 自动取号。"""

    __tablename__ = "mes_outsourcing"
    __table_args__ = (UniqueConstraint("order_no", "deleted", name="uq_mes_outsourcing_no"),)

    order_no: Mapped[str] = mapped_column(String(32), index=True, comment="外协单号 OS-…")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    supplier: Mapped[str] = mapped_column(String(64), default="", comment="供应商编号（crm_customer.customer_no）")
    part_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="零件号（ast_item.code）")
    revision: Mapped[str] = mapped_column(String(32), default="", comment="版本号")
    content: Mapped[str | None] = mapped_column(Text, nullable=True, comment="外协内容")
    qty: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="数量")
    price: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="金额（元）")
    promised_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="承诺交期")
    iqc_result: Mapped[str] = mapped_column(String(16), default="", comment="pass/concession/return/pending")
    status: Mapped[str] = mapped_column(String(16), default="ordered", index=True, comment="见 OUTSOURCING_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")
    # 0.106.0 P4-A（F08/G-12）：稳定关联 ID 与流程协作扩展（主状态四态不变）
    project_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="项目 prj_project.id")
    supplier_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="供应商 crm_customer.id"
    )
    item_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="物料 ast_item.id")
    asset_id: Mapped[str] = mapped_column(String(64), default="", comment="关联数模资产码")
    change_request_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="变更单 id")
    request_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="主关联采购申请 id")
    request_no: Mapped[str] = mapped_column(String(32), default="", comment="主采购申请号快照")
    contract_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="主关联采购合同 id")
    contract_no: Mapped[str] = mapped_column(String(32), default="", comment="主采购合同号快照")
    iqc_inspection_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="主关联来料检验 qms_inspection.id"
    )
    review_passed: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="技术评审是否已通过 0/1")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="归档时间")
    biz_supplier_fields: Mapped[str | None] = mapped_column(Text, nullable=True, comment="外协补充属性 JSON")


class KittingLine(BaseModel):
    """齐套自动核算明细行（source=auto 每次重算替换，source=manual 人工补充行保留）。"""

    __tablename__ = "mes_kitting_line"

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    kitting_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="mes_kitting.id")
    check_dim: Mapped[str] = mapped_column(String(20), nullable=False, default="material", index=True)
    ref_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ref_code: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    ref_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    required_qty: Mapped[float | None] = mapped_column(Numeric(18, 4), nullable=True)
    available_qty: Mapped[float | None] = mapped_column(Numeric(18, 4), nullable=True)
    unit: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    check_result: Mapped[str] = mapped_column(String(16), nullable=False, default="pass")
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="auto")
    reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    manual_note: Mapped[str] = mapped_column(String(500), nullable=False, default="")


class OutsourcingNode(BaseModel):
    """外协 11 节点过程子表（`mes_outsourcing_node`）：扩展过程节点，不改主表 4 态。"""

    __tablename__ = "mes_outsourcing_node"
    __table_args__ = (UniqueConstraint("outsourcing_id", "node_code", "deleted", name="uq_mes_os_node"),)

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    outsourcing_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    node_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    node_name: Mapped[str] = mapped_column(String(64), default="")
    is_standard: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    node_seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    plan_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    owner_name: Mapped[str] = mapped_column(String(64), default="")
    external_report_note: Mapped[str] = mapped_column(String(1000), default="")
    external_progress_pct: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(1000), default="")


class OutsourcingHandover(BaseModel):
    """外协发料三方交接确认单（`mes_outsourcing_handover`）：项目 / 仓库 / 供应商三方确认。"""

    __tablename__ = "mes_outsourcing_handover"
    __table_args__ = (UniqueConstraint("handover_no", "deleted", name="uq_mes_os_handover_no"),)

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    handover_no: Mapped[str] = mapped_column(String(32), index=True)
    outsourcing_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    stock_order_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    stock_order_no: Mapped[str] = mapped_column(String(32), default="")
    quantity: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    project_by: Mapped[str] = mapped_column(String(64), default="")
    project_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    warehouse_by: Mapped[str] = mapped_column(String(64), default="")
    warehouse_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    supplier_by: Mapped[str] = mapped_column(String(64), default="")
    supplier_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="")
