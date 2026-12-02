"""往来单位供应分类支持多值

Revision ID: nj2b3c4d5e6
Revises: ni2b3c4d5e6
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "nj2b3c4d5e6"
down_revision = "ni2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "crm_customer",
        "supply_category",
        existing_type=sa.String(32),
        type_=sa.String(255),
        existing_nullable=False,
        existing_server_default="",
        comment="字典 supply_category 多值，逗号分隔（供应商）",
    )


def downgrade() -> None:
    op.execute("UPDATE crm_customer SET supply_category = SUBSTRING_INDEX(supply_category, ',', 1)")
    op.alter_column(
        "crm_customer",
        "supply_category",
        existing_type=sa.String(255),
        type_=sa.String(32),
        existing_nullable=False,
        existing_server_default="",
        comment="字典 supply_category（供应商）",
    )
