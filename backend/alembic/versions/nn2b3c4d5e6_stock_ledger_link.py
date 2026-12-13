"""采购出入库接库存台账 + 物资采购订单挂采购合同（库存一本账）

Revision ID: nn2b3c4d5e6
Revises: nm2b3c4d5e6
Create Date: 2026-12-13

手写迁移（不 autogenerate，避免误删既有索引/列）：

- `pur_stock_order` + `warehouse_id` / `warehouse_name`：台账仓库 `ast_warehouse.id`
  （原 `warehouse` 只是字典 code 字符串，无法落到库存台账）。
- `pur_stock_item` + `item_id` / `item_code`：存货台账 `ast_item.id`
  （原明细只有品名/规格文本，确认时无法写 `ast_ledger`）。
- `ast_purchase_order` + `contract_id` / `contract_no` / `contract_name`：挂采购合同
  `pur_contract.id`，采购双线（pur_* / ast_*）从此可互查。

存量数据不回填：老单据的 `item_id` 为空，确认时按「品名 + 规格」唯一匹配，
匹配不到则拒绝确认（95004）—— 宁可让用户补选存货，也不允许纸面入库而账上没货。
"""

import sqlalchemy as sa

from alembic import op

revision = "nn2b3c4d5e6"
down_revision = "nm2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pur_stock_order",
        sa.Column("warehouse_id", sa.BigInteger(), nullable=True, comment="台账仓库 ast_warehouse.id"),
    )
    op.create_index("ix_pur_stock_order_warehouse_id", "pur_stock_order", ["warehouse_id"])
    op.add_column(
        "pur_stock_order",
        sa.Column("warehouse_name", sa.String(128), nullable=False, server_default="", comment="台账仓库名冗余"),
    )

    op.add_column("pur_stock_item", sa.Column("item_id", sa.BigInteger(), nullable=True, comment="存货 ast_item.id"))
    op.create_index("ix_pur_stock_item_item_id", "pur_stock_item", ["item_id"])
    op.add_column(
        "pur_stock_item",
        sa.Column("item_code", sa.String(32), nullable=False, server_default="", comment="存货编码冗余"),
    )

    op.add_column(
        "ast_purchase_order",
        sa.Column("contract_id", sa.BigInteger(), nullable=True, comment="关联采购合同 pur_contract.id"),
    )
    op.create_index("ix_ast_purchase_order_contract_id", "ast_purchase_order", ["contract_id"])
    op.add_column(
        "ast_purchase_order",
        sa.Column("contract_no", sa.String(32), nullable=False, server_default="", comment="采购合同号冗余"),
    )
    op.add_column(
        "ast_purchase_order",
        sa.Column("contract_name", sa.String(255), nullable=False, server_default="", comment="采购合同名冗余"),
    )


def downgrade() -> None:
    op.drop_column("ast_purchase_order", "contract_name")
    op.drop_column("ast_purchase_order", "contract_no")
    op.drop_index("ix_ast_purchase_order_contract_id", table_name="ast_purchase_order")
    op.drop_column("ast_purchase_order", "contract_id")

    op.drop_column("pur_stock_item", "item_code")
    op.drop_index("ix_pur_stock_item_item_id", table_name="pur_stock_item")
    op.drop_column("pur_stock_item", "item_id")

    op.drop_column("pur_stock_order", "warehouse_name")
    op.drop_index("ix_pur_stock_order_warehouse_id", table_name="pur_stock_order")
    op.drop_column("pur_stock_order", "warehouse_id")
