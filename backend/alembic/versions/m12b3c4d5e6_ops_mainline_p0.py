"""运营主线 P0：统一事项中心、合同交付物、合同业务分类列与任务来源/模板归属扩列。

Revision ID: m12b3c4d5e6
Revises: l12b3c4d5e6
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "m12b3c4d5e6"
down_revision: str | None = "l12b3c4d5e6"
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
    # 1. 统一运营事项表
    op.create_table(
        "ops_action_item",
        sa.Column("item_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("item_type", sa.String(32), nullable=False),
        sa.Column("biz_type", sa.String(32), nullable=False, server_default=""),
        sa.Column("biz_id", sa.BigInteger(), nullable=True),
        sa.Column("biz_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("dedupe_key", sa.String(128), nullable=False, server_default=""),
        sa.Column("active_key", sa.String(180), nullable=True),
        sa.Column("title", sa.String(255), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("priority", sa.String(16), nullable=False, server_default="normal"),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("assignee_id", sa.BigInteger(), nullable=True),
        sa.Column("assignee_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("dept_id", sa.BigInteger(), nullable=True),
        sa.Column("center", sa.String(32), nullable=False, server_default=""),
        sa.Column("due_at", sa.DateTime(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("resolution", sa.String(1000), nullable=False, server_default=""),
        sa.Column("link", sa.String(255), nullable=False, server_default=""),
        sa.Column("deleted", sa.Integer(), nullable=True),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
        sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建人"),
        sa.Column("update_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
        sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新人"),
        sa.Column("version", sa.Integer(), nullable=True, comment="乐观锁版本"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_ops_action_item_active", "ops_action_item", ["active_key"], unique=True)
    op.create_index("ix_ops_item_type_status", "ops_action_item", ["item_type", "status"])
    op.create_index("ix_ops_item_assignee_status", "ops_action_item", ["assignee_id", "status"])
    for col in ("item_no", "status"):
        op.create_index(f"ix_ops_action_item_{col}", "ops_action_item", [col])

    # 2. 合同交付物表
    op.create_table(
        "ctr_deliverable",
        sa.Column("contract_id", sa.BigInteger(), nullable=False),
        sa.Column("deliverable_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("final_task_type", sa.String(32), nullable=False, server_default=""),
        sa.Column("center", sa.String(32), nullable=False, server_default=""),
        sa.Column("name", sa.String(200), nullable=False, server_default=""),
        sa.Column("category", sa.String(32), nullable=False, server_default=""),
        sa.Column("qty", sa.Numeric(18, 4), nullable=True),
        sa.Column("unit", sa.String(32), nullable=False, server_default=""),
        sa.Column("milestone_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("due_offset_days", sa.Integer(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("acceptance_std", sa.String(2000), nullable=False, server_default=""),
        sa.Column("remark", sa.String(1000), nullable=False, server_default=""),
        sa.Column("sort_no", sa.Integer(), nullable=False, server_default="0"),
        *_BASE_COLS,
        sa.UniqueConstraint("contract_id", "deliverable_no", "deleted", name="uq_ctr_deliverable_no"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ctr_deliverable_contract", "ctr_deliverable", ["contract_id"])

    # 3. 既有表加列（合同）
    for col, ddl in (
        ("final_task_type", sa.Column("final_task_type", sa.String(32), nullable=False, server_default="")),
        ("biz_block", sa.Column("biz_block", sa.String(32), nullable=False, server_default="")),
        ("lead_center", sa.Column("lead_center", sa.String(32), nullable=False, server_default="")),
        ("is_subcontract", sa.Column("is_subcontract", sa.Integer(), nullable=False, server_default="0")),
        ("subcontract_scope", sa.Column("subcontract_scope", sa.String(500), nullable=False, server_default="")),
    ):
        op.add_column("ctr_contract", ddl)
    op.create_index("ix_ctr_contract_final_task_type", "ctr_contract", ["final_task_type"])

    # 4. 既有表加列（任务与条目）
    for ddl in (
        sa.Column("entrust_id", sa.BigInteger(), nullable=True),
        sa.Column("parent_task_id", sa.BigInteger(), nullable=True),
        sa.Column("project_id", sa.BigInteger(), nullable=True),
        sa.Column("deliverable_id", sa.BigInteger(), nullable=True),
        sa.Column("executor_id", sa.BigInteger(), nullable=True),
        sa.Column("executor_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("route_source", sa.String(16), nullable=False, server_default=""),
        sa.Column("route_request_id", sa.String(64), nullable=False, server_default=""),
    ):
        op.add_column("task_task", ddl)
    for col in ("entrust_id", "parent_task_id", "project_id", "route_request_id"):
        op.create_index(f"ix_task_task_{col}", "task_task", [col])
    op.add_column("task_item", sa.Column("entrust_item_id", sa.BigInteger(), nullable=True))

    # 5. 工艺模板工序行归属扩列 + 存量模型类模板回填
    for ddl in (
        sa.Column("task_type", sa.String(32), nullable=False, server_default=""),
        sa.Column("biz_block", sa.String(32), nullable=False, server_default=""),
        sa.Column("center", sa.String(32), nullable=False, server_default=""),
    ):
        op.add_column("prj_process_template_item", ddl)
    op.execute(
        sa.text(
            "UPDATE prj_process_template_item SET task_type='model', biz_block='model_center', center='mc' "
            "WHERE task_type='' AND biz_block=''"
        )
    )


def downgrade() -> None:
    for col in ("center", "biz_block", "task_type"):
        op.drop_column("prj_process_template_item", col)
    op.drop_column("task_item", "entrust_item_id")
    for col in ("route_request_id", "project_id", "parent_task_id", "entrust_id"):
        op.drop_index(f"ix_task_task_{col}", table_name="task_task")
    for col in (
        "route_request_id", "route_source", "executor_name", "executor_id",
        "deliverable_id", "project_id", "parent_task_id", "entrust_id",
    ):
        op.drop_column("task_task", col)
    op.drop_index("ix_ctr_contract_final_task_type", table_name="ctr_contract")
    for col in ("subcontract_scope", "is_subcontract", "lead_center", "biz_block", "final_task_type"):
        op.drop_column("ctr_contract", col)
    op.drop_index("ix_ctr_deliverable_contract", table_name="ctr_deliverable")
    op.drop_table("ctr_deliverable")
    for name in ("item_no", "status"):
        op.drop_index(f"ix_ops_action_item_{name}", table_name="ops_action_item")
    op.drop_index("ix_ops_item_assignee_status", table_name="ops_action_item")
    op.drop_index("ix_ops_item_type_status", table_name="ops_action_item")
    op.drop_index("uq_ops_action_item_active", table_name="ops_action_item")
    op.drop_table("ops_action_item")
