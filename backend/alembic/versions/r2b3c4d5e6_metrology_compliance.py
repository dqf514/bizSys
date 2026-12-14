"""资产计量 B1b（0.45.0）：期间核查 / 测量不确定度 / 标准物质 / 量值溯源链。

**只建表、不扩列、不回填**。8 张表：

- `ast_check_template` / `ast_check_record`
- `ast_uncertainty_record` / `ast_uncertainty_component`
- `ast_crm_batch` / `ast_crm_issue`
- `ast_trace_node` / `ast_trace_edge`

口径与 B1a 一致：唯一键含 `deleted`、TEXT 列 nullable、不建外键、表间只做软引用。

Revision ID: r2b3c4d5e6
Revises: q2b3c4d5e6
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "r2b3c4d5e6"
down_revision = "q2b3c4d5e6"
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
    "ast_check_template": ("template_no", "instrument_type", "status"),
    "ast_check_record": (
        "check_no",
        "instrument_id",
        "instrument_no",
        "check_date",
        "next_date",
        "trigger_type",
        "result",
        "deviation_status",
        "status",
    ),
    "ast_uncertainty_record": ("record_no", "instrument_id", "instrument_no", "eval_date", "status"),
    "ast_uncertainty_component": ("record_id",),
    "ast_crm_batch": ("batch_no", "material_name", "expiry_date", "status"),
    "ast_crm_issue": ("issue_no", "batch_id", "status"),
    "ast_trace_node": ("node_type", "resource_id", "code", "enabled"),
    "ast_trace_edge": ("from_node_id", "to_node_id"),
}

_TABLES = (
    "ast_trace_edge",
    "ast_trace_node",
    "ast_crm_issue",
    "ast_crm_batch",
    "ast_uncertainty_component",
    "ast_uncertainty_record",
    "ast_check_record",
    "ast_check_template",
)


def upgrade() -> None:
    op.create_table(
        "ast_check_template",
        *_BASE_COLS,
        sa.Column("template_no", sa.String(32), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("instrument_type", sa.String(16), server_default="general", nullable=False),
        sa.Column("apply_scope", sa.String(128), server_default="", nullable=False),
        sa.Column("method", sa.Text(), nullable=True),
        sa.Column("env_requirement", sa.String(255), server_default="", nullable=False),
        sa.Column("criteria", sa.Text(), nullable=True),
        sa.Column("cycle_months", sa.Integer(), server_default="6", nullable=False),
        sa.Column("sdr", sa.Numeric(18, 6), nullable=True),
        sa.Column("tpl_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", sa.String(16), server_default="enabled", nullable=False),
        sa.Column("remark", sa.String(500), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("template_no", "deleted", name="uq_ast_check_template_no"),
    )

    op.create_table(
        "ast_check_record",
        *_BASE_COLS,
        sa.Column("check_no", sa.String(32), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("instrument_no", sa.String(32), server_default="", nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("instrument_name", sa.String(128), server_default="", nullable=False),
        sa.Column("template_id", sa.BigInteger(), nullable=True),
        sa.Column("template_name", sa.String(128), server_default="", nullable=False),
        sa.Column("method", sa.Text(), nullable=True),
        sa.Column("check_date", sa.Date(), nullable=True),
        sa.Column("next_date", sa.Date(), nullable=True),
        sa.Column("trigger_type", sa.String(24), server_default="manual", nullable=False),
        sa.Column("env_temp", sa.Numeric(8, 2), nullable=True),
        sa.Column("env_humidity", sa.Numeric(8, 2), nullable=True),
        sa.Column("env_pressure", sa.String(64), server_default="", nullable=False),
        sa.Column("measured_json", sa.Text(), nullable=True),
        sa.Column("param_name", sa.String(64), server_default="", nullable=False),
        sa.Column("measured_value", sa.Numeric(18, 6), nullable=True),
        sa.Column("reference_value", sa.Numeric(18, 6), nullable=True),
        sa.Column("sdr", sa.Numeric(18, 6), nullable=True),
        sa.Column("deviation_ratio", sa.Numeric(18, 6), nullable=True),
        sa.Column("judge_mode", sa.String(16), server_default="manual", nullable=False),
        sa.Column("auto_conclusion", sa.String(16), server_default="", nullable=False),
        sa.Column("result", sa.String(16), server_default="pass", nullable=False),
        sa.Column("conclusion", sa.String(255), server_default="", nullable=False),
        sa.Column("deviation_desc", sa.Text(), nullable=True),
        sa.Column("deviation_action", sa.Text(), nullable=True),
        sa.Column("deviation_status", sa.String(16), server_default="none", nullable=False),
        sa.Column("handler", sa.String(64), server_default="", nullable=False),
        sa.Column("close_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("remark", sa.String(500), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("check_no", "deleted", name="uq_ast_check_record_no"),
    )

    op.create_table(
        "ast_uncertainty_record",
        *_BASE_COLS,
        sa.Column("record_no", sa.String(32), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("instrument_no", sa.String(32), server_default="", nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("instrument_name", sa.String(128), server_default="", nullable=False),
        sa.Column("parameter", sa.String(128), nullable=False),
        sa.Column("method", sa.String(200), server_default="", nullable=False),
        sa.Column("measure_range", sa.String(128), server_default="", nullable=False),
        sa.Column("measured_value", sa.String(128), server_default="", nullable=False),
        sa.Column("unit", sa.String(20), server_default="", nullable=False),
        sa.Column("template_name", sa.String(128), server_default="", nullable=False),
        sa.Column("uc", sa.Numeric(20, 8), nullable=True),
        sa.Column("expanded_u", sa.Numeric(20, 8), nullable=True),
        sa.Column("coverage_factor", sa.Numeric(10, 4), server_default="2", nullable=False),
        sa.Column("confidence", sa.String(20), server_default="95%", nullable=False),
        sa.Column("relative_u", sa.Numeric(12, 4), nullable=True),
        sa.Column("eval_date", sa.Date(), nullable=True),
        sa.Column("evaluator", sa.String(64), server_default="", nullable=False),
        sa.Column("reviewer", sa.String(64), server_default="", nullable=False),
        sa.Column("status", sa.String(16), server_default="draft", nullable=False),
        sa.Column("remark", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("record_no", "deleted", name="uq_ast_uncertainty_record_no"),
    )

    op.create_table(
        "ast_uncertainty_component",
        *_BASE_COLS,
        sa.Column("record_id", sa.BigInteger(), nullable=False),
        sa.Column("sort_no", sa.Integer(), server_default="0", nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("source", sa.String(300), server_default="", nullable=False),
        sa.Column("type", sa.String(1), server_default="B", nullable=False),
        sa.Column("distribution", sa.String(16), server_default="rect", nullable=False),
        sa.Column("comp_value", sa.Numeric(20, 10), server_default="0", nullable=False),
        sa.Column("divisor", sa.Numeric(10, 6), server_default="1", nullable=False),
        sa.Column("sensitivity", sa.Numeric(20, 10), server_default="1", nullable=False),
        sa.Column("std_u", sa.Numeric(20, 10), server_default="0", nullable=False),
        sa.Column("freedom", sa.Numeric(10, 2), nullable=True),
        sa.Column("contribution", sa.Numeric(12, 4), server_default="0", nullable=False),
        sa.Column("remark", sa.String(300), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "ast_crm_batch",
        *_BASE_COLS,
        sa.Column("batch_no", sa.String(64), nullable=False),
        sa.Column("material_name", sa.String(128), nullable=False),
        sa.Column("level", sa.String(32), server_default="", nullable=False),
        sa.Column("certified_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("stock_qty", sa.Numeric(14, 3), server_default="0", nullable=False),
        sa.Column("initial_qty", sa.Numeric(14, 3), server_default="0", nullable=False),
        sa.Column("unit", sa.String(16), server_default="支", nullable=False),
        sa.Column("min_stock", sa.Numeric(14, 3), server_default="0", nullable=False),
        sa.Column("manufacturer", sa.String(128), server_default="", nullable=False),
        sa.Column("storage", sa.String(128), server_default="", nullable=False),
        sa.Column("cert_no", sa.String(128), server_default="", nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("remark", sa.String(255), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("batch_no", "deleted", name="uq_ast_crm_batch_no"),
    )

    op.create_table(
        "ast_crm_issue",
        *_BASE_COLS,
        sa.Column("issue_no", sa.String(32), nullable=False),
        sa.Column("batch_id", sa.BigInteger(), nullable=False),
        sa.Column("batch_no", sa.String(64), server_default="", nullable=False),
        sa.Column("material_name", sa.String(128), server_default="", nullable=False),
        sa.Column("qty", sa.Numeric(14, 3), nullable=False),
        sa.Column("unit", sa.String(16), server_default="", nullable=False),
        sa.Column("purpose", sa.String(255), server_default="", nullable=False),
        sa.Column("used_by", sa.String(64), server_default="", nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("reviewer", sa.String(64), server_default="", nullable=False),
        sa.Column("review_at", sa.Date(), nullable=True),
        sa.Column("review_remark", sa.String(255), server_default="", nullable=False),
        sa.Column("stock_before", sa.Numeric(14, 3), nullable=True),
        sa.Column("stock_after", sa.Numeric(14, 3), nullable=True),
        sa.Column("remark", sa.String(255), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("issue_no", "deleted", name="uq_ast_crm_issue_no"),
    )

    op.create_table(
        "ast_trace_node",
        *_BASE_COLS,
        sa.Column("node_type", sa.String(16), nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("code", sa.String(80), server_default="", nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("org_type", sa.String(40), server_default="", nullable=False),
        sa.Column("cnas_no", sa.String(60), server_default="", nullable=False),
        sa.Column("scope", sa.Text(), nullable=True),
        sa.Column("address", sa.String(200), server_default="", nullable=False),
        sa.Column("contact", sa.String(60), server_default="", nullable=False),
        sa.Column("cert_no", sa.String(100), server_default="", nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("remark", sa.String(300), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "ast_trace_edge",
        *_BASE_COLS,
        sa.Column("from_node_id", sa.BigInteger(), nullable=False),
        sa.Column("to_node_id", sa.BigInteger(), nullable=False),
        sa.Column("cert_no", sa.String(100), server_default="", nullable=False),
        sa.Column("cal_date", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("measure_range", sa.String(120), server_default="", nullable=False),
        sa.Column("uncertainty", sa.String(120), server_default="", nullable=False),
        sa.Column("primary_edge", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("remark", sa.String(300), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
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
