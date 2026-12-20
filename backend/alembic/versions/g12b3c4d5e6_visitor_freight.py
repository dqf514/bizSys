"""货运车辆登记（0.87.0，公司访客管理逻辑三期）。

公司场景 4（双墩路大门）：发货人 H5 提前登记（发货单位 / 运输物品 / 接收人 / 货车车牌）→
司机证件（身份证/驾驶证/行驶证）与手机门卫留存，车辆不得直接进入园区 →
收货人到门口带车辆进入园区 → 离场登记。

新表 `vis_freight`（BaseModel 七列 + 业务列）。状态机
`registered → escorted → left`（registered 可 cancelled）。
司机证件号 AES-GCM 密文（域 `vis-freight-docno`，与访客单 / NDA / 黑名单 / VIP 的域分隔）。
按访客域惯例 freight_no 只建普通索引（不建含 deleted 的唯一键）。

Revision ID: g12b3c4d5e6
Revises: f12b3c4d5e6
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "g12b3c4d5e6"
down_revision = "f12b3c4d5e6"
branch_labels = None
depends_on = None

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
    op.create_table(
        "vis_freight",
        sa.Column("freight_no", sa.String(32), nullable=False, server_default="", comment="货运登记单号（HY 取号）"),
        sa.Column("shipper_company", sa.String(128), nullable=False, server_default="", comment="发货单位"),
        sa.Column("shipper_name", sa.String(64), nullable=False, server_default="", comment="发货人联系人"),
        sa.Column("shipper_phone", sa.String(32), nullable=False, server_default="", comment="发货人联系电话"),
        sa.Column("goods_name", sa.String(255), nullable=False, server_default="", comment="运输物品"),
        sa.Column("receiver_user_id", sa.BigInteger(), nullable=True, comment="接收人 id（内部账号）"),
        sa.Column("receiver_name", sa.String(64), nullable=False, server_default="", comment="接收人姓名"),
        sa.Column("plate_no", sa.String(32), nullable=False, server_default="", comment="货车车牌"),
        sa.Column("driver_name", sa.String(64), nullable=False, server_default="", comment="司机姓名"),
        sa.Column("driver_phone", sa.String(32), nullable=False, server_default="", comment="司机电话"),
        sa.Column(
            "doc_type", sa.String(16), nullable=False, server_default="", comment="留存证件类型 idcard/driver_license/vehicle_license"
        ),
        sa.Column("doc_no", sa.String(255), nullable=False, server_default="", comment="证件号（AES-GCM 密文）"),
        sa.Column("doc_deposited", sa.Integer(), nullable=False, server_default="0", comment="证件是否门卫留存 0/1"),
        sa.Column("doc_deposited_at", sa.DateTime(), nullable=True, comment="证件留存时间"),
        sa.Column("phone_deposited", sa.Integer(), nullable=False, server_default="0", comment="手机是否门卫留存 0/1"),
        sa.Column("phone_deposited_at", sa.DateTime(), nullable=True, comment="手机留存时间"),
        sa.Column(
            "status",
            sa.String(16),
            nullable=False,
            server_default="registered",
            comment="registered/escorted/left/cancelled",
        ),
        sa.Column("escorted_at", sa.DateTime(), nullable=True, comment="接车入园时间"),
        sa.Column("left_at", sa.DateTime(), nullable=True, comment="离场时间"),
        sa.Column("source", sa.String(16), nullable=False, server_default="wechat", comment="来源"),
        sa.Column("public_token", sa.String(64), nullable=False, server_default="", comment="发货人查询令牌"),
        sa.Column("remark", sa.Text(), nullable=False, comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_vis_freight_freight_no", "vis_freight", ["freight_no"])
    op.create_index("ix_vis_freight_shipper_company", "vis_freight", ["shipper_company"])
    op.create_index("ix_vis_freight_shipper_phone", "vis_freight", ["shipper_phone"])
    op.create_index("ix_vis_freight_plate_no", "vis_freight", ["plate_no"])
    op.create_index("ix_vis_freight_status", "vis_freight", ["status"])
    op.create_index("ix_vis_freight_public_token", "vis_freight", ["public_token"])


def downgrade() -> None:
    for idx in ("public_token", "status", "plate_no", "shipper_phone", "shipper_company", "freight_no"):
        op.drop_index(f"ix_vis_freight_{idx}", table_name="vis_freight")
    op.drop_table("vis_freight")
