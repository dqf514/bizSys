"""模型中心平台能力（0.39.0）：调度扫描日志 `mc_scan_log`

模型中心（塑车云脑功能规格在 bizSys 内原生重建）第六批、也是最后一批的落库动作，
**只建一张表、不扩列**：

- `mc_scan_log` —— 每日调度扫描（`modelcenter/scan.py`）的发现记录，**只追加**
  （继承 `AppendOnlyModel`：无 `deleted` / `version` / `update_*` 列，接口层也没有改删端点）。

口径（与模型 docstring 一致）：

- **幂等靠唯一键 `(kind, ref_no, due_date)`** —— 同一张单据同一个到期日扫多少次只留一行；
  `due_date` 变了（续期 / 改期）是一条新发现。
- **不建外键**：`ref_table` / `ref_no` / `ref_id` 是跨域软引用（源表分属 asset / quality 域），
  加外键会把「一键清空」与回收站彻底删除的顺序绑死。
- **不登记进「一键清空」**（`maintenance/service.py::_PURGE_TABLES`）：它是发现留痕，
  登记进 `RETAINED_AUDIT_TABLES` 与 `recycle.PURGE_PROTECTED_TABLES`。
- **MySQL 的 TEXT 列不能带 DEFAULT** → `detail` 一律 `nullable=True`。

**手写而非 autogenerate**：`alembic check` 存量漂移早已是红的，本迁移只关闭本批次自己的 diff。

Revision ID: nz2b3c4d5e6
Revises: ny2b3c4d5e6
Create Date: 2026-12-14
"""

import sqlalchemy as sa

from alembic import op

revision = "nz2b3c4d5e6"
down_revision = "ny2b3c4d5e6"
branch_labels = None
depends_on = None

#: 表名 → 需要建索引的列（与模型 `index=True` 一一对应；索引名走 SQLAlchemy 默认 `ix_<表>_<列>`）
_INDEXES: dict[str, tuple[str, ...]] = {
    "mc_scan_log": ("kind", "ref_no", "due_date", "scan_date"),
}


def upgrade() -> None:
    op.create_table(
        "mc_scan_log",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="写入时间"),
        sa.Column(
            "kind",
            sa.String(32),
            nullable=False,
            comment="calibration_due / license_due / loan_overdue / maint_delayed / capa_overdue / doc_due",
        ),
        sa.Column("ref_table", sa.String(64), nullable=False, server_default="", comment="来源表名"),
        sa.Column("ref_no", sa.String(64), nullable=False, comment="来源单号 / 业务编码"),
        sa.Column("ref_id", sa.BigInteger(), nullable=True, comment="来源行 id"),
        sa.Column("due_date", sa.Date(), nullable=False, comment="到期 / 计划日期（幂等键之一）"),
        sa.Column(
            "severity",
            sa.String(16),
            nullable=False,
            server_default="warn",
            comment="warn 临期 / critical 已逾期",
        ),
        sa.Column("title", sa.String(255), nullable=False, server_default="", comment="发现标题"),
        sa.Column("detail", sa.Text(), nullable=True, comment="发现详情"),
        sa.Column("scan_date", sa.Date(), nullable=False, comment="扫描日"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "ref_no", "due_date", name="uq_mc_scan_log_key"),
    )

    for table, cols in _INDEXES.items():
        for col in cols:
            op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade() -> None:
    for table, cols in reversed(list(_INDEXES.items())):
        for col in reversed(cols):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    op.drop_table("mc_scan_log")
