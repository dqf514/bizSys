"""模型中心 0.37.0 —— 资产运维六张台账（`ast_` 前缀，沿用 `equipment_models.py` 的分文件惯例）。

| 表 | 单号 | 状态机 |
| --- | --- | --- |
| `ast_maint_order` | `MT` 自动取号 | pending/in_progress/done/delayed |
| `ast_calibration` | `calib_no` **手填** | active/void（台账生命周期） |
| `ast_fixture` | `fixture_no` **手填** | in_use/maintenance/scrapped |
| `ast_software_license` | `license_no` **手填** | active/void（台账生命周期） |
| `ast_plate_log` | `plate_no` **手填** | in_use/verified/disabled |
| `ast_turntable_job` | `TT` 自动取号 | pending/in_progress/done |

三条口径（**别改**）：

1. **校准 / 软件许可的 `status` 是台账生命周期（`active` / `void`），不是有效期** ——
   有效期一律**读时算**（`valid_until` / `expire_date` 与今天比），出参给 `statusHint`
   （`valid|due_soon|overdue` / `active|renew_due|expired`），**库里不落有效期状态**。
   之所以仍要有 `status` 列，是因为统一台账路由（`modelcenter/ledger.py`）的
   counts 与 `out_base` 依赖 `model.status` —— 但它只回答「这条台账还在不在用」。
2. **软件许可的业务版本号是 `sw_version`，不是 `version`** —— `BaseModel.version` 是乐观锁列。
3. **不建外键**：`equipment_no` / `asset_no` 一律字符串软引用，存在性由写入时校验
   （`modelcenter/refs.py::KINDS["equipment"]` / `KINDS["tool"]`）。

`ast_maint_order.delayed` 是**落库状态**（每日扫描写，逾期未完成时置位），不是读时派生。
"""

from datetime import date

from sqlalchemy import BigInteger, Date, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class MaintOrder(BaseModel):
    """设备保养 / 维修工单（`ast_maint_order`）。单号 `MT` 自动取号。

    `delayed` 由每日扫描落库（S6 `modelcenter/scheduler.py`），手工也可走 `delay` 边
    （必须填 `delay_reason`）。
    """

    __tablename__ = "ast_maint_order"
    __table_args__ = (UniqueConstraint("order_no", "deleted", name="uq_ast_maint_order_no"),)

    order_no: Mapped[str] = mapped_column(String(32), index=True, comment="保养单号 MT-…")
    equipment_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="设备编号 ast_equipment")
    equipment_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="ast_equipment.id")
    order_type: Mapped[str] = mapped_column(String(16), default="", comment="maintain 保养/repair 维修/overhaul 大修")
    plan_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="计划日期")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="开始日期")
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="完成日期")
    maintainer: Mapped[str] = mapped_column(String(64), default="", comment="保养人账号")
    content: Mapped[str | None] = mapped_column(Text, nullable=True, comment="保养/维修内容")
    result: Mapped[str | None] = mapped_column(Text, nullable=True, comment="完成情况")
    cost: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="费用")
    delay_reason: Mapped[str] = mapped_column(String(500), default="", comment="延迟原因（delay 边必填）")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="见 MAINT_ORDER_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class Calibration(BaseModel):
    """计量校准台账（`ast_calibration`）。`calib_no` **手填、不发号**。

    `status` = 台账生命周期（`active` 在用 / `void` 作废）；
    **有效期读时算** —— 出参 `statusHint` = `valid|due_soon|overdue`，库里没有这个值。
    """

    __tablename__ = "ast_calibration"
    __table_args__ = (UniqueConstraint("calib_no", "deleted", name="uq_ast_calibration_no"),)

    calib_no: Mapped[str] = mapped_column(String(64), index=True, comment="校准证书号（手填）")
    asset_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="受校器具编号")
    asset_name: Mapped[str] = mapped_column(String(128), default="", comment="受校器具名称")
    calib_type: Mapped[str] = mapped_column(String(16), default="", comment="internal 内部/external 外部")
    agency: Mapped[str] = mapped_column(String(128), default="", comment="校准机构")
    calib_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="校准日期")
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="有效期至")
    cycle_days: Mapped[int] = mapped_column(Integer, default=365, comment="校准周期（天）")
    result: Mapped[str] = mapped_column(String(16), default="", comment="pass/adjust/fail")
    file_path: Mapped[str] = mapped_column(String(500), default="", comment="证书文件路径")
    status: Mapped[str] = mapped_column(String(16), default="active", index=True, comment="台账生命周期 active/void")
    remark: Mapped[str] = mapped_column(String(500), default="")


class Fixture(BaseModel):
    """工装夹具台账（`ast_fixture`）。`fixture_no` **手填、不发号**。

    寿命按使用次数计：`life_uses` 为额定次数，`used_count` 为已用次数，
    出参给 `lifeRate`（已用/额定）与 `lifeHint`（`ok|near_limit|over_limit`），均读时算。
    """

    __tablename__ = "ast_fixture"
    __table_args__ = (UniqueConstraint("fixture_no", "deleted", name="uq_ast_fixture_no"),)

    fixture_no: Mapped[str] = mapped_column(String(64), index=True, comment="工装编号（手填）")
    fixture_name: Mapped[str] = mapped_column(String(128), default="", comment="工装名称")
    fixture_type: Mapped[str] = mapped_column(String(16), default="", comment="字典 mc_tool_type")
    part_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="适用零件号")
    workshop: Mapped[str] = mapped_column(String(64), default="", comment="所属车间")
    location: Mapped[str] = mapped_column(String(128), default="", comment="存放位置")
    life_uses: Mapped[int] = mapped_column(Integer, default=0, comment="额定使用次数（0=不限）")
    used_count: Mapped[int] = mapped_column(Integer, default=0, comment="已用次数")
    last_verify_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="上次验证日期")
    next_verify_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="下次验证日期")
    status: Mapped[str] = mapped_column(String(16), default="in_use", index=True, comment="见 FIXTURE_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class SoftwareLicense(BaseModel):
    """软件许可台账（`ast_software_license`）。`license_no` **手填、不发号**。

    `status` = 台账生命周期（`active` 在用 / `void` 作废）；
    **到期读时算** —— 出参 `statusHint` = `active|renew_due|expired`。
    业务版本号是 **`sw_version`**，不是乐观锁 `version`。
    """

    __tablename__ = "ast_software_license"
    __table_args__ = (UniqueConstraint("license_no", "deleted", name="uq_ast_software_license_no"),)

    license_no: Mapped[str] = mapped_column(String(64), index=True, comment="许可编号（手填）")
    software_name: Mapped[str] = mapped_column(String(128), default="", comment="软件名称")
    sw_version: Mapped[str] = mapped_column(String(64), default="", comment="软件版本号（不是乐观锁 version）")
    vendor: Mapped[str] = mapped_column(String(128), default="", comment="供应商")
    license_type: Mapped[str] = mapped_column(String(16), default="", comment="perpetual/subscription/trial")
    seats: Mapped[int] = mapped_column(Integer, default=1, comment="授权席位数")
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="采购日期")
    expire_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="到期日期")
    cost: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="费用")
    owner: Mapped[str] = mapped_column(String(64), default="", comment="责任人账号")
    equipment_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="绑定设备编号")
    status: Mapped[str] = mapped_column(String(16), default="active", index=True, comment="台账生命周期 active/void")
    remark: Mapped[str] = mapped_column(String(500), default="")


class PlateLog(BaseModel):
    """铸铁平台台账（`ast_plate_log`）。`plate_no` **手填、不发号**（平台号是物理编码）。"""

    __tablename__ = "ast_plate_log"
    __table_args__ = (UniqueConstraint("plate_no", "deleted", name="uq_ast_plate_log_no"),)

    plate_no: Mapped[str] = mapped_column(String(64), index=True, comment="平台编号（手填）")
    plate_name: Mapped[str] = mapped_column(String(128), default="", comment="平台名称")
    spec: Mapped[str] = mapped_column(String(255), default="", comment="规格尺寸")
    workshop: Mapped[str] = mapped_column(String(64), default="", index=True, comment="所属车间")
    location: Mapped[str] = mapped_column(String(128), default="", comment="安装位置")
    precision_grade: Mapped[str] = mapped_column(String(16), default="", comment="精度等级")
    verify_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="上次检定日期")
    next_verify_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="下次检定日期")
    status: Mapped[str] = mapped_column(String(16), default="in_use", index=True, comment="见 PLATE_LOG_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class TurntableJob(BaseModel):
    """转台作业台账（`ast_turntable_job`）。单号 `TT` 自动取号。"""

    __tablename__ = "ast_turntable_job"
    __table_args__ = (UniqueConstraint("job_no", "deleted", name="uq_ast_turntable_job_no"),)

    job_no: Mapped[str] = mapped_column(String(32), index=True, comment="转台作业单号 TT-…")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    part_no: Mapped[str] = mapped_column(String(64), default="", comment="零件号")
    work_order_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="关联工单号")
    plate_no: Mapped[str] = mapped_column(String(64), default="", comment="所用平台编号 ast_plate_log")
    job_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="作业日期")
    angle: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True, comment="转角（度）")
    operator: Mapped[str] = mapped_column(String(64), default="", comment="操作人账号")
    duration_hours: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True, comment="占用工时")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="见 TURNTABLE_JOB_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


__all__ = [
    "MaintOrder",
    "Calibration",
    "Fixture",
    "SoftwareLicense",
    "PlateLog",
    "TurntableJob",
]
