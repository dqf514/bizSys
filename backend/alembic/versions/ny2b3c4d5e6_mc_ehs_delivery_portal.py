"""模型中心 EHS + 交付 + 集成（0.38.0）：9 张新表

模型中心（塑车云脑功能规格在 bizSys 内原生重建）第五批落库动作，**只建表、不扩列**：

**EHS（`ehs_*`，6 张）**

1. `ehs_env_record` —— 环境监测记录（**不发号**，点位码手填；唯一键 `(point_code, record_date, shift, deleted)`）；
2. `ehs_oven_record` —— 烘箱记录（`OV` 单号）；
3. `ehs_chemical` —— 危化品台账（**不发号**，编码手填；低库存是**读时** `statusHint`，库里不落这个态）；
4. `ehs_waste_record` —— 废弃物记录（`WR` 单号；`recorded → stored → disposed`）；
5. `ehs_energy_record` —— 能耗记录（`ER` 单号）；
6. `ehs_destroy_record` —— 数据与样件销毁单（`DS` 单号；**接审批引擎** `mc_destroy_record`）。

**交付（1 张）**

7. `prj_shipment` —— 项目发运单（`FY` 单号；`pending → shipped → signed`，另有 `void`）。
   本表**有真外键**（`project_id → prj_project.id`，与 `prj_project_task` 同口径），
   所以「一键清空」清单里 `ProjectShipment` 必须排在 `Project` **之前**。

**集成（2 张）**

8. `intg_link` —— 集成连接（`link_key` 手填、**不发号**；本期默认 `disabled`）；
9. `intg_job` —— 集成执行任务（**无业务唯一键**：同一推送失败后可重试多次）。

**手写而非 autogenerate**：`alembic check` 存量漂移早已是红的，autogenerate 会把不属于本次的
diff 一起吐出来；本迁移只关闭本批次自己的 diff，存量漂移保持原样。

**不建外键（除 `prj_shipment.project_id`）**：对项目 / 零件 / 设备 / 人员 / 连接的引用一律
**字符串软引用**，存在性由写入时校验（`modelcenter/refs.py`、`ehs/service.py::_check_destroy_object`）。
加外键会把「一键清空」与回收站彻底删除的顺序绑死 —— 与 0.32.0 资源引用同口径。

**MySQL 的 TEXT 列不能带 DEFAULT** → `curve` / `reason` / `payload` / `result` 一律 `nullable=True`。

**唯一键一律含 `deleted`**：软删时写行自身 id（`recycle.DELETED_AS_ID_TABLES`），单号可复用。
`intg_job` 没有唯一键，因此**不登记** `DELETED_AS_ID_TABLES`。

Revision ID: ny2b3c4d5e6
Revises: nx2b3c4d5e6
Create Date: 2026-12-14
"""

import sqlalchemy as sa

from alembic import op

revision = "ny2b3c4d5e6"
down_revision = "nx2b3c4d5e6"
branch_labels = None
depends_on = None

_BASE_COLS = [
    sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
    sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
    sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建人"),
    sa.Column("update_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
    sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新人"),
    sa.Column("version", sa.Integer(), nullable=True, comment="乐观锁版本"),
    sa.Column("deleted", sa.Integer(), nullable=False, comment="逻辑删除 0/1"),
]

#: 表名 → 需要建索引的列（与模型 `index=True` 一一对应；索引名走 SQLAlchemy 默认 `ix_<表>_<列>`）
_INDEXES: dict[str, tuple[str, ...]] = {
    "ehs_env_record": ("point_code", "zone", "record_date", "status"),
    "ehs_oven_record": ("oven_record_no", "oven_no", "project_no", "part_no", "bake_date", "status"),
    "ehs_chemical": ("chemical_code", "status"),
    "ehs_waste_record": ("waste_no", "waste_type", "project_no", "status"),
    "ehs_energy_record": (
        "energy_no",
        "energy_scope",
        "project_no",
        "equipment_no",
        "period",
        "record_date",
        "status",
    ),
    "ehs_destroy_record": (
        "destroy_no",
        "object_type",
        "object_ref",
        "project_no",
        "status",
        "flow_instance_id",
    ),
    "prj_shipment": (
        "shipment_no",
        "project_id",
        "project_no",
        "customer_id",
        "wbs_code",
        "ship_date",
        "status",
    ),
    "intg_link": ("link_key", "system", "status"),
    "intg_job": ("link_key", "biz_type", "biz_no", "status"),
}


def upgrade() -> None:
    # ---------------- EHS ----------------
    op.create_table(
        "ehs_env_record",
        sa.Column("point_code", sa.String(64), nullable=False, comment="监测点位编码（手填，不发号）"),
        sa.Column("zone", sa.String(64), nullable=False, server_default="", comment="所在区域"),
        sa.Column(
            "zone_level", sa.String(16), nullable=False, server_default="", comment="字典 mc_zone_level：green/yellow/red/white"
        ),
        sa.Column("record_date", sa.Date(), nullable=True, comment="记录日期"),
        sa.Column("shift", sa.String(16), nullable=False, server_default="day", comment="班次 day/night"),
        sa.Column("temperature", sa.Numeric(8, 2), nullable=True, comment="温度 ℃"),
        sa.Column("humidity", sa.Numeric(8, 2), nullable=True, comment="相对湿度 %"),
        sa.Column("pressure", sa.Numeric(8, 2), nullable=True, comment="压差 Pa"),
        sa.Column("dust", sa.Numeric(8, 2), nullable=True, comment="粉尘 mg/m³"),
        sa.Column("noise", sa.Numeric(8, 2), nullable=True, comment="噪声 dB(A)"),
        sa.Column("illuminance", sa.Numeric(8, 2), nullable=True, comment="照度 lx"),
        sa.Column("result", sa.String(16), nullable=False, server_default="", comment="normal/abnormal"),
        sa.Column("recorder", sa.String(64), nullable=False, server_default="", comment="记录人账号"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="见 ENV_RECORD_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("point_code", "record_date", "shift", "deleted", name="uq_ehs_env_record_point"),
    )

    op.create_table(
        "ehs_oven_record",
        sa.Column("oven_record_no", sa.String(32), nullable=False, comment="烘箱记录单号 OV-…"),
        sa.Column("oven_no", sa.String(64), nullable=False, server_default="", comment="烘箱设备编号（ast_equipment）"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("part_no", sa.String(64), nullable=False, server_default="", comment="零件号（ast_item.code）"),
        sa.Column("bake_date", sa.Date(), nullable=True, comment="烘烤日期"),
        sa.Column("temperature", sa.Numeric(8, 2), nullable=True, comment="设定温度 ℃"),
        sa.Column("duration_hours", sa.Numeric(8, 2), nullable=True, comment="保温时长（小时）"),
        sa.Column("curve", sa.Text(), nullable=True, comment="温度曲线（JSON 文本）"),
        sa.Column("operator", sa.String(64), nullable=False, server_default="", comment="操作人账号"),
        sa.Column("result", sa.String(16), nullable=False, server_default="", comment="pass/fail"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="见 OVEN_RECORD_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("oven_record_no", "deleted", name="uq_ehs_oven_record_no"),
    )

    op.create_table(
        "ehs_chemical",
        sa.Column("chemical_code", sa.String(64), nullable=False, comment="危化品编码（手填，不发号）"),
        sa.Column("name", sa.String(128), nullable=False, server_default="", comment="名称"),
        sa.Column("cas_no", sa.String(32), nullable=False, server_default="", comment="CAS 号"),
        sa.Column(
            "category",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="flammable/corrosive/toxic/oxidizer/explosive",
        ),
        sa.Column("spec", sa.String(64), nullable=False, server_default="", comment="规格"),
        sa.Column("unit", sa.String(16), nullable=False, server_default="", comment="单位（kg/L/瓶…）"),
        sa.Column("storage_location", sa.String(128), nullable=False, server_default="", comment="存放位置"),
        sa.Column("stock_qty", sa.Numeric(12, 2), nullable=True, comment="当前库存"),
        sa.Column("safety_stock", sa.Numeric(12, 2), nullable=True, comment="安全库存"),
        sa.Column("msds_path", sa.String(500), nullable=False, server_default="", comment="MSDS 文件路径"),
        sa.Column("expire_date", sa.Date(), nullable=True, comment="有效期至"),
        sa.Column("owner", sa.String(64), nullable=False, server_default="", comment="责任人账号"),
        sa.Column(
            "status",
            sa.String(16),
            nullable=False,
            server_default="normal",
            comment="见 CHEMICAL_FLOW（低库存是读时 statusHint，不落库）",
        ),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chemical_code", "deleted", name="uq_ehs_chemical_code"),
    )

    op.create_table(
        "ehs_waste_record",
        sa.Column("waste_no", sa.String(32), nullable=False, comment="废弃物单号 WR-…"),
        sa.Column("waste_type", sa.String(16), nullable=False, server_default="", comment="字典 mc_waste_type"),
        sa.Column("source", sa.String(128), nullable=False, server_default="", comment="产生来源（工序 / 区域）"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("qty", sa.Numeric(12, 2), nullable=True, comment="数量"),
        sa.Column("unit", sa.String(16), nullable=False, server_default="", comment="单位"),
        sa.Column("storage_location", sa.String(128), nullable=False, server_default="", comment="暂存位置"),
        sa.Column("dispose_method", sa.String(16), nullable=False, server_default="", comment="处置方式（处置时必填）"),
        sa.Column("dispose_date", sa.Date(), nullable=True, comment="处置日期（处置时必填）"),
        sa.Column("disposer", sa.String(64), nullable=False, server_default="", comment="处置人账号"),
        sa.Column("status", sa.String(16), nullable=False, server_default="recorded", comment="见 WASTE_RECORD_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("waste_no", "deleted", name="uq_ehs_waste_record_no"),
    )

    op.create_table(
        "ehs_energy_record",
        sa.Column("energy_no", sa.String(32), nullable=False, comment="能耗单号 ER-…"),
        sa.Column("energy_scope", sa.String(16), nullable=False, server_default="", comment="字典 mc_energy_scope"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号（可空 = 全厂）"),
        sa.Column("equipment_no", sa.String(64), nullable=False, server_default="", comment="设备编号（ast_equipment）"),
        sa.Column("period", sa.String(7), nullable=False, server_default="", comment="归期 YYYY-MM"),
        sa.Column("record_date", sa.Date(), nullable=True, comment="记录日期"),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True, comment="用量"),
        sa.Column("unit", sa.String(16), nullable=False, server_default="", comment="单位（kWh / m³ / Nm³）"),
        sa.Column("meter_no", sa.String(64), nullable=False, server_default="", comment="表计编号"),
        sa.Column("recorder", sa.String(64), nullable=False, server_default="", comment="记录人账号"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="见 ENERGY_RECORD_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("energy_no", "deleted", name="uq_ehs_energy_record_no"),
    )

    op.create_table(
        "ehs_destroy_record",
        sa.Column("destroy_no", sa.String(32), nullable=False, comment="销毁单号 DS-…"),
        sa.Column(
            "object_type", sa.String(16), nullable=False, server_default="", comment="data_asset/prototype/part/document"
        ),
        sa.Column("object_ref", sa.String(64), nullable=False, server_default="", comment="销毁对象标识（资产码/样件号…）"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("reason", sa.Text(), nullable=True, comment="销毁原因"),
        sa.Column(
            "method", sa.String(16), nullable=False, server_default="", comment="shred/demagnetize/incinerate/crush/other"
        ),
        sa.Column("qty", sa.Numeric(12, 2), nullable=True, comment="数量"),
        sa.Column("witness", sa.String(64), nullable=False, server_default="", comment="见证人账号（执行销毁时必填）"),
        sa.Column("executor", sa.String(64), nullable=False, server_default="", comment="执行人账号"),
        sa.Column("destroy_date", sa.Date(), nullable=True, comment="销毁日期"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft", comment="见 DESTROY_RECORD_FLOW"),
        sa.Column("flow_instance_id", sa.BigInteger(), nullable=True, comment="审批实例 approval_instance.id"),
        sa.Column("reject_reason", sa.String(500), nullable=False, server_default="", comment="驳回意见"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("destroy_no", "deleted", name="uq_ehs_destroy_record_no"),
    )

    # ---------------- 交付 ----------------
    op.create_table(
        "prj_shipment",
        sa.Column("shipment_no", sa.String(32), nullable=False, comment="发运单号 FY-…"),
        sa.Column("project_id", sa.BigInteger(), nullable=False, comment="所属项目 prj_project.id"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="项目编号冗余"),
        sa.Column("wbs_code", sa.String(32), nullable=False, server_default="", comment="归属 WBS 编码（自动单据幂等用）"),
        sa.Column("customer_id", sa.BigInteger(), nullable=True, comment="客户 id（门户过滤用）"),
        sa.Column("customer_name", sa.String(128), nullable=False, server_default="", comment="客户名称冗余"),
        sa.Column("plan_date", sa.Date(), nullable=True, comment="计划发运日期"),
        sa.Column("ship_date", sa.Date(), nullable=True, comment="实际发运日期（发运时必填）"),
        sa.Column("carrier", sa.String(64), nullable=False, server_default="", comment="承运商"),
        sa.Column("tracking_no", sa.String(64), nullable=False, server_default="", comment="运单号"),
        sa.Column("address", sa.String(255), nullable=False, server_default="", comment="收货地址"),
        sa.Column("contact", sa.String(64), nullable=False, server_default="", comment="收货联系人"),
        sa.Column("contact_phone", sa.String(32), nullable=False, server_default="", comment="联系电话"),
        sa.Column("qty", sa.Numeric(12, 2), nullable=True, comment="数量"),
        sa.Column("weight", sa.Numeric(12, 2), nullable=True, comment="重量(kg)"),
        sa.Column("package_count", sa.Integer(), nullable=True, comment="件数"),
        sa.Column("sign_date", sa.Date(), nullable=True, comment="签收日期（签收时必填）"),
        sa.Column("signer", sa.String(64), nullable=False, server_default="", comment="签收人（签收时必填）"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="见 SHIPMENT_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("shipment_no", "deleted", name="uq_prj_shipment_no"),
        sa.ForeignKeyConstraint(["project_id"], ["prj_project.id"]),
    )

    # ---------------- 集成 ----------------
    op.create_table(
        "intg_link",
        sa.Column("link_key", sa.String(64), nullable=False, comment="连接键（wecom / email / wtcs …，手填不发号）"),
        sa.Column("name", sa.String(128), nullable=False, server_default="", comment="名称"),
        sa.Column("system", sa.String(32), nullable=False, server_default="", comment="对接系统类型"),
        sa.Column(
            "direction",
            sa.String(16),
            nullable=False,
            server_default="outbound",
            comment="inbound / outbound / bidirectional",
        ),
        sa.Column("endpoint", sa.String(255), nullable=False, server_default="", comment="对端地址（可空）"),
        sa.Column(
            "status", sa.String(16), nullable=False, server_default="disabled", comment="active / disabled（本期默认停用）"
        ),
        sa.Column("last_sync_at", sa.DateTime(), nullable=True, comment="最近一次成功执行时间"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("link_key", "deleted", name="uq_intg_link_key"),
    )

    op.create_table(
        "intg_job",
        sa.Column("link_key", sa.String(64), nullable=False, comment="连接键（软引用 intg_link.link_key）"),
        sa.Column("direction", sa.String(16), nullable=False, server_default="outbound", comment="inbound / outbound"),
        sa.Column("biz_type", sa.String(64), nullable=False, server_default="", comment="业务类型（project / work_order …）"),
        sa.Column("biz_no", sa.String(64), nullable=False, server_default="", comment="业务单号"),
        sa.Column("payload", sa.Text(), nullable=True, comment="推送内容（JSON 文本）"),
        sa.Column(
            "status", sa.String(16), nullable=False, server_default="queued", comment="queued / running / done / failed"
        ),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0", comment="已尝试次数"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3", comment="最大尝试次数"),
        sa.Column("last_error", sa.String(500), nullable=False, server_default="", comment="最近一次失败原因"),
        sa.Column("result", sa.Text(), nullable=True, comment="执行结果（JSON 文本）"),
        sa.Column("requested_by", sa.String(64), nullable=False, server_default="", comment="发起人账号"),
        sa.Column("finished_at", sa.DateTime(), nullable=True, comment="结束时间"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )

    for table, cols in _INDEXES.items():
        for col in cols:
            op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade() -> None:
    for table, cols in reversed(list(_INDEXES.items())):
        for col in reversed(cols):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    # 除 prj_shipment.project_id 外无外键，顺序不受约束；按建表逆序删
    op.drop_table("intg_job")
    op.drop_table("intg_link")
    op.drop_table("prj_shipment")
    op.drop_table("ehs_destroy_record")
    op.drop_table("ehs_energy_record")
    op.drop_table("ehs_waste_record")
    op.drop_table("ehs_chemical")
    op.drop_table("ehs_oven_record")
    op.drop_table("ehs_env_record")
