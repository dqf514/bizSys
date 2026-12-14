"""校准证书复核（B6，0.49.0）：状态列 + 复核痕迹 + 电子签名。

`ast_calibration_cert` 扩 11 列：

- `status`：复核生命周期 `draft → approving → effective / rejected`（三条边全部由审批引擎驱动）；
- `flow_instance_id` / `reject_reason`：审批实例与驳回意见；
- `reviewed_by_id` / `reviewed_by` / `reviewed_at` / `review_comment`：复核痕迹；
- `review_content_hash` / `review_signature` / `review_sign_alg` / `review_sign_version`：B9 电子签名。

**存量行回填 `effective`**（不是 `draft`）：历史证书本来就在生效状态（器具日期已回写），
`reviewed_by` 留空 = **没有复核痕迹**（不伪造历史）。

Revision ID: v2b3c4d5e6
Revises: u2b3c4d5e6
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "v2b3c4d5e6"
down_revision = "u2b3c4d5e6"
branch_labels = None
depends_on = None

_TABLE = "ast_calibration_cert"

_COLUMNS = (
    ("status", sa.Column("status", sa.String(16), server_default="draft", nullable=False, comment="复核状态")),
    (
        "flow_instance_id",
        sa.Column("flow_instance_id", sa.BigInteger(), nullable=True, comment="审批实例 id"),
    ),
    ("reject_reason", sa.Column("reject_reason", sa.String(500), server_default="", nullable=False)),
    ("reviewed_by_id", sa.Column("reviewed_by_id", sa.BigInteger(), nullable=True, comment="复核人 sys_user.id")),
    ("reviewed_by", sa.Column("reviewed_by", sa.String(64), server_default="", nullable=False)),
    ("reviewed_at", sa.Column("reviewed_at", sa.DateTime(), nullable=True, comment="复核时间")),
    ("review_comment", sa.Column("review_comment", sa.String(500), server_default="", nullable=False)),
    (
        "review_content_hash",
        sa.Column("review_content_hash", sa.String(64), server_default="", nullable=False),
    ),
    ("review_signature", sa.Column("review_signature", sa.String(128), server_default="", nullable=False)),
    ("review_sign_alg", sa.Column("review_sign_alg", sa.String(32), server_default="", nullable=False)),
    ("review_sign_version", sa.Column("review_sign_version", sa.String(16), server_default="", nullable=False)),
)


def upgrade() -> None:
    for _name, column in _COLUMNS:
        op.add_column(_TABLE, column)
    op.create_index(f"ix_{_TABLE}_status", _TABLE, ["status"])
    # 存量证书本来就在生效状态 —— 回填 effective，且不写任何复核痕迹（不伪造历史）
    op.execute(sa.text(f"UPDATE {_TABLE} SET status = 'effective'"))


def downgrade() -> None:
    op.drop_index(f"ix_{_TABLE}_status", table_name=_TABLE)
    for name, _column in reversed(_COLUMNS):
        op.drop_column(_TABLE, name)
