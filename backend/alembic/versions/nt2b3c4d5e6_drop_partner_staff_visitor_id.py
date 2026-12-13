"""删除 `crm_partner_staff.visitor_id` 死列（0.33.0）

该列注释写的是「访客档案 id（B3 预登记）」，但**全仓没有任何一处写入**：
登记（`crm/staff_service.py::create_staff` / `portal/selfservice.py::register_staff`）
与审核（`review_staff`）都不碰它，访客域也没有反向回填 —— 它只是被 `_staff_out`
原样回显成 `visitorId`（永远是 `null`）并在列表里占一个索引。

留着有两个害处：接口出参里挂一个恒为 null 的字段（前端以为有「访客档案关联」能力），
以及 `crm_partner_staff` 上一个永远为空的索引白白拖慢写入。

`downgrade()` 把列与索引加回来（列可空，存量数据不需要回填）。

Revision ID: nt2b3c4d5e6
Revises: ns2b3c4d5e6
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op

revision = "nt2b3c4d5e6"
down_revision = "ns2b3c4d5e6"
branch_labels = None
depends_on = None

_TABLE = "crm_partner_staff"
_COLUMN = "visitor_id"
_INDEX = "ix_crm_partner_staff_visitor_id"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns(_TABLE)}
    if _COLUMN not in cols:
        return
    indexes = {i["name"] for i in inspector.get_indexes(_TABLE)}
    if _INDEX in indexes:
        op.drop_index(_INDEX, table_name=_TABLE)
    op.drop_column(_TABLE, _COLUMN)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns(_TABLE)}
    if _COLUMN in cols:
        return
    op.add_column(_TABLE, sa.Column(_COLUMN, sa.BigInteger(), nullable=True, comment="访客档案 id（B3 预登记）"))
    op.create_index(_INDEX, _TABLE, [_COLUMN])
