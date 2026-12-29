"""P4-F 收尾：员工培训与学习记录三表、样品五属性列与 AI 知识库检索可见范围列。

Revision ID: u12b3c4d5e6
Revises: t12b3c4d5e6
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "u12b3c4d5e6"
down_revision: str | None = "t12b3c4d5e6"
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
    op.create_table(
        "hr_training_course",
        sa.Column("course_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("category", sa.String(32), nullable=False, server_default=""),
        sa.Column("std_codes", sa.String(500), nullable=False, server_default=""),
        sa.Column("device_id", sa.BigInteger(), nullable=True),
        sa.Column("auth_type", sa.String(20), nullable=False, server_default=""),
        sa.Column("hours", sa.Numeric(6, 1), nullable=True),
        sa.Column("valid_months", sa.Integer(), nullable=True),
        sa.Column("pass_score", sa.Numeric(5, 1), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="enabled"),
        sa.Column("remark", sa.String(500), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("course_no", "deleted", name="uq_hr_training_course_no"),
    )
    for name, col in (
        ("ix_hr_training_course_course_no", "course_no"),
        ("ix_hr_training_course_device_id", "device_id"),
        ("ix_hr_training_course_status", "status"),
    ):
        op.create_index(name, "hr_training_course", [col])

    op.create_table(
        "hr_training_record",
        sa.Column("record_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("course_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("user_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("dept_id", sa.BigInteger(), nullable=True),
        sa.Column("dept_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("train_date", sa.Date(), nullable=True),
        sa.Column("exam_score", sa.Numeric(5, 1), nullable=True),
        sa.Column("result", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("cert_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("expire_date", sa.Date(), nullable=True),
        sa.Column("auth_id", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("remark", sa.String(500), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("record_no", "deleted", name="uq_hr_training_record_no"),
    )
    for name, col in (
        ("ix_hr_training_record_record_no", "record_no"),
        ("ix_hr_training_record_course_id", "course_id"),
        ("ix_hr_training_record_user_id", "user_id"),
        ("ix_hr_training_record_result", "result"),
        ("ix_hr_training_record_expire_date", "expire_date"),
        ("ix_hr_training_record_status", "status"),
    ):
        op.create_index(name, "hr_training_record", [col])

    op.create_table(
        "hr_learning_record",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("user_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("resource_type", sa.String(16), nullable=False, server_default="kb_doc"),
        sa.Column("resource_id", sa.BigInteger(), nullable=False),
        sa.Column("resource_title", sa.String(255), nullable=False, server_default=""),
        sa.Column("learn_date", sa.Date(), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("progress_pct", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.String(500), nullable=False, server_default=""),
        sa.Column("confirmed_hours", sa.Numeric(5, 1), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("confirmed_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    for name, col in (
        ("ix_hr_learning_record_user_id", "user_id"),
        ("ix_hr_learning_record_resource_id", "resource_id"),
        ("ix_hr_learning_record_status", "status"),
    ):
        op.create_index(name, "hr_learning_record", [col])

    for col in (
        sa.Column("owner_type", sa.String(16), nullable=False, server_default="customer"),
        sa.Column("storage_condition", sa.String(255), nullable=False, server_default=""),
        sa.Column("retention_until", sa.Date(), nullable=True),
        sa.Column("destructive_allowed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("disposed_at", sa.DateTime(), nullable=True),
    ):
        op.add_column("task_sample", col)
    op.create_index("ix_task_sample_retention_until", "task_sample", ["retention_until"])

    op.add_column("ai_knowledge", sa.Column("visibility", sa.String(16), nullable=False, server_default="all"))
    op.add_column("ai_knowledge", sa.Column("visible_roles", sa.String(255), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("ai_knowledge", "visible_roles")
    op.drop_column("ai_knowledge", "visibility")
    op.drop_index("ix_task_sample_retention_until", table_name="task_sample")
    for col in ("disposed_at", "destructive_allowed", "retention_until", "storage_condition", "owner_type"):
        op.drop_column("task_sample", col)
    for name in ("ix_hr_learning_record_status", "ix_hr_learning_record_resource_id", "ix_hr_learning_record_user_id"):
        op.drop_index(name, table_name="hr_learning_record")
    op.drop_table("hr_learning_record")
    for name in (
        "ix_hr_training_record_status",
        "ix_hr_training_record_expire_date",
        "ix_hr_training_record_result",
        "ix_hr_training_record_user_id",
        "ix_hr_training_record_course_id",
        "ix_hr_training_record_record_no",
    ):
        op.drop_index(name, table_name="hr_training_record")
    op.drop_table("hr_training_record")
    for name in ("ix_hr_training_course_status", "ix_hr_training_course_device_id", "ix_hr_training_course_course_no"):
        op.drop_index(name, table_name="hr_training_course")
    op.drop_table("hr_training_course")
