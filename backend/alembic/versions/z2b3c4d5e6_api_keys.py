"""后台 API Key 管理（0.54.0）：api key 表 + 调用历史表。

- `sys_api_key`：发放的 Key（只存 sha256 哈希与前缀）+ 权限/频率/过期/归属；
- `sys_api_key_call_log`：只追加的调用历史（AppendOnlyModel，无 deleted/version/update_*）。

**建表不写 mysql_charset / mysql_collate** —— 继承数据库默认字符集与排序规则，避免与
x2b3c4d5e6 统一的库默认 collation 不一致（见 `scripts/check_collation.py`）。

Revision ID: z2b3c4d5e6
Revises: y2b3c4d5e6
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "z2b3c4d5e6"
down_revision = "y2b3c4d5e6"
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


def upgrade() -> None:
    op.create_table(
        "sys_api_key",
        *_BASE_COLS,
        sa.Column("name", sa.String(64), server_default="", nullable=False, comment="用途名称"),
        sa.Column("key_prefix", sa.String(32), server_default="", nullable=False, comment="可见前缀（非密钥）"),
        sa.Column("key_hash", sa.String(64), nullable=False, comment="sha256(raw key)"),
        sa.Column("owner_id", sa.BigInteger(), nullable=False, comment="归属账号 sys_user.id"),
        sa.Column("owner_name", sa.String(64), server_default="", nullable=False, comment="归属账号名快照"),
        sa.Column("permissions", sa.Text(), nullable=True, comment="JSON 权限码数组"),
        sa.Column("rate_limit_per_minute", sa.Integer(), server_default="60", nullable=False, comment="每分钟上限，0=不限"),
        sa.Column("rate_limit_per_day", sa.Integer(), server_default="0", nullable=False, comment="每天上限，0=不限"),
        sa.Column("status", sa.String(16), server_default="enabled", nullable=False, comment="enabled/disabled"),
        sa.Column("expires_at", sa.DateTime(), nullable=True, comment="过期时间"),
        sa.Column("last_used_at", sa.DateTime(), nullable=True, comment="最近调用时间"),
        sa.Column("last_used_ip", sa.String(64), server_default="", nullable=False, comment="最近调用 IP"),
        sa.Column("remark", sa.String(255), server_default="", nullable=False, comment="备注"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash", name="uq_sys_api_key_hash"),
    )
    op.create_index("ix_sys_api_key_status", "sys_api_key", ["status"])
    op.create_index("ix_sys_api_key_owner", "sys_api_key", ["owner_id"])

    op.create_table(
        "sys_api_key_call_log",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="写入时间"),
        sa.Column("api_key_id", sa.BigInteger(), nullable=False, comment="sys_api_key.id"),
        sa.Column("api_key_name", sa.String(64), server_default="", nullable=False, comment="Key 名称快照"),
        sa.Column("owner_id", sa.BigInteger(), nullable=True, comment="归属账号快照"),
        sa.Column("method", sa.String(10), server_default="", nullable=False, comment="HTTP 方法"),
        sa.Column("path", sa.String(255), server_default="", nullable=False, comment="请求路径"),
        sa.Column("status_code", sa.Integer(), server_default="0", nullable=False, comment="HTTP 状态码"),
        sa.Column("duration_ms", sa.Integer(), server_default="0", nullable=False, comment="耗时（毫秒）"),
        sa.Column("client_ip", sa.String(64), server_default="", nullable=False, comment="客户端 IP"),
        sa.Column("user_agent", sa.String(255), server_default="", nullable=False, comment="User-Agent"),
        sa.Column("trace_id", sa.String(32), server_default="", nullable=False, comment="trace id"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sys_api_key_call_log_api_key_id", "sys_api_key_call_log", ["api_key_id"])
    op.create_index("ix_sys_api_key_call_key_time", "sys_api_key_call_log", ["api_key_id", "create_time"])


def downgrade() -> None:
    op.drop_index("ix_sys_api_key_call_key_time", table_name="sys_api_key_call_log")
    op.drop_index("ix_sys_api_key_call_log_api_key_id", table_name="sys_api_key_call_log")
    op.drop_table("sys_api_key_call_log")
    op.drop_index("ix_sys_api_key_owner", table_name="sys_api_key")
    op.drop_index("ix_sys_api_key_status", table_name="sys_api_key")
    op.drop_table("sys_api_key")
