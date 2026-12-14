"""资源总控 B2（0.47.0）：统一码序列 / 别名 / GB/T 资产分类。

三张表：

- `ast_resource_code_seq`：17 位 7 段码的段内流水（`(segment_key, year)` 行锁取号）；
- `ast_resource_alias`：旧码 / 业务码 → 统一主码；
- `ast_asset_category`：GB/T 14885-2022 门类 / 中类 / 小类（216 条种子）。

**只建表、不扩列、不回填**；分类数据由 `app/seeds/asset_categories.py` 幂等写入。

Revision ID: s2b3c4d5e6
Revises: r2b3c4d5e6
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "s2b3c4d5e6"
down_revision = "r2b3c4d5e6"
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
    "ast_resource_code_seq": ("segment_key", "year"),
    "ast_resource_alias": ("alias_code", "resource_id"),
    "ast_asset_category": ("gate_code", "mid_code", "sub_code", "full_code", "status"),
}


def upgrade() -> None:
    op.create_table(
        "ast_resource_code_seq",
        *_BASE_COLS,
        sa.Column("segment_key", sa.String(64), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("segment_key", "year", "deleted", name="uq_ast_resource_code_seq"),
    )
    op.create_table(
        "ast_resource_alias",
        *_BASE_COLS,
        sa.Column("alias_code", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("resource_code", sa.String(32), server_default="", nullable=False),
        sa.Column("object_type", sa.String(24), server_default="", nullable=False),
        sa.Column("source", sa.String(24), server_default="", nullable=False),
        sa.Column("remark", sa.String(255), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("alias_code", "deleted", name="uq_ast_resource_alias_code"),
    )
    op.create_table(
        "ast_asset_category",
        *_BASE_COLS,
        sa.Column("gate_code", sa.String(16), nullable=False),
        sa.Column("gate_name", sa.String(64), server_default="", nullable=False),
        sa.Column("mid_code", sa.String(16), nullable=False),
        sa.Column("mid_name", sa.String(64), server_default="", nullable=False),
        sa.Column("sub_code", sa.String(16), nullable=False),
        sa.Column("sub_name", sa.String(64), server_default="", nullable=False),
        sa.Column("full_code", sa.String(32), nullable=False),
        sa.Column("dept_name", sa.String(64), server_default="", nullable=False),
        sa.Column("tag", sa.String(64), server_default="", nullable=False),
        sa.Column("meter", sa.String(8), server_default="否", nullable=False),
        sa.Column("status", sa.String(16), server_default="保留", nullable=False),
        sa.Column("remark", sa.String(255), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("full_code", "deleted", name="uq_ast_asset_category_full"),
    )
    for table, cols in _INDEXES.items():
        for col in cols:
            op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade() -> None:
    for table, cols in reversed(tuple(_INDEXES.items())):
        for col in reversed(cols):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    for table in ("ast_asset_category", "ast_resource_alias", "ast_resource_code_seq"):
        op.drop_table(table)
