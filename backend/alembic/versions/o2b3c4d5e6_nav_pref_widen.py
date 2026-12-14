"""`sys_user_pref.pref_value` 255 → 1024（0.41.0 导航收藏夹扩容）

导航收藏夹（`navShortcuts`，CSV `path:color`）每项约 27 字符，原上限 12 项已逼近
`String(255)`；本批把收藏夹上限提到 20 项（并与标签栏上方的 ShortcutBar 合并成一份数据），
255 必然溢出 —— `PrefIn` 又没有任何长度校验，写超长在 MySQL 上是 DataError 而不是业务错误。

**只扩列、不动数据**：`downgrade()` 改回 255（若已写入超长值，MySQL 会截断并告警，
这是显式取舍 —— 降级前应先清掉超长收藏）。

Revision ID: o2b3c4d5e6
Revises: nz2b3c4d5e6
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "o2b3c4d5e6"
down_revision = "nz2b3c4d5e6"
branch_labels = None
depends_on = None

_TABLE = "sys_user_pref"
_COLUMN = "pref_value"


def upgrade() -> None:
    op.alter_column(
        _TABLE,
        _COLUMN,
        existing_type=sa.String(255),
        type_=sa.String(1024),
        existing_nullable=False,
        existing_server_default=None,
    )


def downgrade() -> None:
    op.alter_column(
        _TABLE,
        _COLUMN,
        existing_type=sa.String(1024),
        type_=sa.String(255),
        existing_nullable=False,
        existing_server_default=None,
    )
