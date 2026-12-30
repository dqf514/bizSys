"""全站统一上传设置中心（0.58.0）。

把原来散落在各模块的「扩展名白名单 / 大小上限」收敛为**两层数据库配置**：

- **总设置** ``upload.global.allowed_ext`` / ``upload.global.max_mb``
- **分项设置** ``upload.<module>.allowed_ext`` / ``upload.<module>.max_mb``（不设置即继承总设置）

解析顺序（扩展名）::

    分项配置 → 总设置 → 域内默认(spec.default_ext) → 环境变量 UPLOAD_ALLOWED_EXT

解析顺序（大小）::

    分项配置 → 总设置 → 域内默认(spec.default_mb) → 环境变量 UPLOAD_MAX_MB

**域内天花板（``spec.ceiling``）是代码声明的安全/功能边界**，配置结果一律与之取交集：
中心设置只能收紧、不能放宽域内边界（report 永远只有 pdf/doc/docx；feedback 不收可执行；
头像只收图片……）。交集为空（配错）时回退到天花板本身，保证上传功能始终可用。
``spec.size_cap_mb`` 是域内产品硬上限（反馈 20MB / 头像 5MB / Logo 2MB / Favicon 1MB），
同样不可被中心配置突破。

环境变量只是**最终兜底**：数据库里什么都没配时，行为与改造前完全一致。

知识中心旧键 ``knowledge.upload.allowed_ext`` / ``knowledge.upload.max_mb`` 仍被尊重，
插入在「分项」与「总设置」之间（见 ``UploadModuleSpec.legacy_ext_key``），存量配置不失效。

新增上传功能时：在 ``MODULES`` 注册表加一条 spec（含天花板），上传端点改为
``resolve(db, "<module>")`` 取参即可，前端设置页自动出现该行。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import BizException

#: 大小配置的合法上限（MB）。数模文件默认 2048，UI 与校验统一封到 4096。
MAX_MB_BOUND = 4096

KEY_GLOBAL_EXT = "upload.global.allowed_ext"
KEY_GLOBAL_MB = "upload.global.max_mb"
KEY_MODULE_EXT = "upload.{module}.allowed_ext"
KEY_MODULE_MB = "upload.{module}.max_mb"


@dataclass(frozen=True)
class UploadModuleSpec:
    """一个上传功能的注册项。

    - ``ceiling``：域内天花板（安全/功能边界），与配置结果取交集；None = 不设限
    - ``default_ext`` / ``default_mb``：总设置也未配置时的域内默认（None → 走通用环境变量）
    - ``size_cap_mb``：域内产品硬上限，中心配置不可突破
    - ``legacy_ext_key`` / ``legacy_mb_key``：历史配置键（知识中心），优先于总设置被读取
    - ``label_key``：前端 i18n 键（``admin.uploadSettings.modules.<key>``）
    """

    key: str
    label_key: str
    ceiling: frozenset[str] | None = None
    default_ext: frozenset[str] | None = None
    default_mb: int | None = None
    size_cap_mb: int | None = None
    legacy_ext_key: str = ""
    legacy_mb_key: str = ""
    note_key: str = ""


def _fs(*items: str) -> frozenset[str]:
    return frozenset(items)


# ---------------- 注册表 ----------------
# 天花板常量与各领域适配层保持一致（tests/test_upload_settings.py 有同步断言，改一边必须改另一边）。

_FEEDBACK_CEILING = _fs(
    "jpg", "jpeg", "png", "gif", "webp", "bmp",
    "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md", "csv", "rtf",
    "html", "htm",  # 0.58.0：反馈截图源码/网页报告场景；下载制 + nosniff，不在 INLINE_TYPES，无内联 XSS
)
_KNOWLEDGE_CEILING = _fs(
    "pdf", "doc", "docx", "wps", "xls", "xlsx", "et", "ppt", "pptx", "dps",
    "txt", "md", "csv", "rtf",
    "jpg", "jpeg", "png", "gif", "bmp", "webp",
    "zip", "rar", "7z",
)
_AI_TEXT_IMAGE = _fs("pdf", "docx", "txt", "jpg", "jpeg", "png")  # services/ai.py TEXT_EXTS|IMAGE_EXTS

MODULES: dict[str, UploadModuleSpec] = {
    s.key: s
    for s in [
        UploadModuleSpec("contract", "admin.uploadSettings.modules.contract"),
        UploadModuleSpec("contract_ai", "admin.uploadSettings.modules.contract_ai",
                         ceiling=_AI_TEXT_IMAGE, note_key="admin.uploadSettings.noteSizeOnly"),
        UploadModuleSpec("crm", "admin.uploadSettings.modules.crm"),
        UploadModuleSpec("crm_import", "admin.uploadSettings.modules.crm_import",
                         ceiling=_fs("xlsx"), default_ext=_fs("xlsx")),
        UploadModuleSpec("oa", "admin.uploadSettings.modules.oa"),
        UploadModuleSpec("feedback", "admin.uploadSettings.modules.feedback",
                         ceiling=_FEEDBACK_CEILING, size_cap_mb=20),
        UploadModuleSpec("knowledge", "admin.uploadSettings.modules.knowledge",
                         ceiling=_KNOWLEDGE_CEILING, default_ext=_KNOWLEDGE_CEILING,
                         legacy_ext_key="knowledge.upload.allowed_ext",
                         legacy_mb_key="knowledge.upload.max_mb"),
        UploadModuleSpec("report", "admin.uploadSettings.modules.report",
                         ceiling=_fs("pdf", "doc", "docx")),
        UploadModuleSpec("portal", "admin.uploadSettings.modules.portal"),
        UploadModuleSpec("ai_knowledge", "admin.uploadSettings.modules.ai_knowledge"),
        UploadModuleSpec("finance_ocr", "admin.uploadSettings.modules.finance_ocr",
                         ceiling=_fs("pdf", "jpg", "jpeg", "png"),
                         note_key="admin.uploadSettings.noteSizeOnly"),
        UploadModuleSpec("metrology_cert", "admin.uploadSettings.modules.metrology_cert",
                         ceiling=_fs("pdf", "png", "jpg", "jpeg", "webp"), size_cap_mb=30,
                         default_ext=_fs("pdf", "png", "jpg", "jpeg", "webp")),
        UploadModuleSpec("digital_asset", "admin.uploadSettings.modules.digital_asset",
                         default_ext=frozenset(settings.digital_asset_ext_set),
                         default_mb=settings.digital_asset_max_mb),
        UploadModuleSpec("task_image", "admin.uploadSettings.modules.task_image",
                         ceiling=_fs("jpg", "jpeg", "png"),
                         note_key="admin.uploadSettings.noteSizeOnly"),
        UploadModuleSpec("task_ocr", "admin.uploadSettings.modules.task_ocr",
                         ceiling=_fs("jpg", "jpeg", "png"),
                         note_key="admin.uploadSettings.noteSizeOnly"),
        UploadModuleSpec("avatar", "admin.uploadSettings.modules.avatar",
                         ceiling=_fs("jpg", "jpeg", "png", "webp"), size_cap_mb=5,
                         default_ext=_fs("jpg", "jpeg", "png", "webp")),
        UploadModuleSpec("logo", "admin.uploadSettings.modules.logo",
                         ceiling=_fs("png", "jpg", "jpeg", "svg", "webp"), size_cap_mb=2,
                         default_ext=_fs("png", "jpg", "jpeg", "svg", "webp")),
        UploadModuleSpec("favicon", "admin.uploadSettings.modules.favicon",
                         ceiling=_fs("ico", "png"), size_cap_mb=1,
                         default_ext=_fs("ico", "png")),
        UploadModuleSpec("supplier_cert", "admin.uploadSettings.modules.supplier_cert",
                         ceiling=_fs("pdf", "jpg", "jpeg", "png", "webp", "zip", "doc", "docx"), size_cap_mb=50,
                         default_ext=_fs("pdf", "jpg", "jpeg", "png", "webp", "zip", "doc", "docx")),
        UploadModuleSpec("project_review", "admin.uploadSettings.modules.project_review",
                         ceiling=_fs("pdf", "jpg", "jpeg", "png", "webp", "bmp", "zip",
                                     "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt"),
                         size_cap_mb=50,
                         default_ext=_fs("pdf", "jpg", "jpeg", "png", "webp", "bmp", "zip",
                                         "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt")),
    ]
}

#: 设置页展示顺序（注册表插入顺序即此顺序）
MODULE_ORDER: list[str] = list(MODULES.keys())


@dataclass(frozen=True)
class UploadPolicy:
    """解析后的生效策略。"""

    allowed_ext: frozenset[str]
    max_mb: int
    source: str  # module | global | default | env —— 生效扩展名来自哪一层

    @property
    def accept(self) -> str:
        return ",".join(f".{e}" for e in sorted(self.allowed_ext))


# ---------------- 工具 ----------------


def _parse_exts(raw: str) -> frozenset[str]:
    return frozenset(e.strip().lower().lstrip(".") for e in (raw or "").split(",") if e.strip())


def _sanitize_exts(items: list[str] | None) -> list[str] | None:
    """清洗写入值：小写、去点、去空、去重（保持顺序）。None 原样返回（= 不改）。"""
    if items is None:
        return None
    seen: dict[str, None] = {}
    for e in items:
        e = (e or "").strip().lower().lstrip(".")
        if e and len(e) <= 16:
            seen.setdefault(e)
    return list(seen.keys())


def _clamp_mb(val: int, spec: UploadModuleSpec | None) -> int:
    val = max(1, min(int(val), MAX_MB_BOUND))
    if spec is not None and spec.size_cap_mb:
        val = min(val, spec.size_cap_mb)
    return val


def _get(db: Session, key: str) -> str:
    from app.modules.settings.service import get_value  # 延迟导入避免环

    return (get_value(db, key, "") or "").strip()


def _layers(spec: UploadModuleSpec) -> list[tuple[str, str]]:
    """配置层（扩展名）：[(键, 来源标记), …]，按优先级排列。"""
    out = [(KEY_MODULE_EXT.format(module=spec.key), "module")]
    if spec.legacy_ext_key:
        out.append((spec.legacy_ext_key, "module"))
    out.append((KEY_GLOBAL_EXT, "global"))
    return out


def _layers_mb(spec: UploadModuleSpec) -> list[tuple[str, str]]:
    out = [(KEY_MODULE_MB.format(module=spec.key), "module")]
    if spec.legacy_mb_key:
        out.append((spec.legacy_mb_key, "module"))
    out.append((KEY_GLOBAL_MB, "global"))
    return out


# ---------------- 解析 ----------------


def resolve(db: Session, module: str) -> UploadPolicy:
    """解析模块的生效上传策略（分项 → 总设置 → 域内默认 → 环境变量；天花板交集）。"""
    from app.core import response as R

    spec = MODULES.get(module)
    if spec is None:
        raise BizException(R.GENERIC_PARAM, f"未知的上传模块：{module}")

    # ---- 扩展名 ----
    allowed: frozenset[str] | None = None
    source = "env"
    for key, src in _layers(spec):
        exts = _parse_exts(_get(db, key))
        if not exts:
            continue
        if spec.ceiling is not None:
            inter = exts & spec.ceiling
            if not inter:
                continue  # 该层与天花板无交集 → 视为未配置，继续往下找
            allowed, source = inter, src
        else:
            allowed, source = exts, src
        break
    if allowed is None:
        if spec.default_ext is not None:
            allowed = spec.default_ext
            source = "default"
        else:
            allowed = _parse_exts(settings.upload_allowed_ext)
            source = "env"
        if spec.ceiling is not None:
            inter = allowed & spec.ceiling
            allowed = inter if inter else spec.ceiling

    # ---- 大小 ----
    max_mb: int | None = None
    for key, _src in _layers_mb(spec):
        raw = _get(db, key)
        if not raw:
            continue
        try:
            val = int(raw)
        except (TypeError, ValueError):
            continue
        if val > 0:
            max_mb = val
            break
    if max_mb is None:
        max_mb = spec.default_mb if spec.default_mb else settings.upload_max_mb
    max_mb = _clamp_mb(max_mb, spec)

    return UploadPolicy(allowed_ext=allowed, max_mb=max_mb, source=source)


def policy_out(db: Session, module: str) -> dict[str, Any]:
    """给前端的策略出参（含天花板与来源，设置页与上传组件共用）。"""
    spec = MODULES.get(module)
    if spec is None:
        from app.core import response as R

        raise BizException(R.GENERIC_PARAM, f"未知的上传模块：{module}")
    p = resolve(db, module)
    return {
        "module": module,
        "labelKey": spec.label_key,
        "noteKey": spec.note_key,
        "allowedExt": sorted(p.allowed_ext),
        "maxMb": p.max_mb,
        "accept": p.accept,
        "source": p.source,
        "ceiling": sorted(spec.ceiling) if spec.ceiling else None,
        "sizeCapMb": spec.size_cap_mb,
    }


def modules_out(db: Session) -> list[dict[str, Any]]:
    """设置页「分项设置」表数据（含当前覆盖值，供编辑对话框回填）。"""
    out = []
    for key in MODULE_ORDER:
        row = policy_out(db, key)
        ext_raw = _get(db, KEY_MODULE_EXT.format(module=key))
        mb_raw = _get(db, KEY_MODULE_MB.format(module=key))
        row["overrideExt"] = sorted(_parse_exts(ext_raw)) or None
        try:
            row["overrideMb"] = int(mb_raw) if mb_raw else None
        except (TypeError, ValueError):
            row["overrideMb"] = None
        row["overridden"] = bool(ext_raw or mb_raw)
        out.append(row)
    return out


def global_out(db: Session) -> dict[str, Any]:
    """设置页「总设置」数据：配置值（可能为空 = 继承环境变量）+ 生效值。"""
    ext_raw = _get(db, KEY_GLOBAL_EXT)
    mb_raw = _get(db, KEY_GLOBAL_MB)
    try:
        mb_val = int(mb_raw) if mb_raw else None
    except (TypeError, ValueError):
        mb_val = None
    env_exts = sorted(_parse_exts(settings.upload_allowed_ext))
    return {
        "configuredExt": sorted(_parse_exts(ext_raw)) or None,
        "configuredMb": mb_val,
        "envExt": env_exts,
        "envMb": settings.upload_max_mb,
    }


# ---------------- 写入（带校验） ----------------


def set_global(db: Session, allowed_ext: list[str] | None, max_mb: int | None,
               user_id: int | None = None) -> None:
    """写总设置。``allowed_ext=None`` 不改；``[]`` 清空（回落环境变量）。``max_mb`` 同理。"""
    from app.modules.settings.service import set_value

    if allowed_ext is not None:
        cleaned = _sanitize_exts(allowed_ext)
        if cleaned is None and allowed_ext:
            from app.core import response as R

            raise BizException(R.GENERIC_PARAM, "扩展名列表不合法（需 1-16 位字母数字）")
        set_value(db, KEY_GLOBAL_EXT, ",".join(cleaned or []), user_id, "全站上传总设置：允许格式")
    if max_mb is not None:
        if max_mb < 0 or max_mb > MAX_MB_BOUND:
            from app.core import response as R

            raise BizException(R.GENERIC_PARAM, f"大小上限须在 0-{MAX_MB_BOUND} MB 之间（0 = 清除，回落环境变量）")
        set_value(db, KEY_GLOBAL_MB, str(int(max_mb)) if max_mb > 0 else "", user_id,
                  "全站上传总设置：大小上限(MB)")


def set_override(db: Session, module: str, allowed_ext: list[str] | None, max_mb: int | None,
                 user_id: int | None = None) -> None:
    """写分项设置。字段 ``None`` = 不改；``[]`` / ``0`` = 清除该项（继承总设置）。

    有天花板的模块：覆盖列表必须是天花板的子集，否则拒绝（写入时就拦住配错）。
    """
    from app.core import response as R
    from app.modules.settings.service import set_value

    spec = MODULES.get(module)
    if spec is None:
        raise BizException(R.GENERIC_PARAM, f"未知的上传模块：{module}")

    if allowed_ext is not None:
        cleaned = _sanitize_exts(allowed_ext)
        if cleaned is None and allowed_ext:
            raise BizException(R.GENERIC_PARAM, "扩展名列表不合法（需 1-16 位字母数字）")
        if cleaned and spec.ceiling is not None:
            outside = sorted(set(cleaned) - set(spec.ceiling))
            if outside:
                raise BizException(
                    R.GENERIC_PARAM,
                    f"以下格式超出该模块的域内上限（{'、'.join(sorted(spec.ceiling))}）：{'、'.join(outside)}",
                )
        set_value(db, KEY_MODULE_EXT.format(module=module), ",".join(cleaned or []),
                  user_id, f"上传分项设置[{module}]：允许格式")
    if max_mb is not None:
        if max_mb < 0 or max_mb > MAX_MB_BOUND:
            raise BizException(R.GENERIC_PARAM, f"大小上限须在 1-{MAX_MB_BOUND} MB 之间（0 = 继承）")
        if max_mb > 0 and spec.size_cap_mb and max_mb > spec.size_cap_mb:
            raise BizException(R.GENERIC_PARAM, f"该模块域内硬上限 {spec.size_cap_mb} MB，不能配置更大")
        set_value(db, KEY_MODULE_MB.format(module=module), str(int(max_mb)) if max_mb > 0 else "",
                  user_id, f"上传分项设置[{module}]：大小上限(MB)")


def clear_override(db: Session, module: str, user_id: int | None = None) -> None:
    """清除分项设置（继承总设置）。"""
    from app.core import response as R
    from app.modules.settings.service import set_value

    if module not in MODULES:
        raise BizException(R.GENERIC_PARAM, f"未知的上传模块：{module}")
    set_value(db, KEY_MODULE_EXT.format(module=module), "", user_id, f"清除上传分项设置[{module}]")
    set_value(db, KEY_MODULE_MB.format(module=module), "", user_id, f"清除上传分项设置[{module}]")


__all__ = [
    "MAX_MB_BOUND",
    "MODULES",
    "MODULE_ORDER",
    "UploadModuleSpec",
    "UploadPolicy",
    "clear_override",
    "global_out",
    "modules_out",
    "policy_out",
    "resolve",
    "set_global",
    "set_override",
]