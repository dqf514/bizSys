"""文件管理（企业文件与数字资产中枢）设置读取层。

配置统一落 `sys_config`（写入口为 `PUT /knowledge/settings` 经 `settings.service.set_value`，
写入即调用 `invalidate_switch` 失效多 worker 缓存），本模块只做类型化只读解析。

设计原则：**所有配置项都在业务逻辑里真实生效**，不做只摆设的开关；
默认值与改造前行为逐字节一致（零配置 = 不改变存量行为）。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.common import attachments as att
from app.modules.settings import service as settings_svc

# 存储后端与目录（为 NAS 挂载预留：把 NAS 挂载到目录后把 storage_root 指过去即写 NAS）
CFG_STORAGE_BACKEND = "filehub.storage_backend"
CFG_STORAGE_ROOT = "filehub.storage_root"

# 权限与共享策略
CFG_SHARED_DEFAULT_READ = "filehub.shared_default_read"
CFG_ALLOW_EXTERNAL_LINK = "filehub.allow_external_link"
CFG_ALLOW_SELF_ACL = "filehub.allow_self_acl"
CFG_LINK_DEFAULT_DAYS = "filehub.link_default_expire_days"
CFG_LINK_DEFAULT_PERM = "filehub.link_default_perm"

# 配额
CFG_QUOTA_ENABLED = "filehub.quota_enabled"
CFG_PERSONAL_QUOTA_MB = "filehub.personal_quota_mb"

# 审计策略
CFG_AUDIT_DOWNLOAD = "filehub.audit_download"
CFG_AUDIT_PREVIEW = "filehub.audit_preview"

STORAGE_BACKENDS = ("local", "nas")
LINK_PERMS = ("read", "upload", "edit")


def storage_backend(db: Session) -> str:
    v = (settings_svc.text(db, CFG_STORAGE_BACKEND, "local") or "local").strip().lower()
    return v if v in STORAGE_BACKENDS else "local"


def storage_root(db: Session) -> str:
    return (settings_svc.text(db, CFG_STORAGE_ROOT, "") or "").strip()


def shared_default_read(db: Session) -> bool:
    return settings_svc.flag(db, CFG_SHARED_DEFAULT_READ, True)


def allow_external_link(db: Session) -> bool:
    return settings_svc.flag(db, CFG_ALLOW_EXTERNAL_LINK, True)


def allow_self_acl(db: Session) -> bool:
    return settings_svc.flag(db, CFG_ALLOW_SELF_ACL, True)


def link_default_expire_days(db: Session) -> int:
    n = int(settings_svc.number(db, CFG_LINK_DEFAULT_DAYS, 7) or 0)
    return max(0, min(3650, n))


def link_default_perm(db: Session) -> str:
    v = (settings_svc.text(db, CFG_LINK_DEFAULT_PERM, "read") or "read").strip()
    return v if v in LINK_PERMS else "read"


def quota_enabled(db: Session) -> bool:
    return settings_svc.flag(db, CFG_QUOTA_ENABLED, False)


def personal_quota_mb(db: Session) -> int:
    n = int(settings_svc.number(db, CFG_PERSONAL_QUOTA_MB, 10240) or 10240)
    return max(1, min(1048576, n))


def audit_download(db: Session) -> bool:
    return settings_svc.flag(db, CFG_AUDIT_DOWNLOAD, True)


def audit_preview(db: Session) -> bool:
    return settings_svc.flag(db, CFG_AUDIT_PREVIEW, False)


def settings_dict(db: Session) -> dict:
    """`GET /knowledge/settings` 的完整扩展出参（保留原有键不删减）。"""
    from app.modules.knowledge import service as svc

    return {
        "allowedExt": svc.allowed_ext(db),
        "maxMb": svc.max_mb(db),
        "previewMaxChars": svc.preview_max_chars(db),
        "defaultAllowedExt": svc.DEFAULT_ALLOWED_EXT,
        "storageBackend": storage_backend(db),
        "storageRoot": storage_root(db),
        "effectiveStorageRoot": str(att.current_storage_root(db)),
        "sharedDefaultRead": shared_default_read(db),
        "allowExternalLink": allow_external_link(db),
        "allowSelfAcl": allow_self_acl(db),
        "linkDefaultExpireDays": link_default_expire_days(db),
        "linkDefaultPerm": link_default_perm(db),
        "quotaEnabled": quota_enabled(db),
        "personalQuotaMb": personal_quota_mb(db),
        "auditDownload": audit_download(db),
        "auditPreview": audit_preview(db),
    }
