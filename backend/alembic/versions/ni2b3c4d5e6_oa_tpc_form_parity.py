"""TPCworkflow OA 表单/流程能力对齐

Revision ID: ni2b3c4d5e6
Revises: nh2b3c4d5e6
Create Date: 2026-12-01
"""

import sqlalchemy as sa

from alembic import op

revision = "ni2b3c4d5e6"
down_revision = "nh2b3c4d5e6"
branch_labels = None
depends_on = None

BASE_COLS = [
    sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
    sa.Column("create_by", sa.BigInteger(), nullable=True),
    sa.Column("update_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
    sa.Column("update_by", sa.BigInteger(), nullable=True),
    sa.Column("version", sa.Integer(), nullable=True),
    sa.Column("deleted", sa.Integer(), nullable=True),
]


def upgrade() -> None:
    op.create_table(
        "oa_attachment",
        sa.Column("storage_name", sa.String(64), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False, server_default="application/octet-stream"),
        sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("uploader_id", sa.BigInteger(), nullable=False),
        sa.Column("instance_id", sa.BigInteger(), nullable=True),
        *BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("storage_name", name="uq_oa_attachment_storage_name"),
    )
    op.create_index("ix_oa_attachment_uploader_id", "oa_attachment", ["uploader_id"])
    op.create_index("ix_oa_attachment_instance_id", "oa_attachment", ["instance_id"])

    op.create_table(
        "oa_record_set",
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("columns_json", sa.Text(), nullable=False),
        sa.Column("data_scope", sa.String(16), nullable=False, server_default="mixed"),
        sa.Column("status", sa.String(16), nullable=False, server_default="enabled"),
        *BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key", "deleted", name="uq_oa_record_set_key_deleted"),
    )
    op.create_index("ix_oa_record_set_key", "oa_record_set", ["key"])

    op.create_table(
        "oa_record",
        sa.Column("set_id", sa.BigInteger(), nullable=False),
        sa.Column("owner_user_id", sa.BigInteger(), nullable=True),
        sa.Column("row_code", sa.String(64), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Integer(), nullable=False, server_default="1"),
        *BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["set_id"], ["oa_record_set.id"]),
        sa.UniqueConstraint("set_id", "owner_user_id", "row_code", name="uq_oa_record_owner_code"),
    )
    op.create_index("ix_oa_record_set_id", "oa_record", ["set_id"])
    op.create_index("ix_oa_record_owner_user_id", "oa_record", ["owner_user_id"])

    op.create_table(
        "oa_serial_counter",
        sa.Column("counter_key", sa.String(255), nullable=False),
        sa.Column("last_value", sa.BigInteger(), nullable=False, server_default="0"),
        *BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("counter_key", name="uq_oa_serial_counter_key"),
    )

    op.add_column("approval_node", sa.Column("field_node_required", sa.Text(), nullable=True))
    op.add_column("approval_node", sa.Column("field_must_modify", sa.Text(), nullable=True))
    op.add_column("approval_node", sa.Column("notification_config", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("approval_node", "notification_config")
    op.drop_column("approval_node", "field_must_modify")
    op.drop_column("approval_node", "field_node_required")
    op.drop_table("oa_serial_counter")
    op.drop_index("ix_oa_record_owner_user_id", table_name="oa_record")
    op.drop_index("ix_oa_record_set_id", table_name="oa_record")
    op.drop_table("oa_record")
    op.drop_index("ix_oa_record_set_key", table_name="oa_record_set")
    op.drop_table("oa_record_set")
    op.drop_index("ix_oa_attachment_instance_id", table_name="oa_attachment")
    op.drop_index("ix_oa_attachment_uploader_id", table_name="oa_attachment")
    op.drop_table("oa_attachment")
