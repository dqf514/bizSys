"""质量体系域模型（模型中心 0.37.0）。

六张表：检验（含合并进来的 IQC）/ 受控文件 / 不合格品 NCR / CAPA（8D）/ 内审 / 质量 KPI。

口径：

- **IQC 不单独建表** —— 来料检验就是 `inspection_type='iqc'` 的检验单（单号走 `IQC` 分类），
  与首件 / 过程 / 终检 / 三坐标共用同一套字段与状态机。
- **受控文件的业务版本号是 `doc_version`，不是 `version`** —— `BaseModel.version` 是乐观锁列，
  业务版本号不能复用它（BOM 的 `bom_version` 同理）。
- **CAPA 的 8D 步骤是八个文本列**（D1 团队 … D8 结案），不做成子表：8D 是一次性调查记录，
  没有行级流转与权限，拆成子表只会让「验证前不可关闭」的门禁绕远路。
- **不建外键**：对项目 / 零件 / 报告 / 工单的引用一律字符串软引用，存在性由写入时校验。
"""

from datetime import date

from sqlalchemy import BigInteger, Date, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class Inspection(BaseModel):
    """检验单（`qms_inspection`）。单号 `QC`（`inspection_type='iqc'` 时走 `IQC` 分类）。

    `report_id` 指向 `rpt_report.id`（报告域），只存 id、不建外键；出参回显 id。
    """

    __tablename__ = "qms_inspection"
    __table_args__ = (UniqueConstraint("inspection_no", "deleted", name="uq_qms_inspection_no"),)

    inspection_no: Mapped[str] = mapped_column(String(32), index=True, comment="检验单号 QC-… / IQC-…")
    inspection_type: Mapped[str] = mapped_column(
        String(16), default="", index=True, comment="iqc/first_article/process/final/cmm"
    )
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    # 0.62.0 制造域追溯链（FB202612170001 P1-1）：任务 ↔ 检验单 —— 软引用 task_task.id，
    # 不建外键（存在性写入时校验，refs "task_id" kind）
    task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联任务 id")
    part_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="零件号（ast_item.code）")
    revision: Mapped[str] = mapped_column(String(32), default="", comment="版本号")
    source_type: Mapped[str] = mapped_column(
        String(16), default="", index=True, comment="work_order/outsourcing/purchase/audit"
    )
    source_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="来源单号")
    qty: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="送检数量")
    sample_qty: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="抽样数量")
    result: Mapped[str] = mapped_column(String(16), default="", comment="pass/fail（判定时必填）")
    nc_handling: Mapped[str] = mapped_column(
        String(16), default="", comment="不合格处置：return/concession/scrap/rework/repair/downgrade"
    )
    inspector: Mapped[str] = mapped_column(String(64), default="", comment="检验人账号")
    inspect_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="检验日期")
    report_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="rpt_report.id")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="见 INSPECTION_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class ControlledDoc(BaseModel):
    """受控文件（`qms_controlled_doc`）。`doc_no` **手填、不发号**（文件号是体系编号）。

    **接审批引擎**：`mc_controlled_doc` 绑定（`pass_through=False`），提交 / 批准 / 驳回
    三条边 engine-bound，人工流转端点一律 67007。
    """

    __tablename__ = "qms_controlled_doc"
    __table_args__ = (UniqueConstraint("doc_no", "deleted", name="uq_qms_controlled_doc_no"),)

    doc_no: Mapped[str] = mapped_column(String(64), index=True, comment="文件编号（手填）")
    doc_name: Mapped[str] = mapped_column(String(128), default="", comment="文件名称")
    doc_type: Mapped[str] = mapped_column(
        String(16), default="", comment="manual/procedure/instruction/form/record/policy"
    )
    doc_version: Mapped[str] = mapped_column(String(32), default="", comment="业务版本号（不是乐观锁 version）")
    secrecy_level: Mapped[str] = mapped_column(String(16), default="", comment="字典 mc_secrecy_level")
    owner: Mapped[str] = mapped_column(String(64), default="", comment="归口人账号")
    approve_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="批准日期")
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="生效日期")
    expire_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="到期日期")
    review_cycle_days: Mapped[int] = mapped_column(Integer, default=365, comment="评审周期（天）")
    file_path: Mapped[str] = mapped_column(String(500), default="", comment="文件路径")
    distribution: Mapped[str | None] = mapped_column(Text, nullable=True, comment="发放范围")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, comment="见 CONTROLLED_DOC_FLOW")
    flow_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="审批实例 id")
    reject_reason: Mapped[str] = mapped_column(String(500), default="", comment="驳回意见")
    remark: Mapped[str] = mapped_column(String(500), default="")


class Nonconformity(BaseModel):
    """不合格品 NCR（`qms_nonconformity`）。单号 `NCR` 自动取号。

    `repair_order_no` 指向 `mes_work_order.work_order_no` —— 返修工单存在性由写入时校验，
    反向的「工单被 NCR 引用时禁删」由 `mes/service.py::guard_work_order_delete` 承担。
    """

    __tablename__ = "qms_nonconformity"
    __table_args__ = (UniqueConstraint("ncr_no", "deleted", name="uq_qms_nonconformity_no"),)

    ncr_no: Mapped[str] = mapped_column(String(32), index=True, comment="不合格单号 NCR-…")
    source_type: Mapped[str] = mapped_column(
        String(16), default="", index=True, comment="inspection/audit/customer/internal"
    )
    source_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="来源单号（检验单号等）")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    part_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="零件号")
    severity: Mapped[str] = mapped_column(String(16), default="", comment="minor/major/critical")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="问题描述")
    containment: Mapped[str | None] = mapped_column(Text, nullable=True, comment="围堵措施")
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True, comment="根因分析")
    disposition: Mapped[str] = mapped_column(String(16), default="", comment="处置方式（字典 mc_disposition）")
    repair_order_no: Mapped[str] = mapped_column(String(64), default="", comment="返修工单号（mes_work_order）")
    qty: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="不合格数量")
    responsible: Mapped[str] = mapped_column(String(64), default="", comment="责任人账号")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="整改期限")
    verify_result: Mapped[str] = mapped_column(String(16), default="", comment="pass/fail（验证结论）")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True, comment="见 NONCONFORMITY_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")
    supplier_audit_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="来源供应商审核单 id"
    )


class Capa(BaseModel):
    """纠正预防措施 CAPA（`qms_capa`）。单号 `CAPA` 自动取号。8D 步骤落八个文本列。"""

    __tablename__ = "qms_capa"
    __table_args__ = (UniqueConstraint("capa_no", "deleted", name="uq_qms_capa_no"),)

    capa_no: Mapped[str] = mapped_column(String(32), index=True, comment="CAPA 单号 CAPA-…")
    ncr_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="关联 NCR 单号")
    source_type: Mapped[str] = mapped_column(String(16), default="", comment="ncr/audit/customer/internal")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    d1_team: Mapped[str | None] = mapped_column(Text, nullable=True, comment="D1 成立团队")
    d2_problem: Mapped[str | None] = mapped_column(Text, nullable=True, comment="D2 问题描述")
    d3_containment: Mapped[str | None] = mapped_column(Text, nullable=True, comment="D3 临时围堵")
    d4_root_cause: Mapped[str | None] = mapped_column(Text, nullable=True, comment="D4 根因分析")
    d5_corrective: Mapped[str | None] = mapped_column(Text, nullable=True, comment="D5 纠正措施")
    d6_implement: Mapped[str | None] = mapped_column(Text, nullable=True, comment="D6 实施与验证")
    d7_prevent: Mapped[str | None] = mapped_column(Text, nullable=True, comment="D7 预防再发")
    d8_closeout: Mapped[str | None] = mapped_column(Text, nullable=True, comment="D8 结案与表彰")
    owner: Mapped[str] = mapped_column(String(64), default="", comment="责任人账号")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="完成期限")
    verify_result: Mapped[str] = mapped_column(String(16), default="", comment="pass/fail（验证结论）")
    verify_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="验证日期")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True, comment="见 CAPA_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")
    supplier_audit_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="来源供应商审核单 id"
    )


class InternalAudit(BaseModel):
    """内部审核（`qms_internal_audit`）。单号 `IA` 自动取号。"""

    __tablename__ = "qms_internal_audit"
    __table_args__ = (UniqueConstraint("audit_no", "deleted", name="uq_qms_internal_audit_no"),)

    audit_no: Mapped[str] = mapped_column(String(32), index=True, comment="内审单号 IA-…")
    audit_type: Mapped[str] = mapped_column(String(16), default="", comment="system/process/product/supplier")
    scope: Mapped[str | None] = mapped_column(Text, nullable=True, comment="审核范围")
    audit_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="审核日期")
    auditor: Mapped[str] = mapped_column(String(64), default="", comment="审核员账号")
    auditee: Mapped[str] = mapped_column(String(128), default="", comment="受审核方")
    findings_count: Mapped[int] = mapped_column(Integer, default=0, comment="发现项数")
    nc_count: Mapped[int] = mapped_column(Integer, default=0, comment="不合格项数")
    report_path: Mapped[str] = mapped_column(String(500), default="", comment="审核报告路径")
    status: Mapped[str] = mapped_column(String(16), default="planned", index=True, comment="见 INTERNAL_AUDIT_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class QualityKpi(BaseModel):
    """质量 KPI（`qms_kpi`）。`kpi_code` **手填、不发号**，唯一键是 `(kpi_code, period, deleted)`。"""

    __tablename__ = "qms_kpi"
    __table_args__ = (UniqueConstraint("kpi_code", "period", "deleted", name="uq_qms_kpi_code_period"),)

    kpi_code: Mapped[str] = mapped_column(String(64), index=True, comment="KPI 编码（手填）")
    kpi_name: Mapped[str] = mapped_column(String(128), default="", comment="KPI 名称")
    period: Mapped[str] = mapped_column(String(8), default="", index=True, comment="统计期间 YYYY-MM")
    target: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="目标值")
    actual: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="实际值")
    unit: Mapped[str] = mapped_column(String(16), default="", comment="单位（%/次/天…）")
    owner: Mapped[str] = mapped_column(String(64), default="", comment="责任人账号")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, comment="见 KPI_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")
