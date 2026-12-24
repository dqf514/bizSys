"""sys_user 增加 perm_version 权限版本号（权限缓存按版本隔离，多 worker 撤销即时生效）

Revision ID: k12b3c4d5e6
Revises: j12b3c4d5e6
Create Date: 2026-12-24

背景：原权限缓存为进程内按 user_id 字典（默认 5s TTL），且 `invalidate_perm_cache`
在业务代码中零调用点——多 worker / 多副本部署下撤销权限对其他进程最长不可控地延迟，
角色/菜单变更后也无人主动清缓存。引入 `perm_version`：角色、角色菜单、用户角色、
菜单权限码或角色状态变更时对相关用户 `perm_version + 1`，权限缓存 key 使用
`(user_id, perm_version)` 并配 Redis 不可变版本快照，跨 worker 提交即生效。

存量库由 alembic 迁移加列（server_default '0'），测试 `create_all` 由 conftest 补列。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "k12b3c4d5e6"
down_revision: str | None = "j12b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sys_user",
        sa.Column(
            "perm_version",
            sa.Integer(),
            nullable=False,
            server_default="0",
            comment="权限版本号：角色/菜单授权变更自增，权限缓存按版本隔离",
        ),
    )


def downgrade() -> None:
    op.drop_column("sys_user", "perm_version")
