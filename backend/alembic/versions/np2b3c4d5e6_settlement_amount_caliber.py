"""结算金额口径：推导基数 + 调整留痕 + 合同报价双向链

Revision ID: np2b3c4d5e6
Revises: no2b3c4d5e6
Create Date: 2026-12-13

手写迁移（不 autogenerate，避免误删既有索引/列）。

结算金额此前是纯人工录入（且 `task_id` 唯一，一任务一结算单），与合同金额之间没有任何
可回放的推导关系。本迁移补三件事：

- `fin_settlement` + `base_amount` / `adjust_amount`：结算金额 = 推导基数 + 人工调整累计；
  基数取「合同可开票余额」（合同金额 − 同合同其它未驳回结算单金额合计）创建/调整时快照；
- 新表 `fin_settlement_adjust`：推导（derive）与人工调整（manual）每次变化落一行，只新增不回改；
- `ctr_contract` + `quotation_id`：与 `sales_quotation.contract_id` 形成双向链。

存量数据不回填 base_amount / adjust_amount（默认 0）：老结算单按「人工口径」保留，
只有新建或调整时才写留痕。
"""

import sqlalchemy as sa

from alembic import op

revision = "np2b3c4d5e6"
down_revision = "no2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "fin_settlement",
        sa.Column(
            "base_amount",
            sa.Numeric(18, 2),
            nullable=False,
            server_default="0.00",
            comment="推导基数（合同可开票余额，创建/调整时快照）",
        ),
    )
    op.add_column(
        "fin_settlement",
        sa.Column(
            "adjust_amount",
            sa.Numeric(18, 2),
            nullable=False,
            server_default="0.00",
            comment="人工调整累计（可正可负）",
        ),
    )

    op.create_table(
        "fin_settlement_adjust",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("settlement_id", sa.BigInteger(), nullable=False, comment="fin_settlement.id"),
        sa.Column(
            "action",
            sa.String(16),
            nullable=False,
            server_default="manual",
            comment="derive 推导 / manual 人工调整",
        ),
        sa.Column(
            "before_amount", sa.Numeric(18, 2), nullable=False, server_default="0.00", comment="调整前结算金额"
        ),
        sa.Column(
            "after_amount", sa.Numeric(18, 2), nullable=False, server_default="0.00", comment="调整后结算金额"
        ),
        sa.Column(
            "delta", sa.Numeric(18, 2), nullable=False, server_default="0.00", comment="本次变化额（after - before）"
        ),
        sa.Column("base_amount", sa.Numeric(18, 2), nullable=False, server_default="0.00", comment="当时的推导基数"),
        sa.Column("reason", sa.String(500), nullable=False, server_default="", comment="调整原因"),
        sa.Column("operator_id", sa.BigInteger(), nullable=True, comment="操作人"),
        sa.Column("operator_name", sa.String(64), nullable=False, server_default="", comment="操作人姓名冗余"),
        sa.Column("create_time", sa.DateTime(), server_default=sa.func.now(), nullable=False, comment="创建时间"),
        sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建人"),
        sa.Column("update_time", sa.DateTime(), server_default=sa.func.now(), nullable=False, comment="更新时间"),
        sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新人"),
        sa.Column("version", sa.Integer(), nullable=True, server_default="0", comment="乐观锁版本"),
        sa.Column("deleted", sa.Integer(), nullable=False, server_default="0", comment="逻辑删除 0/1"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_fin_settlement_adjust_settlement_id", "fin_settlement_adjust", ["settlement_id"])

    op.add_column(
        "ctr_contract",
        sa.Column("quotation_id", sa.BigInteger(), nullable=True, comment="sales_quotation.id（由报价转合同时回填）"),
    )
    op.create_index("ix_ctr_contract_quotation_id", "ctr_contract", ["quotation_id"])


def downgrade() -> None:
    op.drop_index("ix_ctr_contract_quotation_id", table_name="ctr_contract")
    op.drop_column("ctr_contract", "quotation_id")

    op.drop_index("ix_fin_settlement_adjust_settlement_id", table_name="fin_settlement_adjust")
    op.drop_table("fin_settlement_adjust")

    op.drop_column("fin_settlement", "adjust_amount")
    op.drop_column("fin_settlement", "base_amount")
