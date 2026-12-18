"""制造域任务关联键（0.62.0，线上反馈 FB202612170001 P1-1）。

测试报告 §3.1「业务域与制造域之间无关联键」：工单 / 油泥批次 / 工程变更 / 检验单
只挂 `project_no` 字符串，**无法追溯到任务**（任务层面的计划、工时、结算与车间
执行层割裂；项目编号变更/输错即静默断链）。

本迁移给四张表新增 `task_id`（BIGINT NULL，软引用 `task_task.id`，**不建外键** ——
存在性由写入时经 `refs` "task_id" kind 校验，与 0.36.0 跨域引用口径一致；外键会把
回收站彻底删除与「一键清空」的删除顺序绑死）。编号仅作展示，ID 为关联主键。

存量行 task_id = NULL（不回填——历史数据无法可靠反推所属任务）。

Revision ID: d12b3c4d5e6
Revises: c12b3c4d5e6
Create Date: 2026-12-18
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "d12b3c4d5e6"
down_revision = "c12b3c4d5e6"
branch_labels = None
depends_on = None

_TABLES = ("mes_work_order", "mes_clay_batch", "mes_change_request", "qms_inspection")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column(
                "task_id",
                sa.BigInteger(),
                nullable=True,
                comment="关联任务 id（task_task.id，软引用不建外键；0.62.0 制造域追溯链）",
            ),
        )
        op.create_index(f"ix_{table}_task_id", table, ["task_id"])


def downgrade() -> None:
    for table in _TABLES:
        op.drop_index(f"ix_{table}_task_id", table_name=table)
        op.drop_column(table, "task_id")
