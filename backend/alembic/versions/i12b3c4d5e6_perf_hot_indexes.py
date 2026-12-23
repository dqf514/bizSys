"""高频筛选/关联列补热索引（P2 性能治理）

Revision ID: i12b3c4d5e6
Revises: h12b3c4d5e6
Create Date: 2026-12-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "i12b3c4d5e6"
down_revision: str | None = "h12b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXES = [
    ('sys_user', 'dept_id', 'ix_sys_user_dept_id'),
    ('approval_instance', 'definition_id', 'ix_approval_instance_definition_id'),
    ('hr_authorization', 'applicant_id', 'ix_hr_authorization_applicant_id'),
    ('hr_authorization', 'scope_device_id', 'ix_hr_authorization_scope_device_id'),
    ('ast_ledger', 'biz_id', 'ix_ast_ledger_biz_id'),
    ('ast_ledger', 'create_time', 'ix_ast_ledger_create_time'),
    ('oa_instance', 'form_key', 'ix_oa_instance_form_key'),
    ('vis_visit', 'host_user_id', 'ix_vis_visit_host_user_id'),
    ('vis_visit', 'customer_id', 'ix_vis_visit_customer_id'),
    ('vis_access_log', 'zone_id', 'ix_vis_access_log_zone_id'),
    ('vis_access_log', 'create_time', 'ix_vis_access_log_create_time'),
    ('fin_invoice', 'status', 'ix_fin_invoice_status'),
    ('approval_task', 'acted_by_id', 'ix_approval_task_acted_by_id'),
]


def upgrade() -> None:
    for table, col, name in _INDEXES:
        op.create_index(name, table, [col])


def downgrade() -> None:
    for table, _col, name in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
