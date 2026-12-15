"""统一全库字符集排序规则（0.53.0，线上全流程测试 P1-7）。

现象：0.34+ 的迁移 `op.create_table(..., mysql_charset="utf8mb4")` **没带 `mysql_collate`**，
MySQL 8 会取**字符集的默认排序规则** `utf8mb4_0900_ai_ci`，而库里其余表是建库时的默认
（`utf8mb4_general_ci` / `utf8mb4_unicode_ci`）。结果跨表 `WHERE a.project_no = b.project_no`
直接报 `1267 Illegal mix of collations`，**数据质量的悬空引用诊断整片被跳过**（`skipped`）。

本迁移把所有**偏离库默认排序规则**的表 `CONVERT TO CHARACTER SET utf8mb4 COLLATE <库默认>`，
幂等（第二次跑没有偏离表就什么都不做）。

**后续迁移铁律**：`op.create_table` / 扩列必须显式写
`mysql_charset="utf8mb4", mysql_collate="<与库默认一致>"` —— 只写 charset 会拿到 0900_ai_ci。
`scripts/check_migration_drift.py` 已加「全库排序规则一致」检查，漂移会直接失败。

Revision ID: x2b3c4d5e6
Revises: w2b3c4d5e6
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "x2b3c4d5e6"
down_revision = "w2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    default = conn.execute(
        sa.text("SELECT default_collation_name FROM information_schema.SCHEMATA WHERE schema_name = DATABASE()")
    ).scalar()
    target = default or "utf8mb4_general_ci"
    tables = conn.execute(
        sa.text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' "
            "AND table_collation IS NOT NULL AND table_collation <> :target "
            "ORDER BY table_name"
        ),
        {"target": target},
    ).scalars().all()
    for name in tables:
        # 表名来自 information_schema（不是用户输入），仍用反引号包一层防关键字
        conn.execute(sa.text(f"ALTER TABLE `{name}` CONVERT TO CHARACTER SET utf8mb4 COLLATE {target}"))


def downgrade() -> None:
    """排序规则统一不可逆（也不该退回混用状态）—— 空实现。"""
