"""资产计量与校准 B1b（0.45.0）：期间核查 / 不确定度 / 标准物质 / 溯源链。

与 `metrology_models.py` 同域，单独成文件只为控制单文件体积；`metrology_models.py`
在末尾 `import` 本模块，保证 `Base.metadata` 与 `alembic/env.py` 能看到全部表。
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import BigInteger, Boolean, Date, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class CheckTemplate(BaseModel):
    """期间核查方法模板（`ast_check_template`）。"""

    __tablename__ = "ast_check_template"
    __table_args__ = (UniqueConstraint("template_no", "deleted", name="uq_ast_check_template_no"),)

    template_no: Mapped[str] = mapped_column(String(32), index=True, comment="模板编号 MB-…")
    name: Mapped[str] = mapped_column(String(128), comment="模板名称")
    instrument_type: Mapped[str] = mapped_column(
        String(16), default="general", index=True, comment="verify/calibrate/check/general"
    )
    apply_scope: Mapped[str] = mapped_column(String(128), default="", comment="适用范围")
    method: Mapped[str | None] = mapped_column(Text, nullable=True, comment="核查方法")
    env_requirement: Mapped[str] = mapped_column(String(255), default="", comment="环境要求")
    criteria: Mapped[str | None] = mapped_column(Text, nullable=True, comment="判定依据")
    cycle_months: Mapped[int] = mapped_column(Integer, default=6, comment="建议周期（月）")
    sdr: Mapped[float | None] = mapped_column(Numeric(18, 6), nullable=True, comment="SDR / 标准偏差")
    tpl_version: Mapped[int] = mapped_column(Integer, default=1, comment="模板版本号")
    status: Mapped[str] = mapped_column(String(16), default="enabled", index=True, comment="enabled/disabled")
    remark: Mapped[str] = mapped_column(String(500), default="")


class CheckRecord(BaseModel):
    """期间核查记录（`ast_check_record`）。单号 `HC` 取号。

    判定：`|实测 - 参考| / SDR`；`<=0.8` PASS、`0.8~1.0` SUSPECT、`>1` FAIL。
    """

    __tablename__ = "ast_check_record"
    __table_args__ = (UniqueConstraint("check_no", "deleted", name="uq_ast_check_record_no"),)

    check_no: Mapped[str] = mapped_column(String(32), index=True, comment="核查单号 HC-…")
    instrument_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_metrology_instrument.id")
    instrument_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="器具编号冗余")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="ast_resource.id")
    instrument_name: Mapped[str] = mapped_column(String(128), default="", comment="器具名称冗余")
    template_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="ast_check_template.id")
    template_name: Mapped[str] = mapped_column(String(128), default="", comment="模板名冗余")
    method: Mapped[str | None] = mapped_column(Text, nullable=True, comment="方法快照")
    check_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="核查日期")
    next_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="下次核查日期")
    trigger_type: Mapped[str] = mapped_column(
        String(24), default="manual", index=True, comment="manual/maint_done/location/modify/env_limit"
    )
    env_temp: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="环境温度")
    env_humidity: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="环境湿度")
    env_pressure: Mapped[str] = mapped_column(String(64), default="", comment="气压/其他环境")
    measured_json: Mapped[str | None] = mapped_column(Text, nullable=True, comment="逐项实测 JSON")
    param_name: Mapped[str] = mapped_column(String(64), default="", comment="参数名")
    measured_value: Mapped[float | None] = mapped_column(Numeric(18, 6), nullable=True, comment="实测值")
    reference_value: Mapped[float | None] = mapped_column(Numeric(18, 6), nullable=True, comment="参考值")
    sdr: Mapped[float | None] = mapped_column(Numeric(18, 6), nullable=True, comment="SDR")
    deviation_ratio: Mapped[float | None] = mapped_column(Numeric(18, 6), nullable=True, comment="偏差比")
    judge_mode: Mapped[str] = mapped_column(String(16), default="manual", comment="auto/manual")
    auto_conclusion: Mapped[str] = mapped_column(String(16), default="", comment="pass/fail/suspect")
    result: Mapped[str] = mapped_column(String(16), default="pass", index=True, comment="pass/fail/deviate")
    conclusion: Mapped[str] = mapped_column(String(255), default="", comment="人工结论")
    deviation_desc: Mapped[str | None] = mapped_column(Text, nullable=True, comment="偏差描述")
    deviation_action: Mapped[str | None] = mapped_column(Text, nullable=True, comment="偏差处置")
    deviation_status: Mapped[str] = mapped_column(
        String(16), default="none", index=True, comment="none/open/doing/closed"
    )
    handler: Mapped[str] = mapped_column(String(64), default="", comment="处理人")
    close_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="闭环日期")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="pending/processing/closed")
    remark: Mapped[str] = mapped_column(String(500), default="")


class UncertaintyRecord(BaseModel):
    """测量不确定度评定记录（`ast_uncertainty_record`）。单号 `BD` 取号。"""

    __tablename__ = "ast_uncertainty_record"
    __table_args__ = (UniqueConstraint("record_no", "deleted", name="uq_ast_uncertainty_record_no"),)

    record_no: Mapped[str] = mapped_column(String(32), index=True, comment="评定单号 BD-…")
    instrument_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_metrology_instrument.id")
    instrument_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="器具编号冗余")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="ast_resource.id")
    instrument_name: Mapped[str] = mapped_column(String(128), default="", comment="器具名称冗余")
    parameter: Mapped[str] = mapped_column(String(128), comment="被测量/参数")
    method: Mapped[str] = mapped_column(String(200), default="", comment="评定方法")
    measure_range: Mapped[str] = mapped_column(String(128), default="", comment="测量范围")
    measured_value: Mapped[str] = mapped_column(String(128), default="", comment="测量结果（可含单位）")
    unit: Mapped[str] = mapped_column(String(20), default="", comment="单位")
    template_name: Mapped[str] = mapped_column(String(128), default="", comment="模板名")
    uc: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True, comment="合成标准不确定度 u_c")
    expanded_u: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True, comment="扩展不确定度 U")
    coverage_factor: Mapped[float] = mapped_column(Numeric(10, 4), default=2, comment="包含因子 k")
    confidence: Mapped[str] = mapped_column(String(20), default="95%", comment="置信概率")
    relative_u: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True, comment="相对不确定度 %")
    eval_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="评定日期")
    evaluator: Mapped[str] = mapped_column(String(64), default="", comment="评定人")
    reviewer: Mapped[str] = mapped_column(String(64), default="", comment="审核人")
    status: Mapped[str] = mapped_column(
        String(16), default="draft", index=True, comment="draft/reviewing/effective/void"
    )
    remark: Mapped[str | None] = mapped_column(Text, nullable=True, comment="备注")


class UncertaintyComponent(BaseModel):
    """不确定度分量（`ast_uncertainty_component`）。"""

    __tablename__ = "ast_uncertainty_component"

    record_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_uncertainty_record.id")
    sort_no: Mapped[int] = mapped_column(Integer, default=0, comment="排序")
    name: Mapped[str] = mapped_column(String(160), comment="分量名称")
    source: Mapped[str] = mapped_column(String(300), default="", comment="来源")
    type: Mapped[str] = mapped_column(String(1), default="B", comment="A/B")
    distribution: Mapped[str] = mapped_column(
        String(16), default="rect", comment="normal/rect/triangular/u_shape/other"
    )
    comp_value: Mapped[float] = mapped_column(Numeric(20, 10), default=0, comment="分量值")
    divisor: Mapped[float] = mapped_column(Numeric(10, 6), default=1, comment="除数")
    sensitivity: Mapped[float] = mapped_column(Numeric(20, 10), default=1, comment="灵敏系数")
    std_u: Mapped[float] = mapped_column(Numeric(20, 10), default=0, comment="标准不确定度 u_i")
    freedom: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True, comment="自由度")
    contribution: Mapped[float] = mapped_column(Numeric(12, 4), default=0, comment="贡献占比 %")
    remark: Mapped[str] = mapped_column(String(300), default="")


class CrmBatch(BaseModel):
    """标准物质批次（`ast_crm_batch`）。批次号手填、唯一。"""

    __tablename__ = "ast_crm_batch"
    __table_args__ = (UniqueConstraint("batch_no", "deleted", name="uq_ast_crm_batch_no"),)

    batch_no: Mapped[str] = mapped_column(String(64), index=True, comment="批次号")
    material_name: Mapped[str] = mapped_column(String(128), index=True, comment="标准物质名称")
    level: Mapped[str] = mapped_column(String(32), default="", comment="等级")
    certified_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="定值日期")
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="有效期至")
    stock_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0, comment="库存")
    initial_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0, comment="初始数量")
    unit: Mapped[str] = mapped_column(String(16), default="支", comment="单位")
    min_stock: Mapped[float] = mapped_column(Numeric(14, 3), default=0, comment="安全库存")
    manufacturer: Mapped[str] = mapped_column(String(128), default="", comment="研制/生产单位")
    storage: Mapped[str] = mapped_column(String(128), default="", comment="储存条件")
    cert_no: Mapped[str] = mapped_column(String(128), default="", comment="证书/定值报告号")
    status: Mapped[str] = mapped_column(String(16), default="active", index=True, comment="active/expired/disabled")
    remark: Mapped[str] = mapped_column(String(255), default="")


class CrmIssue(BaseModel):
    """标准物质领用（`ast_crm_issue`）。单号 `CQ` 取号；审批通过才扣库存。"""

    __tablename__ = "ast_crm_issue"
    __table_args__ = (UniqueConstraint("issue_no", "deleted", name="uq_ast_crm_issue_no"),)

    issue_no: Mapped[str] = mapped_column(String(32), index=True, comment="领用单号 CQ-…")
    batch_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_crm_batch.id")
    batch_no: Mapped[str] = mapped_column(String(64), default="", comment="批次号冗余")
    material_name: Mapped[str] = mapped_column(String(128), default="", comment="名称冗余")
    qty: Mapped[float] = mapped_column(Numeric(14, 3), comment="领用数量")
    unit: Mapped[str] = mapped_column(String(16), default="", comment="单位")
    purpose: Mapped[str] = mapped_column(String(255), default="", comment="用途")
    used_by: Mapped[str] = mapped_column(String(64), default="", comment="领用人")
    issue_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="领用日期")
    status: Mapped[str] = mapped_column(
        String(16), default="pending", index=True, comment="pending/approved/rejected"
    )
    reviewer: Mapped[str] = mapped_column(String(64), default="", comment="复核人")
    review_at: Mapped[date | None] = mapped_column(Date, nullable=True, comment="复核日期")
    review_remark: Mapped[str] = mapped_column(String(255), default="", comment="复核意见")
    stock_before: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True, comment="领用前库存")
    stock_after: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True, comment="领用后库存")
    remark: Mapped[str] = mapped_column(String(255), default="")


class TraceNode(BaseModel):
    """量值溯源节点（`ast_trace_node`）：器具 → 机构 → 社会公用标准 → 国家基准。"""

    __tablename__ = "ast_trace_node"

    node_type: Mapped[str] = mapped_column(String(16), index=True, comment="instrument/org/std/national")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="器具资源 id")
    code: Mapped[str] = mapped_column(String(80), default="", index=True, comment="节点编码")
    name: Mapped[str] = mapped_column(String(200), comment="节点名称")
    org_type: Mapped[str] = mapped_column(String(40), default="", comment="机构类型")
    cnas_no: Mapped[str] = mapped_column(String(60), default="", comment="CNAS/CMA 编号")
    scope: Mapped[str | None] = mapped_column(Text, nullable=True, comment="认可/授权范围")
    address: Mapped[str] = mapped_column(String(200), default="", comment="地址")
    contact: Mapped[str] = mapped_column(String(60), default="", comment="联系方式")
    cert_no: Mapped[str] = mapped_column(String(100), default="", comment="证书号")
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True, comment="有效期起")
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True, comment="有效期止")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True, comment="是否启用")
    remark: Mapped[str] = mapped_column(String(300), default="")


class TraceEdge(BaseModel):
    """量值溯源边（`ast_trace_edge`）：只能连相邻层级。"""

    __tablename__ = "ast_trace_edge"

    from_node_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="下级节点 id（低层级）")
    to_node_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="上级节点 id（高层级）")
    cert_no: Mapped[str] = mapped_column(String(100), default="", comment="校准证书号")
    cal_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="校准日期")
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True, comment="有效期至")
    measure_range: Mapped[str] = mapped_column(String(120), default="", comment="测量范围")
    uncertainty: Mapped[str] = mapped_column(String(120), default="", comment="不确定度")
    primary_edge: Mapped[bool] = mapped_column(Boolean, default=True, comment="是否主链边")
    remark: Mapped[str] = mapped_column(String(300), default="")
