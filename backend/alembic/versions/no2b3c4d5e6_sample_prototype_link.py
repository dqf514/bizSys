"""样品三台账单向收敛：任务样品 / 访客交接 → 样件台账

Revision ID: no2b3c4d5e6
Revises: nn2b3c4d5e6
Create Date: 2026-12-13

手写迁移（不 autogenerate，避免误删既有索引/列）。

样品在系统里有三条互不相干的账：`task_sample`（任务样品）、`ast_prototype`（样件台账）、
`vis_sample_handover`（访客交接），彼此零外键、流水三条。本迁移只补**单向**外键列：

- `task_sample` + `prototype_id` / `prototype_code`：指向 `ast_prototype.id`；
- `vis_sample_handover` + `prototype_id` / `prototype_code`：同上。

**样件台账不反向写**（不新增指向任务样品/交接单的列），流水也不物理合并 —— 合并发生在
读取时（`app/services/sample_movements.py::timeline`）。存量数据不回填：老数据保持
「未关联」，后续编辑/登记时按 VIN / 编号唯一匹配自动补上；匹配不到就留空，**不猜**。
"""

import sqlalchemy as sa

from alembic import op

revision = "no2b3c4d5e6"
down_revision = "nn2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "task_sample",
        sa.Column("prototype_id", sa.BigInteger(), nullable=True, comment="样件 ast_prototype.id"),
    )
    op.create_index("ix_task_sample_prototype_id", "task_sample", ["prototype_id"])
    op.add_column(
        "task_sample",
        sa.Column("prototype_code", sa.String(64), nullable=False, server_default="", comment="样件编号冗余"),
    )

    op.add_column(
        "vis_sample_handover",
        sa.Column("prototype_id", sa.BigInteger(), nullable=True, comment="样件 ast_prototype.id"),
    )
    op.create_index("ix_vis_sample_handover_prototype_id", "vis_sample_handover", ["prototype_id"])
    op.add_column(
        "vis_sample_handover",
        sa.Column("prototype_code", sa.String(64), nullable=False, server_default="", comment="样件编号冗余"),
    )


def downgrade() -> None:
    op.drop_column("vis_sample_handover", "prototype_code")
    op.drop_index("ix_vis_sample_handover_prototype_id", table_name="vis_sample_handover")
    op.drop_column("vis_sample_handover", "prototype_id")

    op.drop_column("task_sample", "prototype_code")
    op.drop_index("ix_task_sample_prototype_id", table_name="task_sample")
    op.drop_column("task_sample", "prototype_id")
