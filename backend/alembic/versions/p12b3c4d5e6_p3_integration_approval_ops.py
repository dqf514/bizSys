"""P3：集成 Outbox 幂等/重试/测试列、审批实例中心维度列、角色中心可见范围列。

Revision ID: p12b3c4d5e6
Revises: o12b3c4d5e6
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "p12b3c4d5e6"
down_revision: str | None = "o12b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("intg_link", sa.Column("last_test_at", sa.DateTime(), nullable=True))
    op.add_column("intg_link", sa.Column("last_test_result", sa.String(500), nullable=False, server_default=""))

    op.add_column("intg_job", sa.Column("idempotency_key", sa.String(128), nullable=True))
    op.add_column("intg_job", sa.Column("next_retry_at", sa.DateTime(), nullable=True))
    op.add_column("intg_job", sa.Column("error_kind", sa.String(24), nullable=False, server_default=""))
    op.add_column("intg_job", sa.Column("is_stub", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("uq_intg_job_idem", "intg_job", ["link_key", "idempotency_key"], unique=True)
    op.create_index("ix_intg_job_next_retry_at", "intg_job", ["next_retry_at"])

    op.add_column("approval_instance", sa.Column("biz_block", sa.String(32), nullable=True))
    op.create_index("ix_approval_instance_biz_block", "approval_instance", ["biz_block"])

    op.add_column("sys_role", sa.Column("center_scope", sa.String(128), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("sys_role", "center_scope")
    op.drop_index("ix_approval_instance_biz_block", table_name="approval_instance")
    op.drop_column("approval_instance", "biz_block")
    op.drop_index("ix_intg_job_next_retry_at", table_name="intg_job")
    op.drop_index("uq_intg_job_idem", table_name="intg_job")
    for col in ("is_stub", "error_kind", "next_retry_at", "idempotency_key"):
        op.drop_column("intg_job", col)
    for col in ("last_test_result", "last_test_at"):
        op.drop_column("intg_link", col)
