"""七维分配的类型化资源引用 + 授权设备引用校验（0.32.0）

`task_assignment.resource_id` 是一条**多态列**：同一个 id 在不同维度指向不同表
（人 → `sys_user`、机 → `ast_equipment`、料 → `ast_item`、样车 → `ast_prototype`），
既没有外键也没有存在性校验；而前端只提交 `resource_code` / `resource_name` 两段
纯文本、`resource_id` 永远是 NULL。后果：

- 排程的「时段独占」按 `(dimension, resource_id)` 占用 —— id 为空等于**不占资源**；
- B9-C3 的派工授权校验（派「机」要持有覆盖该设备的授权）因没有设备 id 而形同虚设。

本次按维度拆出四条**类型化引用列**并从存量 `resource_id` 回填。

**不建 DB 外键**（跨域引用）：外键会把回收站的彻底删除与「一键清空」的删除顺序绑死 ——
`ast_equipment` 在 `maintenance/service.py::_PURGE_TABLES` 里排在 `task_assignment`
**之前**，加外键后清空会直接报外键约束错误。存在性改由写入时校验
（`task/extension.py::apply_resource` / `hr/authorization_router.py::_resolve_device`）。

`resource_id` **保留为兼容镜像**（主数据维度恒等于对应 `*_id`），不回填不到的行
保持原样：读取走 `TaskAssignment.ref_id`（类型化列优先、回落镜像），
历史单据不会因为「查不到主数据」而突然失效。

`hr_authorization.scope_device_id` **不做数据清洗**：指向不存在设备的授权按 fail-closed
口径永远匹配不上（静默失效），但把它置空等于把「限某设备」放宽成「不限设备」——
那是**放宽权限**，迁移绝不能做。写入侧从本次起校验存在性。

Revision ID: ns2b3c4d5e6
Revises: nr2b3c4d5e6
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op

revision = "ns2b3c4d5e6"
down_revision = "nr2b3c4d5e6"
branch_labels = None
depends_on = None

_COLUMNS = (
    ("person_id", "人员 sys_user.id"),
    ("equipment_id", "设备 ast_equipment.id"),
    ("material_id", "物料 ast_item.id"),
    ("vehicle_id", "样车 ast_prototype.id"),
)


def upgrade() -> None:
    for name, comment in _COLUMNS:
        op.add_column("task_assignment", sa.Column(name, sa.BigInteger(), nullable=True, comment=comment))
        op.create_index(f"ix_task_assignment_{name}", "task_assignment", [name])

    # 回填：只认**未软删**的主数据，匹配不上的保持 NULL（历史行继续走兼容镜像）
    op.execute(
        """
        UPDATE task_assignment a
        JOIN sys_user u ON u.id = a.resource_id AND u.deleted = 0
        SET a.person_id = a.resource_id
        WHERE a.dimension = 'person' AND a.resource_id IS NOT NULL AND a.deleted = 0
        """
    )
    op.execute(
        """
        UPDATE task_assignment a
        JOIN ast_equipment e ON e.id = a.resource_id AND e.deleted = 0
        SET a.equipment_id = a.resource_id
        WHERE a.dimension = 'equipment' AND a.resource_id IS NOT NULL AND a.deleted = 0
        """
    )
    op.execute(
        """
        UPDATE task_assignment a
        JOIN ast_item i ON i.id = a.resource_id AND i.deleted = 0
        SET a.material_id = a.resource_id
        WHERE a.dimension = 'material' AND a.resource_id IS NOT NULL AND a.deleted = 0
        """
    )
    op.execute(
        """
        UPDATE task_assignment a
        JOIN ast_prototype p ON p.id = a.resource_id AND p.deleted = 0
        SET a.vehicle_id = a.resource_id
        WHERE a.dimension = 'vehicle' AND a.resource_id IS NOT NULL AND a.deleted = 0
        """
    )


def downgrade() -> None:
    for name, _comment in reversed(_COLUMNS):
        op.drop_index(f"ix_task_assignment_{name}", table_name="task_assignment")
        op.drop_column("task_assignment", name)
