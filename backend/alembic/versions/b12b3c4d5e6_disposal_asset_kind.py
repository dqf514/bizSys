"""处置单资产源维度（0.59.1，线上反馈 FB202612160003 #21①）。

`ast_disposal` 新增 `asset_kind`（asset=固定资产 / equipment=设备台账）：
处置单此前只能处置固定资产（`asset_id` 硬指 `ast_asset.id`），设备报废走不了处置流程，
「资产处置」与「设备台账」两本账割裂。加维度列后 `asset_id` 按 kind 多态指向，
完成处置时设备回写 `ast_equipment.status='scrapped'`（调拨回 idle）。

**不回填**：存量行全是固定资产处置，`default='asset'` 即正确口径。

Revision ID: b12b3c4d5e6
Revises: a12b3c4d5e6
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "b12b3c4d5e6"
down_revision = "a12b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ast_disposal",
        sa.Column(
            "asset_kind",
            sa.String(16),
            server_default="asset",
            nullable=False,
            comment="处置对象源：asset=固定资产 ast_asset / equipment=设备台账 ast_equipment",
        ),
    )
    op.create_index("ix_ast_disposal_asset_kind", "ast_disposal", ["asset_kind"])


def downgrade() -> None:
    op.drop_index("ix_ast_disposal_asset_kind", table_name="ast_disposal")
    op.drop_column("ast_disposal", "asset_kind")
