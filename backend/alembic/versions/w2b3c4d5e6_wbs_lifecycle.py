"""WBS 工序流转（0.51.0）：`prj_project_task` 扩 4 列。

对齐塑车云脑 WBS 行的工序闭环（接收 / 提交 / 回退）：

- `actual_man_hours` / `actual_cnc_hours`：提交完工时**必须填报**的人员 / 设备工时（累加）；
- `last_progress_at` / `last_progress_by`：表格「最近更新」列（读时不再反查日志表）。

**只扩列、不新建表**：工时日报明细（`prj_worklog`）与里程碑台账（`prj_milestone`）另批补。

Revision ID: w2b3c4d5e6
Revises: v2b3c4d5e6
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "w2b3c4d5e6"
down_revision = "v2b3c4d5e6"
branch_labels = None
depends_on = None

_TABLE = "prj_project_task"

_COLUMNS = (
    ("actual_man_hours", sa.Column("actual_man_hours", sa.Numeric(10, 2), server_default="0", nullable=False)),
    ("actual_cnc_hours", sa.Column("actual_cnc_hours", sa.Numeric(10, 2), server_default="0", nullable=False)),
    ("last_progress_at", sa.Column("last_progress_at", sa.DateTime(), nullable=True)),
    ("last_progress_by", sa.Column("last_progress_by", sa.String(64), server_default="", nullable=False)),
)


def upgrade() -> None:
    for _name, column in _COLUMNS:
        op.add_column(_TABLE, column)


def downgrade() -> None:
    for name, _column in reversed(_COLUMNS):
        op.drop_column(_TABLE, name)
