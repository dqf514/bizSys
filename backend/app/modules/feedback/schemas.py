"""用户反馈与产品建议 BBS（B13）入参模型。

入参一律 `CamelModel`（camelCase 别名 + `populate_by_name`）；出参由 router 手工构造。
**状态不在入参里** —— 状态只能经状态机流转（`service.TRANSITIONS`），避免前端绕过。
"""

from pydantic import Field, field_validator

from app.core.schemas import CamelModel
from app.modules.feedback import service as svc

CATEGORY_RE = "^(" + "|".join(svc.CATEGORIES) + ")$"
#: 优先级允许空串 = **取消定级**（`triage` 用 `UNSET` 区分「没传」与「显式清空」）
SEVERITY_RE = "^(" + "|".join(svc.SEVERITIES) + "|)$"
STATUS_RE = "^(" + "|".join(svc.STATUSES) + ")$"
REPLY_KIND_RE = "^(" + "|".join(svc.REPLY_KINDS) + ")$"


class FeedbackIn(CamelModel):
    """提交反馈。"""

    category: str = Field(default="bug", pattern=CATEGORY_RE)
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(default="", max_length=20000)
    module_name: str = Field(default="", max_length=64)
    page_path: str = Field(default="", max_length=255)
    page_url: str = Field(default="", max_length=500)
    user_agent: str = Field(default="", max_length=500)
    is_public: bool = True
    attachment_ids: list[int] = Field(default_factory=list)

    @field_validator("title", "content", "module_name", "page_path", "page_url", "user_agent")
    @classmethod
    def _strip(cls, v: str) -> str:
        return (v or "").strip()


class FeedbackUpdateIn(CamelModel):
    """编辑反馈（仅提交人、仅未结案）。"""

    category: str | None = Field(default=None, pattern=CATEGORY_RE)
    title: str | None = Field(default=None, max_length=200)
    content: str | None = Field(default=None, max_length=20000)
    is_public: bool | None = None
    attachment_ids: list[int] | None = None


class TriageIn(CamelModel):
    """开发者定级 / 流转 / 指派。字段都可空 —— 只提交要改的那几项。"""

    severity: str | None = Field(default=None, pattern=SEVERITY_RE)
    status: str | None = Field(default=None, pattern=STATUS_RE)
    assignee_id: int | None = None
    duplicate_of: str = Field(default="", max_length=32)
    tags: str = Field(default="", max_length=255)
    comment: str = Field(default="", max_length=5000)


class FeedbackConfirmIn(CamelModel):
    """提交人确认已解决（resolved → closed），可附验证说明。"""

    content: str = Field(default="", max_length=2000)


class FeedbackReopenIn(CamelModel):
    """提交人复议重开（resolved / closed → open），必须填写复议说明。"""

    content: str = Field(min_length=1, max_length=5000)

    @field_validator("content")
    @classmethod
    def _strip(cls, v: str) -> str:
        return (v or "").strip()


class ReplyIn(CamelModel):
    """回复 / 修复说明 / 排期 / 内部备注。"""

    kind: str = Field(default="comment", pattern=REPLY_KIND_RE)
    content: str = Field(min_length=1, max_length=20000)
    attachment_ids: list[int] = Field(default_factory=list)
    #: 回复的同时把状态推到某处（留空 = 按 `service.KIND_NEXT_STATUS` 推导；`none` = 不流转）
    next_status: str = Field(default="", max_length=16)

    @field_validator("content")
    @classmethod
    def _strip(cls, v: str) -> str:
        return (v or "").strip()
