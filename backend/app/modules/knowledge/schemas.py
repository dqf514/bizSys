"""知识库与文档中心入参（camelCase 别名）。"""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from app.core.schemas import CamelModel, OptionalDatetime


class CategoryIn(CamelModel):
    """文档分类（多级树）。"""

    name: str = Field(min_length=1, max_length=128)
    code: str = Field(default="", max_length=64)
    parent_id: int | None = None
    sort: int = 0
    description: str = Field(default="", max_length=500)
    status: str = "enabled"


class SpaceIn(CamelModel):
    """空间（个人 / 共享）。"""

    name: str = Field(min_length=1, max_length=128)
    type: str = "personal"
    owner_id: int | None = None
    dept_id: int | None = None
    description: str = Field(default="", max_length=500)
    status: str = "enabled"
    pinned: int = 0


class FolderIn(CamelModel):
    """文件夹。"""

    name: str = Field(min_length=1, max_length=128)
    space_id: int = Field(ge=1)
    category_id: int | None = None
    parent_id: int | None = None
    description: str = Field(default="", max_length=500)
    status: str = "enabled"
    inherit_perm: int | None = Field(default=None, ge=0, le=1)


class DocumentIn(CamelModel):
    """文档元信息。"""

    title: str = Field(min_length=1, max_length=255)
    space_id: int = Field(ge=1)
    folder_id: int | None = None
    category_id: int | None = None
    doc_type: str = "document"
    tags: str = Field(default="", max_length=255)
    summary: str = Field(default="", max_length=1000)
    status: str = "published"
    expired_at: datetime | None = None


class PermissionIn(CamelModel):
    """授权条目。"""

    subject_type: str = Field(default="user")
    subject_id: int | None = None
    subject_name: str = Field(default="", max_length=64)
    perm: str = Field(default="read")
    is_external: int = 0
    expire_at: OptionalDatetime = None
    effect: str = Field(default="allow", pattern="^(allow|deny)$")
    actions: list[str] = Field(default_factory=list)
    propagate: int = Field(default=1, ge=0, le=1)


class ShareLinkIn(CamelModel):
    """外部分享链接。"""

    resource_type: str = Field(default="folder")
    resource_id: int = Field(ge=1)
    perm: str | None = Field(default=None)
    require_phone: int = 1
    expire_days: int | None = Field(default=None, ge=0, le=3650)
    max_upload: int = Field(default=0, ge=0)
    remark: str = Field(default="", max_length=500)


class KnowledgeSettingIn(CamelModel):
    """文件管理设置（上传/存储、权限策略、配额、审计）。扩展字段可选，未传 = 不动。"""

    allowed_ext: list[str] = Field(default_factory=list)
    max_mb: int = Field(default=100, ge=1, le=2048)
    preview_max_chars: int = Field(default=20000, ge=1000, le=200000)
    storage_backend: str | None = Field(default=None, pattern="^(local|nas)$")
    storage_root: str | None = Field(default=None, max_length=255)
    shared_default_read: bool | None = None
    allow_external_link: bool | None = None
    allow_self_acl: bool | None = None
    link_default_expire_days: int | None = Field(default=None, ge=0, le=3650)
    link_default_perm: str | None = Field(default=None, pattern="^(read|upload|edit)$")
    quota_enabled: bool | None = None
    personal_quota_mb: int | None = Field(default=None, ge=1, le=1048576)
    audit_download: bool | None = None
    audit_preview: bool | None = None


class AclRuleIn(CamelModel):
    """统一 ACL 授权规则（应用于空间/文件夹/文档/业务附件/NAS 路径）。"""

    resource_type: str = Field(..., pattern="^(space|folder|document|attachment|path)$")
    resource_id: int = Field(default=0, ge=0)
    resource_key: str = Field(default="", max_length=512)
    subject_type: str = Field(default="user", pattern="^(user|role|dept)$")
    subject_id: int = Field(..., ge=1)
    subject_name: str = Field(default="", max_length=64)
    effect: str = Field(default="allow", pattern="^(allow|deny)$")
    perm: str = Field(default="read", pattern="^(read|edit|manage)$")
    actions: list[str] = Field(default_factory=list)
    propagate: int = Field(default=1, ge=0, le=1)
    expire_at: OptionalDatetime = None
