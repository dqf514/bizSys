"""资产合规 B3（0.47.0）：检测登记 / 影响追溯 / 安装验证 / 改装单。

5 张表：

- `ast_detection_task`：检测任务 / 报告登记（登记即合规拦截点）；
- `ast_impact_trace` + `ast_impact_trace_item`：设备异常 → 受影响报告与结论；
- `ast_install_record`：IQ / OQ / PQ；
- `ast_modification_order`：改装单。

**只建表、不扩列、不回填**；不建外键（资源 / 报告均为软引用）。

Revision ID: t2b3c4d5e6
Revises: s2b3c4d5e6
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "t2b3c4d5e6"
down_revision = "s2b3c4d5e6"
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
    "ast_detection_task": ("task_no", "resource_id", "resource_code", "report_no", "status"),
    "ast_impact_trace": ("trace_no", "resource_id", "resource_code", "status", "conclusion"),
    "ast_impact_trace_item": ("trace_id", "report_no", "decision"),
    "ast_install_record": ("install_no", "resource_id", "resource_code", "conclusion", "status"),
    "ast_modification_order": ("mod_no", "resource_id", "resource_code", "status"),
}

_TABLES = (
    "ast_modification_order",
    "ast_install_record",
    "ast_impact_trace_item",
    "ast_impact_trace",
    "ast_detection_task",
)


def upgrade() -> None:
    op.create_table(
        "ast_detection_task",
        *_BASE_COLS,
        sa.Column("task_no", sa.String(60), nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("resource_code", sa.String(64), server_default="", nullable=False),
        sa.Column("resource_name", sa.String(128), server_default="", nullable=False),
        sa.Column("project", sa.String(200), server_default="", nullable=False),
        sa.Column("param_scope", sa.String(200), server_default="", nullable=False),
        sa.Column("started_at", sa.Date(), nullable=True),
        sa.Column("ended_at", sa.Date(), nullable=True),
        sa.Column("report_no", sa.String(60), server_default="", nullable=False),
        sa.Column("status", sa.String(16), server_default="open", nullable=False),
        sa.Column("block_reason", sa.String(300), server_default="", nullable=False),
        sa.Column("created_by_name", sa.String(64), server_default="", nullable=False),
        sa.Column("remark", sa.String(300), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_no", "deleted", name="uq_ast_detection_task_no"),
    )
    op.create_table(
        "ast_impact_trace",
        *_BASE_COLS,
        sa.Column("trace_no", sa.String(60), nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("resource_code", sa.String(64), server_default="", nullable=False),
        sa.Column("resource_name", sa.String(128), server_default="", nullable=False),
        sa.Column("source_type", sa.String(16), server_default="other", nullable=False),
        sa.Column("source_ref", sa.String(64), server_default="", nullable=False),
        sa.Column("window_from", sa.Date(), nullable=True),
        sa.Column("window_to", sa.Date(), nullable=True),
        sa.Column("owner", sa.String(64), server_default="", nullable=False),
        sa.Column("status", sa.String(16), server_default="open", nullable=False),
        sa.Column("conclusion", sa.String(16), server_default="", nullable=False),
        sa.Column("affected_reports", sa.Text(), nullable=True),
        sa.Column("remark", sa.String(300), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trace_no", "deleted", name="uq_ast_impact_trace_no"),
    )
    op.create_table(
        "ast_impact_trace_item",
        *_BASE_COLS,
        sa.Column("trace_id", sa.BigInteger(), nullable=False),
        sa.Column("report_no", sa.String(60), server_default="", nullable=False),
        sa.Column("task_no", sa.String(60), server_default="", nullable=False),
        sa.Column("decision", sa.String(16), server_default="pending", nullable=False),
        sa.Column("remark", sa.String(255), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "ast_install_record",
        *_BASE_COLS,
        sa.Column("install_no", sa.String(60), nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("resource_code", sa.String(64), server_default="", nullable=False),
        sa.Column("resource_name", sa.String(128), server_default="", nullable=False),
        sa.Column("stage", sa.String(8), server_default="IQ", nullable=False),
        sa.Column("plan_date", sa.Date(), nullable=True),
        sa.Column("execute_date", sa.Date(), nullable=True),
        sa.Column("conclusion", sa.String(16), server_default="pending", nullable=False),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("report_no", sa.String(120), server_default="", nullable=False),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("executed_by", sa.String(64), server_default="", nullable=False),
        sa.Column("reviewed_by", sa.String(64), server_default="", nullable=False),
        sa.Column("reviewed_at", sa.Date(), nullable=True),
        sa.Column("remark", sa.String(300), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("install_no", "deleted", name="uq_ast_install_record_no"),
    )
    op.create_table(
        "ast_modification_order",
        *_BASE_COLS,
        sa.Column("mod_no", sa.String(60), nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("resource_code", sa.String(64), server_default="", nullable=False),
        sa.Column("resource_name", sa.String(128), server_default="", nullable=False),
        sa.Column("reason", sa.String(300), server_default="", nullable=False),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("plan_date", sa.Date(), nullable=True),
        sa.Column("complete_date", sa.Date(), nullable=True),
        sa.Column("approver", sa.String(64), server_default="", nullable=False),
        sa.Column("status", sa.String(16), server_default="draft", nullable=False),
        sa.Column("remark", sa.String(300), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mod_no", "deleted", name="uq_ast_modification_order_no"),
    )
    for table, cols in _INDEXES.items():
        for col in cols:
            op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade() -> None:
    for table, cols in reversed(tuple(_INDEXES.items())):
        for col in reversed(cols):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    for table in _TABLES:
        op.drop_table(table)
