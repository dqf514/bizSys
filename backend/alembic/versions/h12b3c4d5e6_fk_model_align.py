"""对齐 6 个外键与模型定义（去除模型未声明的 DB 级 CASCADE 与命名差异）

Revision ID: h12b3c4d5e6
Revises: g12b3c4d5e6
Create Date: 2026-12-24

背景：早期手写迁移为 6 张子表的外键加了命名约束并带 `ON DELETE CASCADE`，而模型 `ForeignKey(...)`
未声明 `name` / `ondelete`（默认 RESTRICT），删除走应用层回收站 / 软删与 ORM 逻辑。
`alembic check` 因此持续报 6 对 remove_fk/add_fk。统一回模型口径（RESTRICT、未命名约束），
避免数据库层隐式物理级联绕过回收站与审计，并让全新迁移库与 `create_all` 测试库保持一致。
"""

from collections.abc import Sequence

from alembic import op

revision: str = "h12b3c4d5e6"
down_revision: str | None = "g12b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FKS = [
    ("ast_bom_line", "fk_ast_bom_line_bom", "ast_bom", "bom_id", "id"),
    ("prd_schedule", "fk_prd_schedule_plan", "prd_plan", "plan_id", "id"),
    ("prj_project_task", "fk_prj_project_task_project", "prj_project", "project_id", "id"),
    ("task_assignment", "fk_task_assignment_task", "task_task", "task_id", "id"),
    ("task_process", "fk_task_process_task", "task_task", "task_id", "id"),
    ("task_trace", "fk_task_trace_task", "task_task", "task_id", "id"),
]


def upgrade() -> None:
    for table, db_fk_name, ref_table, col, ref_col in _FKS:
        op.drop_constraint(db_fk_name, table, type_="foreignkey")
        op.create_foreign_key(None, table, ref_table, [col], [ref_col])


def downgrade() -> None:
    for table, db_fk_name, ref_table, col, ref_col in _FKS:
        # MySQL 自动生成的未命名外键名形如 <table>_ibfk_<n>；先按列查出再删
        bind = op.get_bind()
        inspector_rows = bind.exec_driver_sql(
            "SELECT CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE "
            f"WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = '{table}' "
            f"AND COLUMN_NAME = '{col}' AND REFERENCED_TABLE_NAME = '{ref_table}'"
        ).fetchall()
        for (cname,) in inspector_rows:
            op.drop_constraint(cname, table, type_="foreignkey")
        op.create_foreign_key(db_fk_name, table, ref_table, [col], [ref_col], ondelete="CASCADE")
