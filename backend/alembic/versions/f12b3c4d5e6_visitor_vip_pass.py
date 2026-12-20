"""VIP 通行卡（0.86.0，公司访客管理逻辑二期）。

公司场景 3：VIP 客户由办公室发放一定期限的权限卡、客户自己持有 ——
车辆进员工停车场、人员直接进园区及可进入区域。与单次访客单（vis_visit）不同：
不绑审批流、期限可跨月、过期是读时状态（valid_to < now，库里没有 expired 值）。

新表 `vis_vip_pass`（BaseModel 七列 + 业务列）。证件号 AES-GCM 密文
（域 `vis-vip-idno`，与访客单 / NDA / 黑名单的证件号域分隔）。
按访客域惯例 pass_no 只建普通索引（不建含 deleted 的唯一键）。

Revision ID: f12b3c4d5e6
Revises: e12b3c4d5e6
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "f12b3c4d5e6"
down_revision = "e12b3c4d5e6"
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
        "vis_vip_pass",
        sa.Column("pass_no", sa.String(32), nullable=False, server_default="", comment="VIP 卡编号（VP 取号）"),
        sa.Column("holder_name", sa.String(64), nullable=False, server_default="", comment="持有人姓名"),
        sa.Column("holder_phone", sa.String(32), nullable=False, server_default="", comment="持有人电话"),
        sa.Column("id_type", sa.String(16), nullable=False, server_default="", comment="证件类型"),
        sa.Column("id_no", sa.String(255), nullable=False, server_default="", comment="证件号（AES-GCM 密文）"),
        sa.Column("customer_id", sa.BigInteger(), nullable=True, comment="关联往来单位 id（软引用）"),
        sa.Column("customer_name", sa.String(128), nullable=False, server_default="", comment="关联往来单位名"),
        sa.Column("card_no", sa.String(32), nullable=False, server_default="", comment="实体卡卡号"),
        sa.Column(
            "custody", sa.String(16), nullable=False, server_default="self", comment="持有方式 self/guard"
        ),
        sa.Column("plate_no", sa.String(32), nullable=False, server_default="", comment="车辆车牌"),
        sa.Column("zone_ids", sa.Text(), nullable=False, comment="可进入区域 id 列表，逗号分隔"),
        sa.Column("valid_from", sa.DateTime(), nullable=True, comment="生效时间"),
        sa.Column("valid_to", sa.DateTime(), nullable=True, comment="失效时间"),
        sa.Column(
            "status", sa.String(16), nullable=False, server_default="active", comment="active/suspended/revoked"
        ),
        sa.Column("issued_by_id", sa.BigInteger(), nullable=True, comment="发放人 id"),
        sa.Column("issued_by_name", sa.String(64), nullable=False, server_default="", comment="发放人姓名"),
        sa.Column("remark", sa.Text(), nullable=False, comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_vis_vip_pass_pass_no", "vis_vip_pass", ["pass_no"])
    op.create_index("ix_vis_vip_pass_holder_name", "vis_vip_pass", ["holder_name"])
    op.create_index("ix_vis_vip_pass_card_no", "vis_vip_pass", ["card_no"])
    op.create_index("ix_vis_vip_pass_valid_to", "vis_vip_pass", ["valid_to"])
    op.create_index("ix_vis_vip_pass_status", "vis_vip_pass", ["status"])


def downgrade() -> None:
    for idx in ("status", "valid_to", "card_no", "holder_name", "pass_no"):
        op.drop_index(f"ix_vis_vip_pass_{idx}", table_name="vis_vip_pass")
    op.drop_table("vis_vip_pass")
