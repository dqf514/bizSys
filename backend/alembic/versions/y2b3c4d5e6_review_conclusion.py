"""评审结论：关闭时必填（0.53.0，线上全流程测试 P1-8）。

现象：评审关闭后 `conclusion` 仍是 `pending` —— 关闭评审不落结论，列表上看不出这轮评审
是「通过 / 有条件通过 / 不通过」。

改法：
- `prj_review.conclusion` 默认值从 `pending` 改为空串（空 = 未关闭）；
- 存量 `pending` 一律清空（语义等价：没关闭就没有结论）；
- 关闭边（`project/flows.py::REVIEW_FLOW`）加 `need=("conclusion",)` + 结论枚举守卫。

Revision ID: y2b3c4d5e6
Revises: x2b3c4d5e6
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "y2b3c4d5e6"
down_revision = "x2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("UPDATE prj_review SET conclusion = '' WHERE conclusion = 'pending'"))
    op.execute(
        sa.text(
            "ALTER TABLE prj_review MODIFY conclusion VARCHAR(16) NOT NULL DEFAULT '' "
            "COMMENT '评审结论：空 = 未关闭；关闭时必填 pass/conditional/fail'"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("UPDATE prj_review SET conclusion = 'pending' WHERE conclusion = ''"))
    op.execute(
        sa.text(
            "ALTER TABLE prj_review MODIFY conclusion VARCHAR(16) NOT NULL DEFAULT 'pending' "
            "COMMENT 'pending/pass/conditional/fail'"
        )
    )
