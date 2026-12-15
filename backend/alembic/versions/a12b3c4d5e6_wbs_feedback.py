"""WBS 反馈整改（0.55.0）：建议工时列 + 工序更新履历表。

- `prj_project_task` 新增 `suggested_man_hours` / `suggested_cnc_hours`（工时日报显示建议工时，管理员可改）；
- 新表 `prj_task_change_log`：记录工序新增 / 编辑（字段级差异）/ 接收 / 进度 / 提交 / 回退 / 删除 / 建议工时修改，
  供「最近更新 + 更新履历明细」展示与工时日报统计。

**不写 mysql_charset / mysql_collate** —— 继承数据库默认字符集与排序规则。

Revision ID: a12b3c4d5e6
Revises: z2b3c4d5e6
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "a12b3c4d5e6"
down_revision = "z2b3c4d5e6"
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


def upgrade() -> None:
    op.add_column(
        "prj_project_task",
        sa.Column("suggested_man_hours", sa.Numeric(10, 2), server_default="0", nullable=False, comment="建议人员工时（h）"),
    )
    op.add_column(
        "prj_project_task",
        sa.Column("suggested_cnc_hours", sa.Numeric(10, 2), server_default="0", nullable=False, comment="建议设备工时（h）"),
    )

    op.create_table(
        "prj_task_change_log",
        *_BASE_COLS,
        sa.Column("project_task_id", sa.BigInteger(), nullable=False, comment="prj_project_task.id"),
        sa.Column("project_id", sa.BigInteger(), nullable=False, comment="项目 id 冗余"),
        sa.Column("wbs_code", sa.String(32), server_default="", nullable=False, comment="WBS 编码冗余"),
        sa.Column("action", sa.String(24), server_default="", nullable=False, comment="变更动作"),
        sa.Column("field_name", sa.String(32), server_default="", nullable=False, comment="字段"),
        sa.Column("old_value", sa.String(255), server_default="", nullable=False, comment="变更前"),
        sa.Column("new_value", sa.String(255), server_default="", nullable=False, comment="变更后"),
        sa.Column("summary", sa.String(500), server_default="", nullable=False, comment="可读摘要"),
        sa.Column("operator_id", sa.BigInteger(), nullable=True, comment="操作人 sys_user.id"),
        sa.Column("operator_name", sa.String(64), server_default="", nullable=False, comment="操作人姓名"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_prj_task_change_log_project_task_id", "prj_task_change_log", ["project_task_id"])
    op.create_index("ix_prj_task_change_log_project_id", "prj_task_change_log", ["project_id"])
    op.create_index("ix_prj_task_change_log_wbs_code", "prj_task_change_log", ["wbs_code"])
    op.create_index("ix_prj_task_change_log_action", "prj_task_change_log", ["action"])
    op.create_index("ix_prj_task_change_log_operator_id", "prj_task_change_log", ["operator_id"])


def downgrade() -> None:
    op.drop_index("ix_prj_task_change_log_operator_id", table_name="prj_task_change_log")
    op.drop_index("ix_prj_task_change_log_action", table_name="prj_task_change_log")
    op.drop_index("ix_prj_task_change_log_wbs_code", table_name="prj_task_change_log")
    op.drop_index("ix_prj_task_change_log_project_id", table_name="prj_task_change_log")
    op.drop_index("ix_prj_task_change_log_project_task_id", table_name="prj_task_change_log")
    op.drop_table("prj_task_change_log")
    op.drop_column("prj_project_task", "suggested_cnc_hours")
    op.drop_column("prj_project_task", "suggested_man_hours")
