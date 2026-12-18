"""客户税号旧证开关（0.59.7，线上反馈 FB202612170001 §四.4）。

`crm_customer` 新增 `tax_legacy`（是否旧证税号）：
税号此前无格式校验（实测存在「2314324」这类脏数据）。现在默认要求 18 位统一
社会信用代码；历史遗留的旧证（15 位工商号/组织机构代码等）无法套格式——页面提供
「旧证」开关，勾选 = 跳过格式校验直接放行（留给人工审核），并给适当提示。

**不回填**：存量行 tax_legacy 默认 0（按新口径）；管理员核对存量脏数据后逐个勾旧证。

Revision ID: c12b3c4d5e6
Revises: b12b3c4d5e6
Create Date: 2026-12-18
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c12b3c4d5e6"
down_revision = "b12b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "crm_customer",
        sa.Column(
            "tax_legacy",
            sa.Boolean(),
            server_default=sa.text("0"),
            nullable=False,
            comment="旧证税号：勾选后跳过 18 位统一社会信用代码格式校验（人工审核口径）",
        ),
    )


def downgrade() -> None:
    op.drop_column("crm_customer", "tax_legacy")
