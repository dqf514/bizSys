"""模型中心基础层（0.34.0）：项目报价 / 费率卡 / 工艺模板 + 15 处扩列

本迁移是模型中心（塑车云脑功能规格在 bizSys 内原生重建）的第一批落库动作：

1. **4 张新表**（项目域内）：`prj_quote`（项目报价，**独立于**销售域的 `sales_quotation`）、
   `prj_rate_card`（工时费率卡）、`prj_process_template` / `prj_process_template_item`（工艺模板与工序行）。
2. **15 处既有表扩列（65 列）**：把模型中心需要的「保密等级 / 项目类型 / WBS 语义 / 工种分行 /
   物料检验与冻结 / 刀具寿命 / 供应商准入 / 区域分级」等字段补到既有表上，**不新建第二份真相**。
3. **`hr_timesheet` 唯一键换列**：旧键 `uq_hr_timesheet_user_date_task`（用户+日期+任务）→
   新键 `uq_hr_timesheet_user_date_task_kind`（加 `kind` 工种/设备），同一天同一任务可以既报人工工时又报机时工时。

**手写而非 autogenerate**：`alembic check` 在 0.34.0 之前就已是红的（存量库与模型之间有
NOT NULL / 列注释 / 6 处外键 `ondelete` 的历史漂移），autogenerate 会把那些**不属于本次**的
diff 一起吐出来；本迁移只关闭本批次自己的 diff，存量漂移保持原样、不顺手改（改动面 = 风险面）。

**扩列口径**：NOT NULL 列一律带 `server_default`（存量行有值，且 raw SQL 插入不报 1364）；
MySQL 的 TEXT 列**不能带 DEFAULT**，JSON 文本列一律 `nullable=True`，由应用层兜底。

**不建外键的跨域引用**：`ast_bom.project_id` / `prd_plan.project_id` / `pur_request.supplier_id` /
`hr_timesheet.project_id` 等都是**跨域引用**，刻意不加 DB 外键 —— 外键会把回收站彻底删除与
「一键清空」的删除顺序绑死（`app/modules/maintenance/service.py::_PURGE_TABLES`）。存在性由写入时校验。

Revision ID: nu2b3c4d5e6
Revises: nt2b3c4d5e6
Create Date: 2026-12-13
"""

import sqlalchemy as sa

from alembic import op

revision = "nu2b3c4d5e6"
down_revision = "nt2b3c4d5e6"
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

#: 扩列清单：表名 → [(列名, 类型, server_default(None=可空), 注释)]
#: 顺序与模型声明一致；`server_default is None` 表示 nullable=True（不填默认值）。
_EXT_COLUMNS: dict[str, list[tuple[str, sa.types.TypeEngine, str | None, str]]] = {
    "ast_bom": [
        ("bom_type", sa.String(32), "", "字典 mc_bom_type"),
        ("project_id", sa.BigInteger(), None, "所属项目 prj_project.id"),
    ],
    "ast_bom_line": [
        ("material_grade", sa.String(64), "", "材料牌号"),
        ("heat_lot_no", sa.String(64), "", "炉批号"),
        ("source_type", sa.String(16), "", "字典 mc_source_type"),
        ("proc_route_no", sa.String(64), "", "工艺路线号"),
        ("sop_doc_id", sa.String(64), "", "作业指导书受控文件号"),
        ("is_temp", sa.Integer(), "0", "临时替代料 0/1"),
    ],
    "ast_equipment": [
        ("source", sa.String(16), "manual", "manual 手工 / sync 集成同步"),
    ],
    "ast_item": [
        ("inspect_status", sa.String(16), "none", "字典 mc_inspect_status（none/pending/inspecting/judged）"),
        ("frozen_flag", sa.Integer(), "0", "冻结 0/1（冻结物料不可出库）"),
    ],
    "ast_prototype_loan": [
        ("project_id", sa.BigInteger(), None, "所属项目 prj_project.id"),
        ("approver_name", sa.String(64), "", "审批人姓名"),
        ("return_check", sa.Text(), None, "归还检查结论"),
        ("overdue", sa.Integer(), "0", "逾期标记 0/1（每日扫描落库）"),
    ],
    "ast_purchase_order": [
        ("request_id", sa.BigInteger(), None, "来源采购申请 pur_request.id"),
        ("request_no", sa.String(32), "", "来源采购申请号冗余"),
        ("price_unit", sa.String(16), "", "字典 mc_price_source（单价来源：agreement/inquiry/single_source）"),
        ("actual_date", sa.Date(), None, "实际到货日期"),
    ],
    "ast_tool": [
        ("tool_type", sa.String(32), "", "字典 mc_tool_type（mill/drill/grind/other）"),
        ("diameter", sa.Numeric(10, 2), None, "直径 mm"),
        ("length", sa.Numeric(10, 2), None, "刃长/总长 mm"),
        ("coating", sa.String(64), "", "涂层"),
        ("vendor", sa.String(128), "", "供应商名称"),
        ("life_threshold", sa.Numeric(12, 2), "0", "寿命阈值（h）"),
        ("life_used", sa.Numeric(12, 2), "0", "已用寿命（h）"),
        ("bind_machine", sa.String(64), "", "绑定设备编号"),
        ("gauge_result", sa.String(64), "", "最近一次检定/校准结论"),
        ("replaced_by", sa.String(32), "", "被哪把刀替换（tool_no）"),
    ],
    "crm_customer": [
        ("secrecy_level", sa.String(16), "", "字典 mc_secrecy_level"),
        ("spec_note", sa.Text(), None, "保密/技术要求说明"),
        ("cooperation_status", sa.String(16), "", "字典 mc_cooperation_status"),
        ("admit_status", sa.String(16), "", "字典 mc_supplier_admit_status"),
        ("nda_valid_to", sa.Date(), None, "保密协议有效期至"),
    ],
    "hr_timesheet": [
        ("project_id", sa.BigInteger(), None, "所属项目 prj_project.id"),
        ("wbs_id", sa.BigInteger(), None, "所属 WBS 行 prj_project_task.id"),
        ("kind", sa.String(64), "", "工种/设备名称（来自费率卡目录 project/work_catalog.py，非枚举）"),
        ("category", sa.String(16), "person", "字典 mc_rate_category：person/equipment"),
    ],
    "prd_plan": [
        ("project_id", sa.BigInteger(), None, "所属项目 prj_project.id"),
        ("check_item", sa.Text(), None, "齐套/产能检查项 JSON 文本"),
        ("check_result", sa.String(16), "", "字典 mc_check_result（pass/fail/warn）"),
        ("check_detail", sa.Text(), None, "检查明细"),
    ],
    "prj_project": [
        ("secrecy_level", sa.String(16), "", "字典 mc_secrecy_level"),
        (
            "project_type",
            sa.String(32),
            "",
            "字典 mc_project_type（clay_full/showcar_mod/prototype_part）",
        ),
        ("budget_man_hour", sa.Numeric(12, 2), "0", "预算人工工时（人时）"),
        ("budget_cnc_hour", sa.Numeric(12, 2), "0", "预算 CNC 工时（机时）"),
        ("current_revision", sa.String(32), "R0", "当前数模/方案版本号"),
    ],
    "prj_project_task": [
        ("wbs_code", sa.String(32), "", "WBS 编码（如 0100）"),
        ("phase", sa.String(32), "", "字典 mc_phase（设计/加工/评审/发运）"),
        ("is_critical", sa.Integer(), "0", "关键路径 0/1"),
        ("gate", sa.Integer(), "0", "门禁节点 0/1（门禁行同时是里程碑）"),
        ("auto_docs", sa.String(255), "", "该行完工时自动生成的单据类型，逗号分隔（work_order/inspection/shipment）"),
        ("template_code", sa.String(32), "", "来源工艺模板 code（手工行为空）"),
        ("actual_date", sa.Date(), None, "实际完成日期"),
    ],
    "pur_request": [
        ("demand_source", sa.String(32), "", "字典 mc_demand_source"),
        ("material_category", sa.String(32), "", "字典 mc_material_category"),
        ("project_id", sa.BigInteger(), None, "所属项目 prj_project.id"),
        ("supplier_id", sa.BigInteger(), None, "拟定供应商 crm_customer.id"),
    ],
    "vis_access_log": [
        ("zone_level", sa.String(16), "", "当时区域分级快照"),
        ("escort_name", sa.String(64), "", "陪同人姓名"),
        ("device_surrender", sa.String(16), "", "字典 mc_device_deposited（yes/no）"),
    ],
    "vis_zone": [
        ("zone_level", sa.String(16), "", "字典 mc_zone_level"),
        ("access_method", sa.String(16), "", "字典 mc_access_method（card/face/fingerprint/dual）"),
        ("cam_retention_days", sa.Integer(), "0", "监控录像保留天数，0=不录像"),
        ("device_surrender", sa.String(16), "", "字典 mc_device_surrender（must_deposit/lens_cover/none）"),
    ],
}

#: 扩列后要建的索引（模型里带 `index=True` 的列；索引名与 SQLAlchemy 默认命名一致）
_EXT_INDEXES: list[tuple[str, str]] = [
    ("ast_bom", "project_id"),
    ("ast_prototype_loan", "project_id"),
    ("ast_purchase_order", "request_id"),
    ("hr_timesheet", "project_id"),
    ("hr_timesheet", "wbs_id"),
    ("prd_plan", "project_id"),
    ("prj_project", "project_type"),
    ("prj_project_task", "wbs_code"),
    ("pur_request", "project_id"),
    ("pur_request", "supplier_id"),
]


def upgrade() -> None:
    # --- 1) 工艺模板（主表 + 工序行） ---
    op.create_table(
        "prj_process_template",
        sa.Column("code", sa.String(32), nullable=False, comment="模板 code"),
        sa.Column("name", sa.String(64), nullable=False, server_default="", comment="模板名称"),
        sa.Column("project_type", sa.String(32), nullable=False, server_default="", comment="字典 mc_project_type"),
        sa.Column("item_count", sa.Integer(), nullable=False, server_default="0", comment="工序行数（冗余）"),
        sa.Column("fixed_days", sa.Integer(), nullable=False, server_default="0", comment="固定工期合计（天）"),
        # 模型上 `remark` 没有列注释 —— 迁移也不加，否则 `alembic check` 会多出一条注释 diff
        sa.Column("remark", sa.String(500), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="enabled", comment="enabled/disabled"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    # 模板 code 唯一：模型上是 `unique=True, index=True` → 落成**唯一索引**（不另建唯一约束）
    op.create_index("ix_prj_process_template_code", "prj_process_template", ["code"], unique=True)
    op.create_index("ix_prj_process_template_status", "prj_process_template", ["status"])

    op.create_table(
        "prj_process_template_item",
        sa.Column("template_id", sa.BigInteger(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False, server_default="1", comment="序号"),
        sa.Column("code", sa.String(32), nullable=False, server_default="", comment="WBS 编码（如 0100）"),
        sa.Column("name", sa.String(128), nullable=False, server_default="", comment="工序名称"),
        sa.Column("days", sa.Integer(), nullable=False, server_default="0", comment="固定工期（天，0=按权重分摊）"),
        sa.Column("weight", sa.Numeric(8, 2), nullable=False, server_default="1", comment="分摊权重"),
        sa.Column("depends_on", sa.String(255), nullable=False, server_default="", comment="前置 WBS 编码，逗号分隔"),
        sa.Column("is_critical", sa.Integer(), nullable=False, server_default="0", comment="关键路径 0/1"),
        sa.Column("gate", sa.Integer(), nullable=False, server_default="0", comment="门禁 0/1"),
        sa.Column("phase", sa.String(32), nullable=False, server_default="", comment="字典 mc_phase"),
        sa.Column("auto_docs", sa.String(255), nullable=False, server_default="", comment="自动单据类型，逗号分隔"),
        # MySQL 不允许 TEXT 列带 DEFAULT → 可空，工序目录 JSON 由应用层写入
        sa.Column("work_catalog", sa.Text(), nullable=True, comment="工种/设备清单 JSON 文本"),
        *_BASE_COLS,
        sa.ForeignKeyConstraint(["template_id"], ["prj_process_template.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_prj_process_template_item_template_id", "prj_process_template_item", ["template_id"])

    # --- 2) 工时费率卡 ---
    op.create_table(
        "prj_rate_card",
        sa.Column("category", sa.String(16), nullable=False, server_default="", comment="person/equipment"),
        sa.Column("name", sa.String(100), nullable=False, server_default="", comment="工种 / 设备名称"),
        sa.Column("hour_rate", sa.Numeric(12, 2), nullable=False, server_default="0", comment="小时费率（元/h）"),
        sa.Column("note", sa.String(200), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        # `deleted` 入唯一键：软删时 `deleted` 写自身 id（recycle.DELETED_AS_ID_TABLES），同名可重建
        sa.UniqueConstraint("category", "name", "deleted", name="uq_prj_rate_card_category_name"),
    )
    op.create_index("ix_prj_rate_card_category", "prj_rate_card", ["category"])
    op.create_index("ix_prj_rate_card_name", "prj_rate_card", ["name"])

    # --- 3) 项目报价（独立于 sales_quotation） ---
    op.create_table(
        "prj_quote",
        sa.Column("project_id", sa.BigInteger(), nullable=False, comment="所属项目"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="项目编号冗余"),
        sa.Column("project_name", sa.String(255), nullable=False, server_default="", comment="项目名称冗余"),
        sa.Column("version_no", sa.String(32), nullable=False, server_default="", comment="报价版本号（如 V1）"),
        sa.Column("labor_hours", sa.Numeric(12, 2), nullable=False, server_default="0", comment="手工工时（人时）"),
        sa.Column("cnc_hours", sa.Numeric(12, 2), nullable=False, server_default="0", comment="CNC 工时（机时）"),
        sa.Column(
            "fixture_hours", sa.Numeric(12, 2), nullable=False, server_default="0", comment="改制工位工时（人时）"
        ),
        sa.Column("part_hours", sa.Numeric(12, 2), nullable=False, server_default="0", comment="样件工序工时（人时）"),
        sa.Column("rate_labor", sa.Numeric(12, 2), nullable=False, server_default="0", comment="人时费率（元/时）"),
        sa.Column("rate_cnc", sa.Numeric(12, 2), nullable=False, server_default="0", comment="机时费率（元/时）"),
        sa.Column("material_cost", sa.Numeric(14, 2), nullable=False, server_default="0", comment="材料费"),
        sa.Column("outsourced_cost", sa.Numeric(14, 2), nullable=False, server_default="0", comment="外协费"),
        sa.Column("other_cost", sa.Numeric(14, 2), nullable=False, server_default="0", comment="其他费用"),
        sa.Column(
            "total_amount", sa.Numeric(14, 2), nullable=False, server_default="0", comment="合计（服务端算，不信前端）"
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft", comment="见 QUOTE_FLOW"),
        sa.Column("note", sa.Text(), nullable=True, comment="备注"),
        sa.Column("create_by_name", sa.String(64), nullable=False, server_default="", comment="编制人姓名冗余"),
        sa.Column("approved_by", sa.BigInteger(), nullable=True, comment="审批人 sys_user.id"),
        sa.Column("approved_by_name", sa.String(64), nullable=False, server_default="", comment="审批人姓名冗余"),
        sa.Column("approved_at", sa.DateTime(), nullable=True, comment="审批时间"),
        sa.Column(
            "reject_reason", sa.String(500), nullable=False, server_default="", comment="驳回意见（reject 边必填）"
        ),
        sa.Column(
            "flow_instance_id",
            sa.BigInteger(),
            nullable=True,
            comment="审批实例 approval_instance.id（0.35.0 接入审批引擎）",
        ),
        *_BASE_COLS,
        sa.ForeignKeyConstraint(["project_id"], ["prj_project.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in ("project_id", "version_no", "status", "approved_by", "flow_instance_id"):
        op.create_index(f"ix_prj_quote_{col}", "prj_quote", [col])

    # --- 4) 15 处既有表扩列 ---
    for table, cols in _EXT_COLUMNS.items():
        for name, col_type, default, comment in cols:
            op.add_column(
                table,
                sa.Column(
                    name,
                    col_type,
                    nullable=default is None,
                    server_default=default,
                    comment=comment,
                ),
            )
    for table, col in _EXT_INDEXES:
        op.create_index(f"ix_{table}_{col}", table, [col])

    # --- 5) hr_timesheet 唯一键换列（加 kind：同一天同一任务可分报人工工时与机时工时） ---
    # 旧键在库里是唯一索引（h1a2b3c4d5e6 用 UniqueConstraint 建的，MySQL 落成 UNIQUE KEY），
    # 走 drop_constraint(type_="unique") —— MySQL 方言会编译成 `ALTER TABLE … DROP INDEX …`，
    # 同时让 scripts/check_migration_drift.py 的静态重放把旧唯一约束真正移除。
    op.drop_constraint("uq_hr_timesheet_user_date_task", "hr_timesheet", type_="unique")
    op.create_unique_constraint(
        "uq_hr_timesheet_user_date_task_kind",
        "hr_timesheet",
        ["user_id", "work_date", "task_id", "kind", "deleted"],
    )


def downgrade() -> None:
    # 唯一键换回旧口径
    op.drop_constraint("uq_hr_timesheet_user_date_task_kind", "hr_timesheet", type_="unique")
    op.create_unique_constraint(
        "uq_hr_timesheet_user_date_task", "hr_timesheet", ["user_id", "work_date", "task_id", "deleted"]
    )

    # 扩列索引先删，再删列
    for table, col in reversed(_EXT_INDEXES):
        op.drop_index(f"ix_{table}_{col}", table_name=table)
    for table, cols in _EXT_COLUMNS.items():
        for name, _col_type, _default, _comment in reversed(cols):
            op.drop_column(table, name)

    # 新表（子表在前）
    for col in ("project_id", "version_no", "status", "approved_by", "flow_instance_id"):
        op.drop_index(f"ix_prj_quote_{col}", table_name="prj_quote")
    op.drop_table("prj_quote")
    op.drop_index("ix_prj_rate_card_name", table_name="prj_rate_card")
    op.drop_index("ix_prj_rate_card_category", table_name="prj_rate_card")
    op.drop_table("prj_rate_card")
    op.drop_index("ix_prj_process_template_item_template_id", table_name="prj_process_template_item")
    op.drop_table("prj_process_template_item")
    op.drop_index("ix_prj_process_template_status", table_name="prj_process_template")
    op.drop_index("ix_prj_process_template_code", table_name="prj_process_template")
    op.drop_table("prj_process_template")
