"""EHS 域模型（模型中心 0.38.0）。

六张表：环境监测记录 / 烘箱记录 / 危化品台账 / 废弃物记录 / 能耗记录 / 销毁单。

口径：

- **环境监测记录与危化品不发号**：监测点位（`point_code`）与危化品编码（`chemical_code`）
  是物理标识，由人编；环境记录的唯一键是 `(point_code, record_date, shift, deleted)`
  —— 同一监测点位同一班次一天只记一条。
- **危化品不落「低库存」状态**：状态只有 `normal` / `disabled`（台账生命周期），
  低库存是**读时**算出来的 `statusHint`（改了库存不必再改状态，也不会与数量漂移）。
- **销毁单接审批引擎**：`mc_destroy_record` 绑定（`pass_through=False`），提交 / 批准 / 驳回
  三条边 engine-bound，人工流转端点一律 67007；批准后走「执行销毁」人工边，
  该边带「必须有见证人」守卫。
- **不建外键**：对项目 / 零件 / 设备 / 人员的引用一律字符串软引用，存在性由写入时校验。
"""

from datetime import date

from sqlalchemy import BigInteger, Date, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class EnvRecord(BaseModel):
    """环境监测记录（`ehs_env_record`）。**不发号** —— 点位码手填。"""

    __tablename__ = "ehs_env_record"
    __table_args__ = (
        UniqueConstraint("point_code", "record_date", "shift", "deleted", name="uq_ehs_env_record_point"),
    )

    point_code: Mapped[str] = mapped_column(String(64), index=True, comment="监测点位编码（手填）")
    zone: Mapped[str] = mapped_column(String(64), default="", index=True, comment="所在区域")
    zone_level: Mapped[str] = mapped_column(
        String(16), default="", comment="字典 mc_zone_level：green/yellow/red/white"
    )
    record_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="记录日期")
    shift: Mapped[str] = mapped_column(String(16), default="day", comment="班次：day/night")
    temperature: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="温度 ℃")
    humidity: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="相对湿度 %")
    pressure: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="压差 Pa")
    dust: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="粉尘 mg/m³")
    noise: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="噪声 dB(A)")
    illuminance: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="照度 lx")
    result: Mapped[str] = mapped_column(String(16), default="", comment="normal/abnormal")
    recorder: Mapped[str] = mapped_column(String(64), default="", comment="记录人账号")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="见 ENV_RECORD_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class OvenRecord(BaseModel):
    """烘箱记录（`ehs_oven_record`）。单号 `OV` 自动取号。"""

    __tablename__ = "ehs_oven_record"
    __table_args__ = (UniqueConstraint("oven_record_no", "deleted", name="uq_ehs_oven_record_no"),)

    oven_record_no: Mapped[str] = mapped_column(String(32), index=True, comment="烘箱记录单号 OV-…")
    oven_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="烘箱设备编号（ast_equipment）")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    part_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="零件号（ast_item.code）")
    bake_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="烘烤日期")
    temperature: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="设定温度 ℃")
    duration_hours: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True, comment="保温时长（小时）")
    curve: Mapped[str | None] = mapped_column(Text, nullable=True, comment="温度曲线（JSON 文本）")
    operator: Mapped[str] = mapped_column(String(64), default="", comment="操作人账号")
    result: Mapped[str] = mapped_column(String(16), default="", comment="pass/fail")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="见 OVEN_RECORD_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class Chemical(BaseModel):
    """危化品台账（`ehs_chemical`）。**不发号** —— 危化品编码手填。

    状态只有 `normal` / `disabled`；低库存走**读时** `statusHint='low'`，库里不落这个态。
    """

    __tablename__ = "ehs_chemical"
    __table_args__ = (UniqueConstraint("chemical_code", "deleted", name="uq_ehs_chemical_code"),)

    chemical_code: Mapped[str] = mapped_column(String(64), index=True, comment="危化品编码（手填）")
    name: Mapped[str] = mapped_column(String(128), default="", comment="名称")
    cas_no: Mapped[str] = mapped_column(String(32), default="", comment="CAS 号")
    category: Mapped[str] = mapped_column(
        String(16), default="", comment="flammable/corrosive/toxic/oxidizer/explosive"
    )
    spec: Mapped[str] = mapped_column(String(64), default="", comment="规格")
    unit: Mapped[str] = mapped_column(String(16), default="", comment="单位（kg/L/瓶…）")
    storage_location: Mapped[str] = mapped_column(String(128), default="", comment="存放位置")
    stock_qty: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="当前库存")
    safety_stock: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="安全库存")
    msds_path: Mapped[str] = mapped_column(String(500), default="", comment="MSDS 文件路径")
    expire_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="有效期至")
    owner: Mapped[str] = mapped_column(String(64), default="", comment="责任人账号")
    status: Mapped[str] = mapped_column(String(16), default="normal", index=True, comment="见 CHEMICAL_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class WasteRecord(BaseModel):
    """废弃物记录（`ehs_waste_record`）。单号 `WR` 自动取号。

    状态机 `recorded → stored → disposed`（产生 → 入暂存间 → 处置）。
    """

    __tablename__ = "ehs_waste_record"
    __table_args__ = (UniqueConstraint("waste_no", "deleted", name="uq_ehs_waste_record_no"),)

    waste_no: Mapped[str] = mapped_column(String(32), index=True, comment="废弃物单号 WR-…")
    waste_type: Mapped[str] = mapped_column(String(16), default="", index=True, comment="字典 mc_waste_type")
    source: Mapped[str] = mapped_column(String(128), default="", comment="产生来源（工序 / 区域）")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    qty: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="数量")
    unit: Mapped[str] = mapped_column(String(16), default="", comment="单位")
    storage_location: Mapped[str] = mapped_column(String(128), default="", comment="暂存位置")
    dispose_method: Mapped[str] = mapped_column(String(16), default="", comment="处置方式（处置时必填）")
    dispose_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="处置日期（处置时必填）")
    disposer: Mapped[str] = mapped_column(String(64), default="", comment="处置人账号")
    status: Mapped[str] = mapped_column(String(16), default="recorded", index=True, comment="见 WASTE_RECORD_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class EnergyRecord(BaseModel):
    """能耗记录（`ehs_energy_record`）。单号 `ER` 自动取号。"""

    __tablename__ = "ehs_energy_record"
    __table_args__ = (UniqueConstraint("energy_no", "deleted", name="uq_ehs_energy_record_no"),)

    energy_no: Mapped[str] = mapped_column(String(32), index=True, comment="能耗单号 ER-…")
    energy_scope: Mapped[str] = mapped_column(String(16), default="", index=True, comment="字典 mc_energy_scope")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号（可空 = 全厂）")
    equipment_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="设备编号（ast_equipment）")
    period: Mapped[str] = mapped_column(String(7), default="", index=True, comment="归期 YYYY-MM")
    record_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="记录日期")
    amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="用量")
    unit: Mapped[str] = mapped_column(String(16), default="", comment="单位（kWh / m³ / Nm³）")
    meter_no: Mapped[str] = mapped_column(String(64), default="", comment="表计编号")
    recorder: Mapped[str] = mapped_column(String(64), default="", comment="记录人账号")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="见 ENERGY_RECORD_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class DestroyRecord(BaseModel):
    """数据与样件销毁单（`ehs_destroy_record`）。单号 `DS` 自动取号。

    **接审批引擎**：`mc_destroy_record` 绑定（`pass_through=False`），提交 / 批准 / 驳回
    三条边 engine-bound；批准后走「执行销毁」人工边（带「必须有见证人」守卫）。
    """

    __tablename__ = "ehs_destroy_record"
    __table_args__ = (UniqueConstraint("destroy_no", "deleted", name="uq_ehs_destroy_record_no"),)

    destroy_no: Mapped[str] = mapped_column(String(32), index=True, comment="销毁单号 DS-…")
    object_type: Mapped[str] = mapped_column(
        String(16), default="", index=True, comment="data_asset/prototype/part/document"
    )
    object_ref: Mapped[str] = mapped_column(
        String(64), default="", index=True, comment="销毁对象标识（资产码/样件号…）"
    )
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True, comment="销毁原因")
    method: Mapped[str] = mapped_column(String(16), default="", comment="shred/demagnetize/incinerate/crush/other")
    qty: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="数量")
    witness: Mapped[str] = mapped_column(String(64), default="", comment="见证人账号（执行销毁时必填）")
    executor: Mapped[str] = mapped_column(String(64), default="", comment="执行人账号")
    destroy_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="销毁日期")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, comment="见 DESTROY_RECORD_FLOW")
    flow_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="审批实例 id")
    reject_reason: Mapped[str] = mapped_column(String(500), default="", comment="驳回意见")
    remark: Mapped[str] = mapped_column(String(500), default="")
