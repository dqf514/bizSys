"""P4-A：外协 11 节点子表、三方交接单与外协主表稳定关联扩展。

Revision ID: q12b3c4d5e6
Revises: p12b3c4d5e6
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "q12b3c4d5e6"
down_revision: str | None = "p12b3c4d5e6"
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
    cols = [
        sa.Column("project_id", sa.BigInteger(), nullable=True),
        sa.Column("supplier_id", sa.BigInteger(), nullable=True),
        sa.Column("item_id", sa.BigInteger(), nullable=True),
        sa.Column("asset_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("change_request_id", sa.BigInteger(), nullable=True),
        sa.Column("request_id", sa.BigInteger(), nullable=True),
        sa.Column("request_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("contract_id", sa.BigInteger(), nullable=True),
        sa.Column("contract_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("iqc_inspection_id", sa.BigInteger(), nullable=True),
        sa.Column("review_passed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("archived_at", sa.DateTime(), nullable=True),
        sa.Column("biz_supplier_fields", sa.Text(), nullable=True),
    ]
    for col in cols:
        op.add_column("mes_outsourcing", col)
    for name, col_name in (
        ("ix_mes_outsourcing_project_id", "project_id"),
        ("ix_mes_outsourcing_supplier_id", "supplier_id"),
        ("ix_mes_outsourcing_item_id", "item_id"),
        ("ix_mes_outsourcing_request_id", "request_id"),
        ("ix_mes_outsourcing_iqc_inspection_id", "iqc_inspection_id"),
    ):
        op.create_index(name, "mes_outsourcing", [col_name])

    op.create_table(
        "mes_outsourcing_node",
        sa.Column("outsourcing_id", sa.BigInteger(), nullable=False),
        sa.Column("node_code", sa.String(32), nullable=False),
        sa.Column("node_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("is_standard", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("node_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("plan_date", sa.Date(), nullable=True),
        sa.Column("actual_date", sa.Date(), nullable=True),
        sa.Column("owner_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("external_report_note", sa.String(1000), nullable=False, server_default=""),
        sa.Column("external_progress_pct", sa.Integer(), nullable=True),
        sa.Column("confirmed_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("remark", sa.String(1000), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("outsourcing_id", "node_code", "deleted", name="uq_mes_os_node"),
    )
    op.create_index("ix_mes_outsourcing_node_outsourcing_id", "mes_outsourcing_node", ["outsourcing_id"])
    op.create_index("ix_mes_outsourcing_node_node_code", "mes_outsourcing_node", ["node_code"])
    op.create_index("ix_mes_outsourcing_node_status", "mes_outsourcing_node", ["status"])

    op.create_table(
        "mes_outsourcing_handover",
        sa.Column("handover_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("outsourcing_id", sa.BigInteger(), nullable=False),
        sa.Column("stock_order_id", sa.BigInteger(), nullable=True),
        sa.Column("stock_order_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("project_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("project_at", sa.DateTime(), nullable=True),
        sa.Column("warehouse_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("warehouse_at", sa.DateTime(), nullable=True),
        sa.Column("supplier_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("supplier_at", sa.DateTime(), nullable=True),
        sa.Column("remark", sa.String(500), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("handover_no", "deleted", name="uq_mes_os_handover_no"),
    )
    op.create_index("ix_mes_outsourcing_handover_handover_no", "mes_outsourcing_handover", ["handover_no"])
    op.create_index("ix_mes_outsourcing_handover_outsourcing_id", "mes_outsourcing_handover", ["outsourcing_id"])
    op.create_index("ix_mes_outsourcing_handover_status", "mes_outsourcing_handover", ["status"])


def downgrade() -> None:
    for name in (
        "ix_mes_outsourcing_handover_status",
        "ix_mes_outsourcing_handover_outsourcing_id",
        "ix_mes_outsourcing_handover_handover_no",
    ):
        op.drop_index(name, table_name="mes_outsourcing_handover")
    op.drop_table("mes_outsourcing_handover")
    for name in (
        "ix_mes_outsourcing_node_status",
        "ix_mes_outsourcing_node_node_code",
        "ix_mes_outsourcing_node_outsourcing_id",
    ):
        op.drop_index(name, table_name="mes_outsourcing_node")
    op.drop_table("mes_outsourcing_node")

    for name in (
        "ix_mes_outsourcing_iqc_inspection_id",
        "ix_mes_outsourcing_request_id",
        "ix_mes_outsourcing_item_id",
        "ix_mes_outsourcing_supplier_id",
        "ix_mes_outsourcing_project_id",
    ):
        op.drop_index(name, table_name="mes_outsourcing")
    for col in (
        "biz_supplier_fields",
        "archived_at",
        "review_passed",
        "iqc_inspection_id",
        "contract_no",
        "contract_id",
        "request_no",
        "request_id",
        "change_request_id",
        "asset_id",
        "item_id",
        "supplier_id",
        "project_id",
    ):
        op.drop_column("mes_outsourcing", col)
