"""B13 用户反馈与产品建议 BBS

新增表（前缀 `fb_`）：

- `fb_feedback`：反馈单（每条反馈生成一个 case，单号 `FB` + 日期 + 流水）；
- `fb_reply`：处理轨迹（答复 / 修复说明 / 排期 / 不予处理 / 内部备注）；
- `fb_attachment`：截图（可绑反馈单或某条回复，下载鉴权按反馈单可见性）；
- `fb_vote`：「我也遇到」附议；
- `fb_read`：开发者已读回执（按人记录）。

注意：`alembic/env.py` 与 `scripts/check_migration_drift.py` 的模型清单必须 import
feedback 域 models，否则 autogenerate / 漂移检测看不见这五张表。
MySQL 不允许 TEXT 列带 DEFAULT，JSON / 长文本列在应用层兜底。

Revision ID: nl2b3c4d5e6
Revises: nk2b3c4d5e6
Create Date: 2026-12-12
"""

import sqlalchemy as sa

from alembic import op

revision = "nl2b3c4d5e6"
down_revision = "nk2b3c4d5e6"
branch_labels = None
depends_on = None

_BASE_COLS = [
    sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
    sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
    sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建人"),
    sa.Column("update_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
    sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新人"),
    sa.Column("version", sa.Integer(), nullable=True, comment="乐观锁版本"),
    sa.Column("deleted", sa.Integer(), nullable=True, comment="逻辑删除 0/1"),
]


def upgrade() -> None:
    op.create_table(
        "fb_feedback",
        sa.Column("case_no", sa.String(32), nullable=False, comment="反馈单号（FB+日期+流水）"),
        sa.Column(
            "category",
            sa.String(16),
            nullable=False,
            server_default="bug",
            comment="bug/suggestion/feature/other",
        ),
        sa.Column("title", sa.String(200), nullable=False, comment="标题"),
        # MySQL 不允许 TEXT 列带 DEFAULT，值由 ORM 侧提供
        sa.Column("content", sa.Text(), nullable=False, comment="详细说明"),
        sa.Column(
            "status",
            sa.String(16),
            nullable=False,
            server_default="open",
            comment="open/in_progress/resolved/closed/rejected/duplicate",
        ),
        sa.Column("severity", sa.String(8), nullable=False, server_default="", comment="p0/p1/p2/p3，空 = 未定级"),
        sa.Column("module_name", sa.String(64), nullable=False, server_default="", comment="所属模块 / 菜单"),
        sa.Column("page_path", sa.String(255), nullable=False, server_default="", comment="提交时所在页面路径"),
        sa.Column("page_url", sa.String(500), nullable=False, server_default="", comment="提交时完整 URL"),
        sa.Column("user_agent", sa.String(500), nullable=False, server_default="", comment="浏览器 UA"),
        sa.Column("client_ip", sa.String(64), nullable=False, server_default="", comment="客户端真实 IP"),
        sa.Column("app_version", sa.String(32), nullable=False, server_default="", comment="提交时的系统版本"),
        sa.Column("reporter_id", sa.BigInteger(), nullable=False, comment="提交人 id"),
        sa.Column("reporter_name", sa.String(64), nullable=False, server_default="", comment="提交人姓名"),
        sa.Column("reporter_dept", sa.String(128), nullable=False, server_default="", comment="提交人部门"),
        sa.Column("assignee_id", sa.BigInteger(), nullable=True, comment="处理人 id"),
        sa.Column("assignee_name", sa.String(64), nullable=False, server_default="", comment="处理人姓名"),
        sa.Column("duplicate_of", sa.String(32), nullable=False, server_default="", comment="重复指向的反馈单号"),
        sa.Column(
            "resolution",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="fixed/planned/wontfix/duplicate",
        ),
        sa.Column("tags", sa.String(255), nullable=False, server_default="", comment="标签（逗号分隔）"),
        sa.Column(
            "is_public",
            sa.Integer(),
            nullable=False,
            server_default="1",
            comment="1=全员可见 0=仅提交人与开发者",
        ),
        sa.Column("vote_count", sa.Integer(), nullable=False, server_default="0", comment="附议数"),
        sa.Column("reply_count", sa.Integer(), nullable=False, server_default="0", comment="公开回复数"),
        sa.Column("view_count", sa.Integer(), nullable=False, server_default="0", comment="查看次数"),
        sa.Column("first_read_at", sa.DateTime(), nullable=True, comment="首次被开发者阅读的时间"),
        sa.Column("first_read_by", sa.BigInteger(), nullable=True, comment="首次阅读的开发者 id"),
        sa.Column("first_reply_at", sa.DateTime(), nullable=True, comment="首次答复时间"),
        sa.Column("resolved_at", sa.DateTime(), nullable=True, comment="解决时间"),
        sa.Column("resolved_by", sa.BigInteger(), nullable=True, comment="解决人 id"),
        sa.Column("resolved_by_name", sa.String(64), nullable=False, server_default="", comment="解决人姓名"),
        sa.Column("closed_at", sa.DateTime(), nullable=True, comment="关闭时间"),
        sa.Column("last_activity_at", sa.DateTime(), nullable=True, comment="最近活跃时间（回复 / 流转）"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ux_fb_feedback_case_no", "fb_feedback", ["case_no"], unique=True)
    op.create_index("ix_fb_feedback_category", "fb_feedback", ["category"])
    op.create_index("ix_fb_feedback_status", "fb_feedback", ["status"])
    op.create_index("ix_fb_feedback_severity", "fb_feedback", ["severity"])
    op.create_index("ix_fb_feedback_reporter_id", "fb_feedback", ["reporter_id"])
    op.create_index("ix_fb_feedback_assignee_id", "fb_feedback", ["assignee_id"])
    op.create_index("ix_fb_feedback_last_activity_at", "fb_feedback", ["last_activity_at"])

    op.create_table(
        "fb_reply",
        sa.Column("feedback_id", sa.BigInteger(), nullable=False, comment="反馈单 id"),
        sa.Column(
            "kind",
            sa.String(16),
            nullable=False,
            server_default="comment",
            comment="comment/fix/plan/release/needmore/wontfix/duplicate/internal",
        ),
        sa.Column("content", sa.Text(), nullable=False, comment="回复正文"),
        sa.Column("author_id", sa.BigInteger(), nullable=False, comment="回复人 id"),
        sa.Column("author_name", sa.String(64), nullable=False, server_default="", comment="回复人姓名"),
        sa.Column("is_developer", sa.Integer(), nullable=False, server_default="0", comment="1=开发者回复"),
        sa.Column(
            "is_internal",
            sa.Integer(),
            nullable=False,
            server_default="0",
            comment="1=内部备注（仅开发者可见）",
        ),
        sa.Column("status_from", sa.String(16), nullable=False, server_default="", comment="状态变化（变更前）"),
        sa.Column("status_to", sa.String(16), nullable=False, server_default="", comment="状态变化（变更后）"),
        sa.Column("attachment_count", sa.Integer(), nullable=False, server_default="0", comment="随回复上传的截图数"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_fb_reply_feedback_id", "fb_reply", ["feedback_id"])
    op.create_index("ix_fb_reply_kind", "fb_reply", ["kind"])
    op.create_index("ix_fb_reply_author_id", "fb_reply", ["author_id"])

    op.create_table(
        "fb_attachment",
        sa.Column("storage_name", sa.String(64), nullable=False, comment="磁盘文件名（UUID.ext）"),
        sa.Column("file_name", sa.String(255), nullable=False, comment="原始文件名"),
        sa.Column(
            "content_type", sa.String(128), nullable=False, server_default="application/octet-stream", comment="MIME"
        ),
        sa.Column("size", sa.BigInteger(), nullable=False, server_default="0", comment="字节数"),
        sa.Column("uploader_id", sa.BigInteger(), nullable=False, comment="上传人 id"),
        sa.Column("feedback_id", sa.BigInteger(), nullable=True, comment="绑定的反馈单 id（未绑定为 None）"),
        sa.Column("reply_id", sa.BigInteger(), nullable=True, comment="绑定的回复 id（未绑定为 None）"),
        sa.Column("sort_no", sa.Integer(), nullable=False, server_default="0", comment="展示顺序"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ux_fb_attachment_storage_name", "fb_attachment", ["storage_name"], unique=True)
    op.create_index("ix_fb_attachment_uploader_id", "fb_attachment", ["uploader_id"])
    op.create_index("ix_fb_attachment_feedback_id", "fb_attachment", ["feedback_id"])
    op.create_index("ix_fb_attachment_reply_id", "fb_attachment", ["reply_id"])

    op.create_table(
        "fb_vote",
        sa.Column("feedback_id", sa.BigInteger(), nullable=False, comment="反馈单 id"),
        sa.Column("user_id", sa.BigInteger(), nullable=False, comment="附议人 id"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_fb_vote_target", "fb_vote", ["feedback_id", "user_id"])

    op.create_table(
        "fb_read",
        sa.Column("feedback_id", sa.BigInteger(), nullable=False, comment="反馈单 id"),
        sa.Column("user_id", sa.BigInteger(), nullable=False, comment="阅读人 id"),
        sa.Column("read_at", sa.DateTime(), nullable=False, comment="阅读时间"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_fb_read_target", "fb_read", ["feedback_id", "user_id"])


def downgrade() -> None:
    op.drop_table("fb_read")
    op.drop_table("fb_vote")
    op.drop_table("fb_attachment")
    op.drop_table("fb_reply")
    op.drop_table("fb_feedback")
