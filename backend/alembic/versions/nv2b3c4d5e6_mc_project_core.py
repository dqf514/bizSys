"""模型中心项目核心（0.35.0）：评审 / 评审意见 / WBS 进度日志 / 成本归集 / 结项

模型中心（塑车云脑功能规格在 bizSys 内原生重建）第二批落库动作，**只建 5 张新表、不扩列**：

1. `prj_review` —— 项目评审轮次（唯一键 `(project_id, round_no, deleted)`，软删写自身 id 可重建）；
2. `prj_review_item` —— 评审意见（闭环单元，关闭必须填关闭证据）；
3. `prj_task_progress_log` —— WBS 进度轨迹（进度真相仍在 `prj_project_task.progress`，本表只是审计轨迹）；
4. `prj_cost_ledger` —— 项目成本归集台账（**永不与 `fin_settlement` 合并**）；
5. `prj_closure` —— 项目结项单（唯一键 `(project_id, deleted)`，一个项目同时只有一张生效单）。

**手写而非 autogenerate**：`alembic check` 在 0.34.0 之前就已是红的（存量库与模型之间有
NOT NULL / 列注释 / 6 处外键 `ondelete` 的历史漂移），autogenerate 会把那些**不属于本次**的
diff 一起吐出来；本迁移只关闭本批次自己的 diff，存量漂移保持原样。

**MySQL 的 TEXT 列不能带 DEFAULT** → `archive_list` / `cost_summary` / `description` 一律
`nullable=True`，由应用层 `default=""` 兜底。

**外键**：只对**同域父表**建（`prj_review_item.review_id` → `prj_review.id`、
`prj_review.project_id` / `prj_cost_ledger.project_id` / `prj_closure.project_id` → `prj_project.id`、
`prj_task_progress_log.project_task_id` → `prj_project_task.id`），与 `_PURGE_TABLES` 的
「子表在前」顺序一致（`maintenance/service.py`）。

Revision ID: nv2b3c4d5e6
Revises: nu2b3c4d5e6
Create Date: 2026-12-13
"""

import sqlalchemy as sa

from alembic import op

revision = "nv2b3c4d5e6"
down_revision = "nu2b3c4d5e6"
branch_labels = None
depends_on = None

_BASE_COLS = [
    sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
    sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
    sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建人"),
    sa.Column("update_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
    sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新人"),
    sa.Column("version", sa.Integer(), nullable=True, comment="乐观锁版本"),
    sa.Column("deleted", sa.Integer(), nullable=False, comment="逻辑删除 0/1"),
]

#: 表名 → 需要建索引的列（与模型 `index=True` 一一对应；索引名走 SQLAlchemy 默认 `ix_<表>_<列>`）
_INDEXES: dict[str, tuple[str, ...]] = {
    "prj_review": ("project_id", "conclusion", "status"),
    "prj_review_item": ("review_id", "project_id", "owner_id", "status"),
    "prj_task_progress_log": ("project_task_id", "project_id", "operator_id"),
    "prj_cost_ledger": (
        "project_id",
        "project_no",
        "wbs_code",
        "cost_type",
        "period",
        "source_type",
        "source_no",
    ),
    "prj_closure": ("project_id", "project_no", "status", "flow_instance_id"),
}


def upgrade() -> None:
    # --- 1) 评审轮次 ---
    op.create_table(
        "prj_review",
        sa.Column("project_id", sa.BigInteger(), nullable=False, comment="所属项目"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="项目编号冗余"),
        sa.Column("round_no", sa.Integer(), nullable=False, server_default="1", comment="评审轮次（同项目内唯一）"),
        sa.Column("revision", sa.String(32), nullable=False, server_default="", comment="评审对象版本号（R0 / R1 …）"),
        sa.Column("title", sa.String(255), nullable=False, server_default="", comment="评审主题"),
        sa.Column("wbs_code", sa.String(32), nullable=False, server_default="", comment="关联 WBS 编码（可空 = 整项目）"),
        sa.Column("review_date", sa.Date(), nullable=True, comment="评审日期"),
        sa.Column("participants", sa.String(500), nullable=False, server_default="", comment="参与人（姓名，逗号分隔）"),
        sa.Column(
            "conclusion",
            sa.String(16),
            nullable=False,
            server_default="pending",
            comment="pending/pass/conditional/fail（字典 mc_review_conclusion）",
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="open", comment="open/closed，见 REVIEW_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        sa.Column("closed_at", sa.DateTime(), nullable=True, comment="关闭时间"),
        sa.Column("closed_by", sa.BigInteger(), nullable=True, comment="关闭人 sys_user.id"),
        sa.Column("closed_by_name", sa.String(64), nullable=False, server_default="", comment="关闭人姓名"),
        *_BASE_COLS,
        sa.ForeignKeyConstraint(["project_id"], ["prj_project.id"]),
        sa.PrimaryKeyConstraint("id"),
        # `deleted` 入唯一键：软删时写自身 id（recycle.DELETED_AS_ID_TABLES），同项目同轮次可重建
        sa.UniqueConstraint("project_id", "round_no", "deleted", name="uq_prj_review_project_round"),
    )

    # --- 2) 评审意见 ---
    op.create_table(
        "prj_review_item",
        sa.Column("review_id", sa.BigInteger(), nullable=False, comment="所属评审轮次"),
        sa.Column("project_id", sa.BigInteger(), nullable=False, comment="项目 id 冗余（跨轮次按项目查）"),
        sa.Column("part_location", sa.String(128), nullable=False, server_default="", comment="部位 / 区域"),
        sa.Column("view_name", sa.String(64), nullable=False, server_default="", comment="视图 / 视角"),
        sa.Column("description", sa.Text(), nullable=True, comment="意见描述"),
        sa.Column("owner_id", sa.BigInteger(), nullable=True, comment="责任人 sys_user.id"),
        sa.Column("owner_name", sa.String(64), nullable=False, server_default="", comment="责任人姓名"),
        sa.Column("due_date", sa.Date(), nullable=True, comment="整改期限"),
        sa.Column("status", sa.String(16), nullable=False, server_default="open", comment="open/closed"),
        sa.Column(
            "close_evidence", sa.String(500), nullable=False, server_default="", comment="关闭证据（关闭时必填）"
        ),
        sa.Column("closed_at", sa.DateTime(), nullable=True, comment="关闭时间"),
        sa.Column("closed_by", sa.BigInteger(), nullable=True, comment="关闭人 sys_user.id"),
        sa.Column("closed_by_name", sa.String(64), nullable=False, server_default="", comment="关闭人姓名"),
        *_BASE_COLS,
        sa.ForeignKeyConstraint(["review_id"], ["prj_review.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    # --- 3) WBS 进度日志 ---
    op.create_table(
        "prj_task_progress_log",
        sa.Column("project_task_id", sa.BigInteger(), nullable=False, comment="甘特行 id"),
        sa.Column("project_id", sa.BigInteger(), nullable=False, comment="项目 id 冗余"),
        sa.Column("wbs_code", sa.String(32), nullable=False, server_default="", comment="WBS 编码冗余"),
        sa.Column("progress_before", sa.Integer(), nullable=False, server_default="0", comment="变更前进度"),
        sa.Column("progress_after", sa.Integer(), nullable=False, server_default="0", comment="变更后进度"),
        sa.Column("actual_date", sa.Date(), nullable=True, comment="实际完成日期"),
        sa.Column("note", sa.String(500), nullable=False, server_default="", comment="说明"),
        sa.Column("operator_id", sa.BigInteger(), nullable=True, comment="操作人 sys_user.id"),
        sa.Column("operator_name", sa.String(64), nullable=False, server_default="", comment="操作人姓名"),
        *_BASE_COLS,
        sa.ForeignKeyConstraint(["project_task_id"], ["prj_project_task.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    # --- 4) 成本归集台账 ---
    op.create_table(
        "prj_cost_ledger",
        sa.Column("project_id", sa.BigInteger(), nullable=False, comment="所属项目"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="项目编号冗余"),
        sa.Column("wbs_code", sa.String(32), nullable=False, server_default="", comment="归属 WBS 编码（可空 = 整项目）"),
        sa.Column(
            "cost_type",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="字典 mc_cost_type：labor/machine/material/outsourced/other",
        ),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False, server_default="0", comment="金额（元）"),
        sa.Column("period", sa.String(7), nullable=False, server_default="", comment="归期 YYYY-MM"),
        sa.Column(
            "source_type",
            sa.String(16),
            nullable=False,
            server_default="manual",
            comment="quote/timesheet/work_order/outsourcing/manual",
        ),
        sa.Column("source_no", sa.String(64), nullable=False, server_default="", comment="来源单号（幂等判重用）"),
        sa.Column("note", sa.String(500), nullable=False, server_default="", comment="说明"),
        *_BASE_COLS,
        sa.ForeignKeyConstraint(["project_id"], ["prj_project.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    # --- 5) 项目结项 ---
    op.create_table(
        "prj_closure",
        sa.Column("project_id", sa.BigInteger(), nullable=False, comment="所属项目"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="项目编号冗余"),
        sa.Column("close_date", sa.Date(), nullable=True, comment="结项日期（审批通过时落）"),
        sa.Column("archive_list", sa.Text(), nullable=True, comment="归档资料清单（JSON 文本或纯文本）"),
        sa.Column("cost_summary", sa.Text(), nullable=True, comment="成本汇总快照（JSON 文本）"),
        sa.Column("final_revision", sa.String(32), nullable=False, server_default="", comment="最终版本号（R3 …）"),
        sa.Column(
            "status", sa.String(16), nullable=False, server_default="docs_ready", comment="docs_ready/approving/archived"
        ),
        sa.Column(
            "flow_instance_id", sa.BigInteger(), nullable=True, comment="审批实例 approval_instance.id"
        ),
        sa.Column("reject_reason", sa.String(500), nullable=False, server_default="", comment="驳回意见"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        sa.Column("archived_at", sa.DateTime(), nullable=True, comment="归档时间"),
        sa.Column("archived_by", sa.BigInteger(), nullable=True, comment="归档人 sys_user.id"),
        sa.Column("archived_by_name", sa.String(64), nullable=False, server_default="", comment="归档人姓名"),
        *_BASE_COLS,
        sa.ForeignKeyConstraint(["project_id"], ["prj_project.id"]),
        sa.PrimaryKeyConstraint("id"),
        # `deleted` 入唯一键：一个项目同时只有一张生效结项单，软删后可重建
        sa.UniqueConstraint("project_id", "deleted", name="uq_prj_closure_project"),
    )

    for table, cols in _INDEXES.items():
        for col in cols:
            op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade() -> None:
    for table, cols in reversed(list(_INDEXES.items())):
        for col in reversed(cols):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    # 子表在前
    op.drop_table("prj_closure")
    op.drop_table("prj_cost_ledger")
    op.drop_table("prj_task_progress_log")
    op.drop_table("prj_review_item")
    op.drop_table("prj_review")
