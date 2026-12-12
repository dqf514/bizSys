"""用户管理：回填 `sys_user.dept_name`（部门列空白修复）

用户管理表单只提交 `deptId`，`deptName` 一直为空串，而创建/更新接口按请求体原样落库，
导致「用户管理」列表的部门列空白（`dept_id` 与 `sys_user_dept` 任职其实是对的）。

本次：① 写入侧由 `sys_dept` 派生 `dept_name`（`admin/org.py::sync_primary_membership`）；
② 存量数据在此一次性回填；③ 读取侧 `_user_out` 再兜一层。

Revision ID: nm2b3c4d5e6
Revises: nl2b3c4d5e6
Create Date: 2026-12-12
"""

from alembic import op

revision = "nm2b3c4d5e6"
down_revision = "nl2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE sys_user u JOIN sys_dept d ON d.id = u.dept_id "
        "SET u.dept_name = d.name "
        "WHERE u.dept_id IS NOT NULL AND (u.dept_name IS NULL OR u.dept_name = '')"
    )


def downgrade() -> None:
    # 纯数据回填，不可逆（也不应把部门名清回去）
    pass
