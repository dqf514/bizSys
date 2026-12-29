"""P4 收尾 A（F06/G-10）：发运运单段、只追加在途事件与货运/样品交接发运关联列。

Revision ID: t12b3c4d5e6
Revises: s12b3c4d5e6
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "t12b3c4d5e6"
down_revision: str | None = "s12b3c4d5e6"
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

_APPEND_COLS = [
    sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
]


def upgrade() -> None:
    op.create_table(
        "prj_shipment_leg",
        sa.Column("leg_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("shipment_id", sa.BigInteger(), nullable=False),
        sa.Column("leg_seq", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("origin", sa.String(255), nullable=False, server_default=""),
        sa.Column("destination", sa.String(255), nullable=False, server_default=""),
        sa.Column("carrier", sa.String(64), nullable=False, server_default=""),
        sa.Column("tracking_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("vehicle_no", sa.String(32), nullable=False, server_default=""),
        sa.Column("driver_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("driver_phone", sa.String(32), nullable=False, server_default=""),
        sa.Column("plan_depart_at", sa.DateTime(), nullable=True),
        sa.Column("actual_depart_at", sa.DateTime(), nullable=True),
        sa.Column("eta", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("remark", sa.String(500), nullable=False, server_default=""),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("leg_no", "deleted", name="uq_prj_shipment_leg_no"),
    )
    for name, col in (
        ("ix_prj_shipment_leg_leg_no", "leg_no"),
        ("ix_prj_shipment_leg_shipment_id", "shipment_id"),
        ("ix_prj_shipment_leg_status", "status"),
    ):
        op.create_index(name, "prj_shipment_leg", [col])

    op.create_table(
        "prj_shipment_event",
        sa.Column("shipment_id", sa.BigInteger(), nullable=False),
        sa.Column("leg_id", sa.BigInteger(), nullable=True),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("ref_event_id", sa.BigInteger(), nullable=True),
        sa.Column("happen_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("location_text", sa.String(255), nullable=False, server_default=""),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=True),
        sa.Column("description", sa.String(1000), nullable=False, server_default=""),
        sa.Column("operator_name", sa.String(64), nullable=False, server_default=""),
        *_APPEND_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    for name, col in (
        ("ix_prj_shipment_event_shipment_id", "shipment_id"),
        ("ix_prj_shipment_event_leg_id", "leg_id"),
        ("ix_prj_shipment_event_event_type", "event_type"),
    ):
        op.create_index(name, "prj_shipment_event", [col])

    op.add_column("vis_freight", sa.Column("shipment_id", sa.BigInteger(), nullable=True))
    op.add_column("vis_freight", sa.Column("leg_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_vis_freight_shipment_id", "vis_freight", ["shipment_id"])
    op.add_column("vis_sample_handover", sa.Column("shipment_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_vis_sample_handover_shipment_id", "vis_sample_handover", ["shipment_id"])


def downgrade() -> None:
    op.drop_index("ix_vis_sample_handover_shipment_id", table_name="vis_sample_handover")
    op.drop_column("vis_sample_handover", "shipment_id")
    op.drop_index("ix_vis_freight_shipment_id", table_name="vis_freight")
    op.drop_column("vis_freight", "leg_id")
    op.drop_column("vis_freight", "shipment_id")
    for name in (
        "ix_prj_shipment_event_event_type",
        "ix_prj_shipment_event_leg_id",
        "ix_prj_shipment_event_shipment_id",
    ):
        op.drop_index(name, table_name="prj_shipment_event")
    op.drop_table("prj_shipment_event")
    for name in ("ix_prj_shipment_leg_status", "ix_prj_shipment_leg_shipment_id", "ix_prj_shipment_leg_leg_no"):
        op.drop_index(name, table_name="prj_shipment_leg")
    op.drop_table("prj_shipment_leg")
