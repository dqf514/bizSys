"""P1：排程日历版本与快照、物料预留、物料申领单、工具/仪器借用关联与维保设备 ID 扩列。

Revision ID: n12b3c4d5e6
Revises: m12b3c4d5e6
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "n12b3c4d5e6"
down_revision: str | None = "m12b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BASE_COLS = [
    sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
    sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
    sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建人"),
    sa.Column("update_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
    sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新人"),
    sa.Column("version", sa.Integer(), nullable=True, comment="乐观锁版本"),
    sa.Column("deleted", sa.Integer(), nullable=True, comment="逻辑删除 0/1"),
]


def upgrade() -> None:
    # 1. prd_plan / prd_schedule 扩列
    for ddl in (
        sa.Column("base_plan_id", sa.BigInteger(), nullable=True),
        sa.Column("revision_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("change_reason", sa.String(500), nullable=False, server_default=""),
        sa.Column("dirty_flag", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("calendar_snapshot", sa.Text(), nullable=True),
    ):
        op.add_column("prd_plan", ddl)
    op.create_index("ix_prd_plan_base_plan_id", "prd_plan", ["base_plan_id"])
    op.add_column("prd_schedule", sa.Column("wbs_id", sa.BigInteger(), nullable=True))
    op.add_column("prd_schedule", sa.Column("process_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_prd_schedule_wbs_id", "prd_schedule", ["wbs_id"])

    # 2. 修订快照表
    op.create_table(
        "prd_plan_revision",
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("change_reason", sa.String(500), nullable=False, server_default=""),
        sa.Column("snapshot_json", sa.Text(), nullable=True),
        sa.Column("operator_id", sa.BigInteger(), nullable=True),
        sa.Column("operator_name", sa.String(64), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_prd_plan_revision_plan_id", "prd_plan_revision", ["plan_id"])

    # 3. 物料预留账（唯一键不含 deleted，行内状态流转不软删）
    op.create_table(
        "ast_stock_reservation",
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("item_code", sa.String(32), nullable=False, server_default=""),
        sa.Column("item_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("warehouse_id", sa.BigInteger(), nullable=True),
        sa.Column("task_id", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("plan_id", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("qty", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="reserved"),
        *_BASE_COLS,
        sa.UniqueConstraint("plan_id", "item_id", "task_id", name="uq_stock_res_plan_item_task"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ast_stock_reservation_item_id", "ast_stock_reservation", ["item_id"])
    op.create_index("ix_ast_stock_reservation_status", "ast_stock_reservation", ["status"])

    # 4. 物料申领单与明细
    op.create_table(
        "ast_material_req",
        sa.Column("req_no", sa.String(32), nullable=False),
        sa.Column("task_id", sa.BigInteger(), nullable=True),
        sa.Column("task_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("project_id", sa.BigInteger(), nullable=True),
        sa.Column("project_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("plan_id", sa.BigInteger(), nullable=True),
        sa.Column("center", sa.String(32), nullable=False, server_default=""),
        sa.Column("applicant_id", sa.BigInteger(), nullable=True),
        sa.Column("applicant_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("dept_id", sa.BigInteger(), nullable=True),
        sa.Column("dept_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("warehouse_id", sa.BigInteger(), nullable=True),
        sa.Column("warehouse_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("warehouse", sa.String(32), nullable=False, server_default=""),
        sa.Column("source_type", sa.String(32), nullable=False, server_default="manual"),
        sa.Column("source_id", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("flow_instance_id", sa.BigInteger(), nullable=True),
        sa.Column("remark", sa.Text(), nullable=True),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ast_material_req_req_no", "ast_material_req", ["req_no"], unique=True)
    op.create_index("ix_ast_material_req_task_id", "ast_material_req", ["task_id"])
    op.create_index("ix_ast_material_req_status", "ast_material_req", ["status"])
    op.create_index("ix_ast_material_req_flow_instance_id", "ast_material_req", ["flow_instance_id"])

    op.create_table(
        "ast_material_req_item",
        sa.Column("req_id", sa.BigInteger(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("item_code", sa.String(32), nullable=False, server_default=""),
        sa.Column("item_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("spec", sa.String(255), nullable=False, server_default=""),
        sa.Column("unit", sa.String(16), nullable=False, server_default=""),
        sa.Column("req_qty", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("issued_qty", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("purpose", sa.String(255), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ast_material_req_item_req", "ast_material_req_item", ["req_id"])
    op.create_index("ix_ast_material_req_item_item_id", "ast_material_req_item", ["item_id"])

    # 5. 工具/仪器借用扩列（tool_id 放开可空以支持仪器借用）
    op.alter_column("ast_tool_loan", "tool_id", existing_type=sa.BigInteger(), nullable=True)
    for ddl in (
        sa.Column("target_type", sa.String(16), nullable=False, server_default="tool"),
        sa.Column("instrument_id", sa.BigInteger(), nullable=True),
        sa.Column("task_id", sa.BigInteger(), nullable=True),
        sa.Column("task_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("project_id", sa.BigInteger(), nullable=True),
        sa.Column("project_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("plan_id", sa.BigInteger(), nullable=True),
        sa.Column("return_condition", sa.String(16), nullable=False, server_default=""),
    ):
        op.add_column("ast_tool_loan", ddl)
    for col in ("target_type", "instrument_id", "task_id"):
        op.create_index(f"ix_ast_tool_loan_{col}", "ast_tool_loan", [col])

    # 6. 维保工单设备主键与事项数量列
    op.add_column("ast_maint_order", sa.Column("equipment_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_ast_maint_order_equipment_id", "ast_maint_order", ["equipment_id"])
    op.execute(sa.text("UPDATE ast_maint_order mo JOIN ast_equipment e ON e.equipment_no = mo.equipment_no AND e.deleted = 0 SET mo.equipment_id = e.id WHERE mo.equipment_id IS NULL"))
    op.add_column("ops_action_item", sa.Column("quantity", sa.Numeric(18, 4), nullable=True))


def downgrade() -> None:
    op.drop_column("ops_action_item", "quantity")
    op.drop_index("ix_ast_maint_order_equipment_id", table_name="ast_maint_order")
    op.drop_column("ast_maint_order", "equipment_id")
    for col in ("task_id", "instrument_id", "target_type"):
        op.drop_index(f"ix_ast_tool_loan_{col}", table_name="ast_tool_loan")
    for col in (
        "return_condition", "plan_id", "project_no", "project_id",
        "task_no", "task_id", "instrument_id", "target_type",
    ):
        op.drop_column("ast_tool_loan", col)
    op.alter_column("ast_tool_loan", "tool_id", existing_type=sa.BigInteger(), nullable=False)
    op.drop_index("ix_ast_material_req_item_item_id", table_name="ast_material_req_item")
    op.drop_index("ix_ast_material_req_item_req", table_name="ast_material_req_item")
    op.drop_table("ast_material_req_item")
    op.drop_index("ix_ast_material_req_flow_instance_id", table_name="ast_material_req")
    op.drop_index("ix_ast_material_req_status", table_name="ast_material_req")
    op.drop_index("ix_ast_material_req_task_id", table_name="ast_material_req")
    op.drop_index("ix_ast_material_req_req_no", table_name="ast_material_req")
    op.drop_table("ast_material_req")
    op.drop_index("ix_ast_stock_reservation_status", table_name="ast_stock_reservation")
    op.drop_index("ix_ast_stock_reservation_item_id", table_name="ast_stock_reservation")
    op.drop_table("ast_stock_reservation")
    op.drop_index("ix_prd_plan_revision_plan_id", table_name="prd_plan_revision")
    op.drop_table("prd_plan_revision")
    op.drop_index("ix_prd_schedule_wbs_id", table_name="prd_schedule")
    op.drop_column("prd_schedule", "process_id")
    op.drop_column("prd_schedule", "wbs_id")
    op.drop_index("ix_prd_plan_base_plan_id", table_name="prd_plan")
    for col in ("calendar_snapshot", "dirty_flag", "change_reason", "revision_no", "base_plan_id"):
        op.drop_column("prd_plan", col)
