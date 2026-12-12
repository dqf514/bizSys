"""用户反馈与产品建议 BBS（B13）模型。

表前缀 `fb_`：

- `fb_feedback`    反馈单 —— 每条反馈生成一个 case（单号 `FB` + 日期 + 流水）
- `fb_reply`       处理轨迹 —— 答复 / 修复说明 / 排期 / 不予处理 / 内部备注（**接口层只追加**）
- `fb_attachment`  截图与附件 —— 可绑反馈单或某条回复
- `fb_vote`        「我也遇到」附议（每人每单一条有效行）
- `fb_read`        已读回执 —— **按人记录**，不是一个全局已读开关

五张表都继承 `BaseModel`（有 `deleted` 逻辑删除），删除动作走全站统一回收站
（`app/common/recycle.py::soft_delete`）。
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class Feedback(BaseModel):
    """反馈单 —— 用户提交的一条 bug / 建议 / 新功能需求。

    隐私口径：`is_public=0` 的反馈**仅提交人与开发者可见**（截图里常带业务数据，
    不应默认全员可见）；`is_public=1` 才是 BBS 式的全员可见。
    """

    __tablename__ = "fb_feedback"
    # 单号唯一索引显式命名以对齐迁移（`nl2b3c4d5e6_feedback_bbs.py`）。若用列上的
    # `unique=True, index=True`，SQLAlchemy 会生成 `ix_fb_feedback_case_no`，与库里
    # 的唯一索引同列同语义但不同名 —— 下次 autogenerate 会 DROP 再重建。
    __table_args__ = (Index("ux_fb_feedback_case_no", "case_no", unique=True),)

    case_no: Mapped[str] = mapped_column(String(32), comment="反馈单号（FB+日期+流水）")
    category: Mapped[str] = mapped_column(
        String(16), default="bug", index=True, comment="bug/suggestion/feature/other"
    )
    title: Mapped[str] = mapped_column(String(200), comment="标题")
    content: Mapped[str] = mapped_column(Text, default="", comment="详细说明")
    status: Mapped[str] = mapped_column(
        String(16),
        default="open",
        index=True,
        comment="open/in_progress/resolved/closed/rejected/duplicate",
    )
    severity: Mapped[str] = mapped_column(
        String(8), default="", index=True, comment="p0/p1/p2/p3，空 = 未定级"
    )
    module_name: Mapped[str] = mapped_column(String(64), default="", comment="所属模块 / 菜单")
    page_path: Mapped[str] = mapped_column(String(255), default="", comment="提交时所在页面路径")
    page_url: Mapped[str] = mapped_column(String(500), default="", comment="提交时完整 URL")
    user_agent: Mapped[str] = mapped_column(String(500), default="", comment="浏览器 UA")
    client_ip: Mapped[str] = mapped_column(String(64), default="", comment="客户端真实 IP")
    app_version: Mapped[str] = mapped_column(String(32), default="", comment="提交时的系统版本")
    reporter_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="提交人 id")
    reporter_name: Mapped[str] = mapped_column(String(64), default="", comment="提交人姓名")
    reporter_dept: Mapped[str] = mapped_column(String(128), default="", comment="提交人部门")
    assignee_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="处理人 id")
    assignee_name: Mapped[str] = mapped_column(String(64), default="", comment="处理人姓名")
    duplicate_of: Mapped[str] = mapped_column(String(32), default="", comment="重复指向的反馈单号")
    resolution: Mapped[str] = mapped_column(
        String(16), default="", comment="fixed/planned/wontfix/duplicate/answered，空 = 未结案"
    )
    tags: Mapped[str] = mapped_column(String(255), default="", comment="标签（逗号分隔）")
    is_public: Mapped[int] = mapped_column(Integer, default=1, comment="1=全员可见 0=仅提交人与开发者")
    vote_count: Mapped[int] = mapped_column(Integer, default=0, comment="附议数")
    reply_count: Mapped[int] = mapped_column(Integer, default=0, comment="公开回复数")
    view_count: Mapped[int] = mapped_column(Integer, default=0, comment="查看次数")
    first_read_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="首次被开发者阅读的时间"
    )
    first_read_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="首次阅读的开发者 id")
    first_reply_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="首次答复时间")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="解决时间")
    resolved_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="解决人 id")
    resolved_by_name: Mapped[str] = mapped_column(String(64), default="", comment="解决人姓名")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="关闭时间")
    last_activity_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True, comment="最近活跃时间（回复 / 流转）"
    )


class FeedbackReply(BaseModel):
    """处理轨迹 —— 一条答复 / 修复说明 / 排期 / 内部备注。

    **接口层只追加**（不提供修改），但表仍是 `BaseModel`：作者或开发者可以删掉
    自己写错的一条（进回收站），这与合规审计表的「物理不可删改」语义不同。
    """

    __tablename__ = "fb_reply"

    feedback_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="反馈单 id")
    kind: Mapped[str] = mapped_column(
        String(16),
        default="comment",
        index=True,
        comment="comment/fix/plan/release/needmore/wontfix/duplicate/internal",
    )
    content: Mapped[str] = mapped_column(Text, default="", comment="回复正文")
    author_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="回复人 id")
    author_name: Mapped[str] = mapped_column(String(64), default="", comment="回复人姓名")
    is_developer: Mapped[int] = mapped_column(Integer, default=0, comment="1=开发者回复 0=提交人/其他用户")
    is_internal: Mapped[int] = mapped_column(Integer, default=0, comment="1=内部备注（仅开发者可见）")
    status_from: Mapped[str] = mapped_column(String(16), default="", comment="本条引起的状态变化（变更前）")
    status_to: Mapped[str] = mapped_column(String(16), default="", comment="本条引起的状态变化（变更后）")
    attachment_count: Mapped[int] = mapped_column(Integer, default=0, comment="随回复上传的截图数")


class FeedbackAttachment(BaseModel):
    """截图与附件 —— 上传时先归属上传人，提交反馈 / 回复时绑定。

    只收图片（截图场景），类型与魔数校验复用 `oa/attachments.py` 的口径。
    """

    __tablename__ = "fb_attachment"
    __table_args__ = (Index("ux_fb_attachment_storage_name", "storage_name", unique=True),)

    storage_name: Mapped[str] = mapped_column(String(64), comment="磁盘文件名（UUID.ext）")
    file_name: Mapped[str] = mapped_column(String(255), comment="原始文件名")
    content_type: Mapped[str] = mapped_column(String(128), default="application/octet-stream")
    size: Mapped[int] = mapped_column(BigInteger, default=0, comment="字节数")
    uploader_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="上传人 id")
    feedback_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="绑定的反馈单 id（未绑定为 None）"
    )
    reply_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="绑定的回复 id（未绑定为 None）"
    )
    sort_no: Mapped[int] = mapped_column(Integer, default=0, comment="展示顺序")


class FeedbackVote(BaseModel):
    """「我也遇到」附议 —— 每人每单一条**有效**行（唯一性在 service 里判，不建唯一键）。

    不建 `(feedback_id, user_id, deleted)` 唯一键的原因：附议可以取消再附议，
    软删写 `deleted=1` 会让同一人的第二条软删行直接撞唯一键。
    """

    __tablename__ = "fb_vote"
    __table_args__ = (Index("ix_fb_vote_target", "feedback_id", "user_id"),)

    feedback_id: Mapped[int] = mapped_column(BigInteger, comment="反馈单 id")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="附议人 id")


class FeedbackRead(BaseModel):
    """已读回执 —— 开发者打开 case 即写一条；「未读」按人算，不是一个全局开关。"""

    __tablename__ = "fb_read"
    __table_args__ = (Index("ix_fb_read_target", "feedback_id", "user_id"),)

    feedback_id: Mapped[int] = mapped_column(BigInteger, comment="反馈单 id")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="阅读人 id")
    read_at: Mapped[datetime] = mapped_column(DateTime, comment="阅读时间")
