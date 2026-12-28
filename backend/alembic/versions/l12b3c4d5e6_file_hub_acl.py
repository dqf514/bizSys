"""文件管理（统一 ACL 与 NAS 权限预留）：kb_permission 扩 4 列、kb_folder 扩继承开关列。

Revision ID: l12b3c4d5e6
Revises: k12b3c4d5e6
Create Date: 2026-12-28

- `kb_permission` 升级为**全站唯一文件权限表**（不另建第二张 ACL 表，避免双份真相）：
  - `effect`（allow/deny，Deny 一票否决）；
  - `actions`（细粒度能力 CSV；空串 = 按原 `perm` 三档 read/edit/manage 展开，存量行零迁移兼容）；
  - `propagate`（规则是否向下继承到子目录/文件）；
  - `resource_key`（`attachment` 类型存业务 domain 以配合 `(domain, id)` 复合主键；`path` 类型存 NAS 路径前缀）。
- `kb_folder.inherit_perm`：文件夹是否继承上级目录 / 空间权限（0 = 独立权限）。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "l12b3c4d5e6"
down_revision: str | None = "k12b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "kb_permission",
        sa.Column(
            "resource_key",
            sa.String(512),
            nullable=False,
            server_default="",
            comment="扩展资源键（附件domain/NAS路径前缀）",
        ),
    )
    op.add_column(
        "kb_permission",
        sa.Column("effect", sa.String(8), nullable=False, server_default="allow", comment="allow/deny"),
    )
    op.add_column(
        "kb_permission",
        sa.Column(
            "actions",
            sa.String(255),
            nullable=False,
            server_default="",
            comment="细粒度能力CSV，空按perm档位",
        ),
    )
    op.add_column(
        "kb_permission",
        sa.Column("propagate", sa.Integer(), nullable=False, server_default="1", comment="是否向下继承 1/0"),
    )
    op.create_index("ix_kb_permission_effect", "kb_permission", ["effect"])
    op.add_column(
        "kb_folder",
        sa.Column(
            "inherit_perm",
            sa.Integer(),
            nullable=False,
            server_default="1",
            comment="是否继承上级目录/空间权限 1/0",
        ),
    )


def downgrade() -> None:
    op.drop_column("kb_folder", "inherit_perm")
    op.drop_index("ix_kb_permission_effect", table_name="kb_permission")
    op.drop_column("kb_permission", "propagate")
    op.drop_column("kb_permission", "actions")
    op.drop_column("kb_permission", "effect")
    op.drop_column("kb_permission", "resource_key")
