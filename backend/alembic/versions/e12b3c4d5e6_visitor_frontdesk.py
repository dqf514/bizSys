"""访客门岗手续与预约人资格（0.85.0）。

公司访客管理逻辑落地（一期 · 门岗流程数字化）：

1. `vis_visit` 扩 7 列 —— 门岗现场动作的「当前状态」：
   身份证留存 / 手机保密套寄存（各带时间）/ 访客卡卡号 + 发放时间 + 回收时间。
   事件留痕走 `vis_access_log`（deposit / card_issue / card_return，只追加）。

2. `sys_role` 扩 1 列 `visit_book_scope`（all / no_vehicle / none）——
   访客预约人资格按角色识别（公司规则：开车访客的预约人不含商务人员）。
   默认 `all`，存量角色行为不变，收紧靠管理员显式配置。

Revision ID: e12b3c4d5e6
Revises: d12b3c4d5e6
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e12b3c4d5e6"
down_revision = "d12b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "vis_visit",
        sa.Column("id_deposit", sa.Integer(), nullable=False, server_default="0", comment="身份证是否留存门卫 0/1"),
    )
    op.add_column("vis_visit", sa.Column("id_deposited_at", sa.DateTime(), nullable=True, comment="证件留存时间"))
    op.add_column(
        "vis_visit",
        sa.Column("phone_deposit", sa.Integer(), nullable=False, server_default="0", comment="手机是否存入保密套 0/1"),
    )
    op.add_column("vis_visit", sa.Column("phone_deposited_at", sa.DateTime(), nullable=True, comment="手机寄存时间"))
    op.add_column(
        "vis_visit",
        sa.Column("card_no", sa.String(32), nullable=False, server_default="", comment="访客卡卡号（门卫发放时登记）"),
    )
    op.add_column("vis_visit", sa.Column("card_issued_at", sa.DateTime(), nullable=True, comment="发卡时间"))
    op.add_column("vis_visit", sa.Column("card_returned_at", sa.DateTime(), nullable=True, comment="回收卡时间"))

    op.add_column(
        "sys_role",
        sa.Column(
            "visit_book_scope",
            sa.String(16),
            nullable=False,
            server_default="all",
            comment="访客预约资格 all/no_vehicle/none（0.85.0）",
        ),
    )


def downgrade() -> None:
    op.drop_column("sys_role", "visit_book_scope")
    for col in (
        "card_returned_at",
        "card_issued_at",
        "card_no",
        "phone_deposited_at",
        "phone_deposit",
        "id_deposited_at",
        "id_deposit",
    ):
        op.drop_column("vis_visit", col)
