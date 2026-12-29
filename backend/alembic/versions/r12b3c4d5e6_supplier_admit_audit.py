"""P4-B/C：供应商证照、名录签名快照、考察审核与绩效卡，客户准入阶段列。

Revision ID: r12b3c4d5e6
Revises: q12b3c4d5e6
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "r12b3c4d5e6"
down_revision: str | None = "q12b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BASE_COLS = [
    sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
    sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
    sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建人"),
    sa.Column("update_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
    sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新人"),
    sa.Column("version", sa.Integer(), nullable=True, comment="乐观锁版本"),
    sa.Column("deleted", sa.Integer(), nullable=True, comment="逻辑删除 0/1"),
]


def upgrade() -> None:
    op.add_column("crm_customer", sa.Column("admit_stage", sa.String(32), nullable=False, server_default=""))
    op.add_column("crm_customer", sa.Column("risk_level", sa.String(16), nullable=False, server_default=""))
    op.add_column("crm_customer", sa.Column("parent_supplier_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_crm_customer_admit_stage", "crm_customer", ["admit_stage"])

    op.add_column("qms_nonconformity", sa.Column("supplier_audit_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_qms_nonconformity_supplier_audit_id", "qms_nonconformity", ["supplier_audit_id"])
    op.add_column("qms_capa", sa.Column("supplier_audit_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_qms_capa_supplier_audit_id", "qms_capa", ["supplier_audit_id"])

    op.create_table(
        "crm_supplier_cert",
        sa.Column("customer_id", sa.BigInteger(), nullable=False),
        sa.Column("cert_type", sa.String(32), nullable=False, server_default="other"),
        sa.Column("cert_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("issuing_body", sa.String(128), nullable=False, server_default=""),
        sa.Column("scope_text", sa.Text(), nullable=True),
        sa.Column("scope_items", sa.Text(), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="valid"),
        sa.Column("verified_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("verified_at", sa.DateTime(), nullable=True),
        sa.Column("verify_url", sa.String(255), nullable=False, server_default=""),
        sa.Column("verify_result", sa.String(32), nullable=False, server_default=""),
        sa.Column("verify_note", sa.String(500), nullable=False, server_default=""),
        sa.Column("remark", sa.String(500), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_crm_supplier_cert_customer_id", "crm_supplier_cert", ["customer_id"])
    op.create_index("ix_crm_supplier_cert_status", "crm_supplier_cert", ["status"])

    op.create_table(
        "crm_supplier_list_snapshot",
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("signature", sa.String(128), nullable=False, server_default=""),
        sa.Column("sign_version", sa.String(16), nullable=False, server_default="v1"),
        sa.Column("snapshot_json", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="current"),
        sa.Column("publish_reason", sa.String(255), nullable=False, server_default=""),
        sa.Column("published_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version_no", name="uq_sup_list_snapshot_ver"),
    )
    op.create_index("ix_crm_supplier_list_snapshot_status", "crm_supplier_list_snapshot", ["status"])

    op.create_table(
        "crm_supplier_audit",
        sa.Column("audit_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("customer_id", sa.BigInteger(), nullable=False),
        sa.Column("supplier_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("audit_type", sa.String(16), nullable=False, server_default="doc"),
        sa.Column("template_code", sa.String(64), nullable=False, server_default="general_v1"),
        sa.Column("template_version", sa.String(32), nullable=False, server_default="1.0.0"),
        sa.Column("template_snapshot", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("flow_instance_id", sa.BigInteger(), nullable=True),
        sa.Column("score", sa.Numeric(5, 2), nullable=True),
        sa.Column("veto_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("conclusion", sa.String(16), nullable=False, server_default=""),
        sa.Column("audit_date", sa.Date(), nullable=True),
        sa.Column("auditor", sa.String(64), nullable=False, server_default=""),
        sa.Column("risk_level", sa.String(16), nullable=False, server_default=""),
        sa.Column("admit_target_status", sa.String(16), nullable=False, server_default="qualified"),
        sa.Column("summary", sa.String(1000), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_crm_supplier_audit_audit_no", "crm_supplier_audit", ["audit_no"])
    op.create_index("ix_crm_supplier_audit_customer_id", "crm_supplier_audit", ["customer_id"])
    op.create_index("ix_crm_supplier_audit_audit_type", "crm_supplier_audit", ["audit_type"])
    op.create_index("ix_crm_supplier_audit_status", "crm_supplier_audit", ["status"])

    op.create_table(
        "crm_supplier_audit_item",
        sa.Column("audit_id", sa.BigInteger(), nullable=False),
        sa.Column("item_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("clause_ref", sa.String(64), nullable=False, server_default=""),
        sa.Column("question", sa.String(500), nullable=False, server_default=""),
        sa.Column("veto_flag", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("star_flag", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("weight", sa.Numeric(6, 2), nullable=False, server_default="1"),
        sa.Column("score", sa.Numeric(5, 2), nullable=True),
        sa.Column("result", sa.String(16), nullable=False, server_default="na"),
        sa.Column("evidence_note", sa.String(500), nullable=False, server_default=""),
        sa.Column("ncr_id", sa.BigInteger(), nullable=True),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_crm_supplier_audit_item_audit_id", "crm_supplier_audit_item", ["audit_id"])

    op.create_table(
        "crm_supplier_scorecard",
        sa.Column("customer_id", sa.BigInteger(), nullable=False),
        sa.Column("supplier_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("period", sa.String(16), nullable=False, server_default=""),
        sa.Column("iqc_pass_rate", sa.Numeric(5, 2), nullable=True),
        sa.Column("on_time_rate", sa.Numeric(5, 2), nullable=True),
        sa.Column("overdue_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("quality_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("delivery_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("service_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("total_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("grade", sa.String(16), nullable=False, server_default=""),
        sa.Column("light", sa.String(16), nullable=False, server_default=""),
        sa.Column("scores_json", sa.Text(), nullable=True),
        sa.Column("remark", sa.String(500), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_id", "period", "deleted", name="uq_sup_scorecard_period"),
    )
    op.create_index("ix_crm_supplier_scorecard_customer_id", "crm_supplier_scorecard", ["customer_id"])
    op.create_index("ix_crm_supplier_scorecard_period", "crm_supplier_scorecard", ["period"])


def downgrade() -> None:
    for idx in ("ix_crm_supplier_scorecard_period", "ix_crm_supplier_scorecard_customer_id"):
        op.drop_index(idx, table_name="crm_supplier_scorecard")
    op.drop_table("crm_supplier_scorecard")
    op.drop_index("ix_crm_supplier_audit_item_audit_id", table_name="crm_supplier_audit_item")
    op.drop_table("crm_supplier_audit_item")
    for idx in (
        "ix_crm_supplier_audit_status",
        "ix_crm_supplier_audit_audit_type",
        "ix_crm_supplier_audit_customer_id",
        "ix_crm_supplier_audit_audit_no",
    ):
        op.drop_index(idx, table_name="crm_supplier_audit")
    op.drop_table("crm_supplier_audit")
    op.drop_index("ix_crm_supplier_list_snapshot_status", table_name="crm_supplier_list_snapshot")
    op.drop_table("crm_supplier_list_snapshot")
    for idx in ("ix_crm_supplier_cert_status", "ix_crm_supplier_cert_customer_id"):
        op.drop_index(idx, table_name="crm_supplier_cert")
    op.drop_table("crm_supplier_cert")

    op.drop_index("ix_qms_capa_supplier_audit_id", table_name="qms_capa")
    op.drop_column("qms_capa", "supplier_audit_id")
    op.drop_index("ix_qms_nonconformity_supplier_audit_id", table_name="qms_nonconformity")
    op.drop_column("qms_nonconformity", "supplier_audit_id")

    op.drop_index("ix_crm_customer_admit_stage", table_name="crm_customer")
    op.drop_column("crm_customer", "parent_supplier_id")
    op.drop_column("crm_customer", "risk_level")
    op.drop_column("crm_customer", "admit_stage")
