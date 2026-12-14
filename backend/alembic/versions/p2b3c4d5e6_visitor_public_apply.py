"""访客自助预约（对外免登录）扩列（0.44.0）

对外免登录的访客预约入口需要四个现有 `vis_visit` 装不下的字段：

- `id_type` —— 证件类型（`id_no` 只存号码，类型此前只能靠 `visitor_type` 猜）；
- `companion_count` / `companion_names` —— **同行人数与同行人姓名**。
  注意 `escort_names` 是**内部陪同与见证人**，语义完全不同，**不能复用**；
- `public_token` —— 对外自助查询令牌（bearer 凭证）。凭「单号 + 手机号」换令牌，
  之后查进度 / 看二维码 / 取消都只认它。

**`public_token` 用非唯一索引**（不是唯一索引）：存量行与内部录入单的该列是空串，
MySQL 唯一索引不允许多个重复值（`''` 不是 NULL），建唯一索引会让存量数据直接建不起来；
令牌本身 24 字节随机、服务端生成时查重重试，冲突概率可忽略。

**不建外键、不建表**：`companion_*` / `id_type` / `public_token` 都是访客单自身的属性，
与往来单位（`crm_customer`）**刻意不关联** —— 来访者手填的单位未必在库内。

Revision ID: p2b3c4d5e6
Revises: o2b3c4d5e6
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "p2b3c4d5e6"
down_revision = "o2b3c4d5e6"
branch_labels = None
depends_on = None

_TABLE = "vis_visit"
_INDEX = "ix_vis_visit_public_token"

_COLUMNS = (
    ("id_type", sa.String(16), "证件类型 idcard/passport/hk_macau/other（字典 visitor_id_type）"),
    ("companion_count", sa.Integer(), "同行人数（不含本人）"),
    ("companion_names", sa.String(500), "同行人姓名，逗号分隔"),
    ("public_token", sa.String(64), "对外自助查询令牌（bearer 凭证，不进日志/列表出参）"),
)


def upgrade() -> None:
    for name, type_, comment in _COLUMNS:
        default = sa.text("0") if name == "companion_count" else sa.text("''")
        op.add_column(
            _TABLE,
            sa.Column(name, type_, nullable=False, server_default=default, comment=comment),
        )
    op.create_index(_INDEX, _TABLE, ["public_token"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    for name, _type, _comment in reversed(_COLUMNS):
        op.drop_column(_TABLE, name)
