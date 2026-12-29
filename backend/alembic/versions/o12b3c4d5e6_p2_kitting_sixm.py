"""P2：齐套自动核算明细行与主表扩展、任务分配法环测引用列。

Revision ID: o12b3c4d5e6
Revises: n12b3c4d5e6
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "o12b3c4d5e6"
down_revision: str | None = "n12b3c4d5e6"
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
    op.add_column("mes_kitting", sa.Column("task_id", sa.BigInteger(), nullable=True))
    op.add_column("mes_kitting", sa.Column("manual_note", sa.String(500), nullable=False, server_default=""))
    op.add_column("mes_kitting", sa.Column("last_recalc_at", sa.DateTime(), nullable=True))
    op.add_column("mes_kitting", sa.Column("confirm_note", sa.String(500), nullable=False, server_default=""))
    op.create_index("ix_mes_kitting_task_id", "mes_kitting", ["task_id"])

    op.create_table(
        "mes_kitting_line",
        sa.Column("kitting_id", sa.BigInteger(), nullable=False),
        sa.Column("check_dim", sa.String(20), nullable=False, server_default="material"),
        sa.Column("ref_id", sa.BigInteger(), nullable=True),
        sa.Column("ref_code", sa.String(64), nullable=False, server_default=""),
        sa.Column("ref_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("required_qty", sa.Numeric(18, 4), nullable=True),
        sa.Column("available_qty", sa.Numeric(18, 4), nullable=True),
        sa.Column("unit", sa.String(32), nullable=False, server_default=""),
        sa.Column("check_result", sa.String(16), nullable=False, server_default="pass"),
        sa.Column("source", sa.String(16), nullable=False, server_default="auto"),
        sa.Column("reason", sa.String(500), nullable=False, server_default=""),
        sa.Column("manual_note", sa.String(500), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mes_kitting_line_kitting_id", "mes_kitting_line", ["kitting_id"])
    op.create_index("ix_mes_kitting_line_check_dim", "mes_kitting_line", ["check_dim"])

    op.add_column("task_assignment", sa.Column("doc_id", sa.BigInteger(), nullable=True))
    op.add_column("task_assignment", sa.Column("instrument_id", sa.BigInteger(), nullable=True))
    op.add_column("task_assignment", sa.Column("env_zone", sa.String(64), nullable=False, server_default=""))


def downgrade() -> None:
    for col in ("env_zone", "instrument_id", "doc_id"):
        op.drop_column("task_assignment", col)
    op.drop_index("ix_mes_kitting_line_check_dim", table_name="mes_kitting_line")
    op.drop_index("ix_mes_kitting_line_kitting_id", table_name="mes_kitting_line")
    op.drop_table("mes_kitting_line")
    op.drop_index("ix_mes_kitting_task_id", table_name="mes_kitting")
    for col in ("confirm_note", "last_recalc_at", "manual_note", "task_id"):
        op.drop_column("mes_kitting", col)
