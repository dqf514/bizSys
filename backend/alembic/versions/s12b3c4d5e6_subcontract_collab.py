"""P4-D：task_task 分包协同扩展列与 rpt_report 分包声明列。

Revision ID: s12b3c4d5e6
Revises: r12b3c4d5e6
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "s12b3c4d5e6"
down_revision: str | None = "r12b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for col in (
        sa.Column("subcontract_supplier_id", sa.BigInteger(), nullable=True),
        sa.Column("client_consent_status", sa.String(16), nullable=False, server_default=""),
        sa.Column("client_consent_at", sa.DateTime(), nullable=True),
        sa.Column("client_consent_by", sa.String(128), nullable=False, server_default=""),
        sa.Column("subcontract_agreement_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("subcontract_result_status", sa.String(16), nullable=False, server_default=""),
        sa.Column("subcontract_scope_confirmed", sa.Integer(), nullable=False, server_default="0"),
    ):
        op.add_column("task_task", col)
    op.create_index("ix_task_task_subcontract_supplier_id", "task_task", ["subcontract_supplier_id"])
    op.create_index("ix_task_task_client_consent_status", "task_task", ["client_consent_status"])

    op.add_column("rpt_report", sa.Column("has_subcontract", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("rpt_report", sa.Column("subcontract_note", sa.String(1000), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("rpt_report", "subcontract_note")
    op.drop_column("rpt_report", "has_subcontract")
    op.drop_index("ix_task_task_client_consent_status", table_name="task_task")
    op.drop_index("ix_task_task_subcontract_supplier_id", table_name="task_task")
    for col in (
        "subcontract_scope_confirmed",
        "subcontract_result_status",
        "subcontract_agreement_no",
        "client_consent_by",
        "client_consent_at",
        "client_consent_status",
        "subcontract_supplier_id",
    ):
        op.drop_column("task_task", col)
