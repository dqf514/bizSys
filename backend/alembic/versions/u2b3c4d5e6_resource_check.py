"""资源扫码盘点 B5（0.48.0）：盘点单 + 盘点明细。

两张表：

- `ast_resource_check`：盘点单（`ZD` 取号，`draft → counting → done`）；
- `ast_resource_check_item`：明细行（账面快照 + 扫码结果）。

**只建表、不扩列、不回填**（盘点是新建能力，没有存量数据）。

Revision ID: u2b3c4d5e6
Revises: t2b3c4d5e6
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "u2b3c4d5e6"
down_revision = "t2b3c4d5e6"
branch_labels = None
depends_on = None

_BASE_COLS = [
    sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
    sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
    sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建人"),
    sa.Column("update_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
    sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新人"),
    sa.Column("version", sa.Integer(), nullable=True, comment="乐观锁版本"),
    sa.Column("deleted", sa.Integer(), server_default="0", nullable=False, comment="逻辑删除 0/1"),
]

_INDEXES: dict[str, tuple[str, ...]] = {
    "ast_resource_check": ("check_no", "scope_type", "status"),
    "ast_resource_check_item": ("check_id", "resource_id", "resource_code", "result"),
}


def upgrade() -> None:
    op.create_table(
        "ast_resource_check",
        *_BASE_COLS,
        sa.Column("check_no", sa.String(32), nullable=False, comment="盘点单号 ZD-…"),
        sa.Column("name", sa.String(128), server_default="", nullable=False, comment="盘点名称"),
        sa.Column("scope_type", sa.String(24), server_default="all", nullable=False, comment="范围类型"),
        sa.Column("scope_value", sa.String(128), server_default="", nullable=False, comment="范围取值"),
        sa.Column("plan_date", sa.Date(), nullable=True, comment="计划盘点日"),
        sa.Column("status", sa.String(16), server_default="draft", nullable=False, comment="draft/counting/done"),
        sa.Column("total_lines", sa.Integer(), server_default="0", nullable=False, comment="应盘"),
        sa.Column("found_lines", sa.Integer(), server_default="0", nullable=False, comment="已盘到"),
        sa.Column("missing_lines", sa.Integer(), server_default="0", nullable=False, comment="未盘到"),
        sa.Column("extra_lines", sa.Integer(), server_default="0", nullable=False, comment="范围外"),
        sa.Column("owner_id", sa.BigInteger(), nullable=True, comment="负责人 sys_user.id"),
        sa.Column("owner_name", sa.String(64), server_default="", nullable=False, comment="负责人名"),
        sa.Column("done_date", sa.Date(), nullable=True, comment="结盘日期"),
        sa.Column("remark", sa.String(500), server_default="", nullable=False, comment="备注"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("check_no", "deleted", name="uq_ast_resource_check_no"),
    )
    op.create_table(
        "ast_resource_check_item",
        *_BASE_COLS,
        sa.Column("check_id", sa.BigInteger(), nullable=False, comment="ast_resource_check.id"),
        sa.Column("line_no", sa.Integer(), server_default="1", nullable=False, comment="行号"),
        sa.Column("resource_id", sa.BigInteger(), nullable=False, comment="ast_resource.id"),
        sa.Column("resource_code", sa.String(64), server_default="", nullable=False, comment="快照业务编码"),
        sa.Column("resource_name", sa.String(128), server_default="", nullable=False, comment="快照名称"),
        sa.Column("object_type", sa.String(24), server_default="", nullable=False, comment="快照对象类型"),
        sa.Column("dept_name", sa.String(128), server_default="", nullable=False, comment="快照部门"),
        sa.Column("location", sa.String(128), server_default="", nullable=False, comment="快照安置地点"),
        sa.Column("expected_status", sa.String(24), server_default="", nullable=False, comment="快照生命周期状态"),
        sa.Column("result", sa.String(16), server_default="pending", nullable=False, comment="扫码结果"),
        sa.Column("scanned_at", sa.DateTime(), nullable=True, comment="扫码时间"),
        sa.Column("scanned_by", sa.String(64), server_default="", nullable=False, comment="扫码人"),
        sa.Column("scanned_code", sa.String(64), server_default="", nullable=False, comment="实际扫到的码"),
        sa.Column("remark", sa.String(300), server_default="", nullable=False, comment="备注"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("check_id", "resource_id", "deleted", name="uq_ast_resource_check_item"),
    )
    for table, cols in _INDEXES.items():
        for col in cols:
            op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade() -> None:
    for table, cols in reversed(tuple(_INDEXES.items())):
        for col in reversed(cols):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    for table in ("ast_resource_check_item", "ast_resource_check"):
        op.drop_table(table)
