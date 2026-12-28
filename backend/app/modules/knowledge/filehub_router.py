"""文件管理中枢（0.100.0）：统一文件列表/总览/业务附件访问 + 统一 ACL 管理端点。

挂载前缀与知识库一致（`/api/v1/knowledge`，同前缀分文件），避免新建平行前缀造成「两套文件接口」。

- **统一文件列表** `GET /knowledge/filehub/items`：UNION 合并 `kb_document` 与 `sys_attachment`
  （排除 `domain='knowledge'` 的知识库物理附件，避免同一文件出现两次），权限条件在各自分支下推到 SQL，
  保证分页 total 与列表严格一致；每行带当前用户的细粒度 `caps`。
- **统一 ACL**（`/knowledge/acl`）：所有规则读写同一张 `kb_permission` 表，与文档详情授权、权限引擎共用
  同一份数据（不做双写同步）。规则管理需 `knowledge:acl:edit`（默认只给文件管理员角色与超管）。
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import and_, func, literal, or_, select, union_all
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.common import recycle
from app.common.audit import record as audit
from app.common.pagination import PAGE_MAX
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_any_perm, require_perm, user_perms
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.knowledge import acl as acl_mod
from app.modules.knowledge import hub_config
from app.modules.knowledge import service as svc
from app.modules.knowledge.models import (
    PERM_MANAGE,
    Document,
    Folder,
    Permission,
    ShareLink,
    Space,
)
from app.modules.knowledge.schemas import AclRuleIn

router = APIRouter(prefix="/knowledge", tags=["文件管理中枢"], route_class=EnvelopeRoute)

# 业务附件域 → 「可查看该域全部附件」的既有查看权限码；None = 只开放本人上传或显式 ACL 授权
ATTACHMENT_VIEW_PERMS: dict[str, tuple[str, str | None]] = {
    "contract": ("合同附件", "contract:list"),
    "partner": ("往来单位附件", "crm:customer:list"),
    "report": ("报告附件", "report:list"),
    "metrology": ("计量证书", "asset:calibration:list"),
    "oa": ("OA 附件", None),
    "feedback": ("反馈附件", "feedback:triage:edit"),
    "ai": ("AI 知识附件", "admin:ai:knowledge"),
}


def _attachment_base_caps(db: Session, current: User, row: att.Attachment) -> set[str]:
    perms = user_perms(current, db)
    _, view_perm = ATTACHMENT_VIEW_PERMS.get(row.domain, (row.domain, None))
    if (view_perm and view_perm in perms) or "super" in perms:
        return set(acl_mod.PRESET_ACTIONS["read"])
    if row.uploader_id == current.id:
        return set(acl_mod.PRESET_ACTIONS["read"])
    return set()


def _attachment_acl_pairs(db: Session, current: User, effect: str) -> dict[str, set[int]]:
    """当前用户在业务附件上命中的显式 Allow / Deny 规则（按 domain 分组 id 集）。"""
    now = datetime.now()
    # 复用 acl 模块的用户主体匹配
    from app.modules.knowledge.models import Permission as P

    ctx = acl_mod._user_ctx(db, current)
    out: dict[str, set[int]] = {}
    rows = db.scalars(select(P).where(P.deleted == 0, P.resource_type == "attachment", P.effect == effect)).all()
    for r in rows:
        if r.expire_at and r.expire_at < now:
            continue
        if not acl_mod._subject_match(r, ctx):
            continue
        if effect == "deny":
            # 拒绝下载/预览/浏览任意一个核心查看能力即不在列表里露出
            if not (acl_mod.row_actions(r) & {acl_mod.CAP_BROWSE, acl_mod.CAP_PREVIEW, acl_mod.CAP_DOWNLOAD}):
                continue
        else:
            if not (acl_mod.row_actions(r) & {acl_mod.CAP_BROWSE, acl_mod.CAP_PREVIEW, acl_mod.CAP_DOWNLOAD}):
                continue
        out.setdefault(r.resource_key or "", set()).add(int(r.resource_id))
    return out


def _attachment_branch(
    db: Session,
    current: User,
    *,
    q: str = "",
    domain: str = "",
    ext: str = "",
) -> object:
    perms = user_perms(current, db)
    allow_pairs = _attachment_acl_pairs(db, current, "allow")
    deny_pairs = _attachment_acl_pairs(db, current, "deny")

    conds = []
    if "super" in perms:
        conds.append(literal(True))
    else:
        own_or_domain = [att.Attachment.uploader_id == current.id]
        for d, (_, perm) in ATTACHMENT_VIEW_PERMS.items():
            if perm and perm in perms:
                own_or_domain.append(att.Attachment.domain == d)
        conds.append(or_(*own_or_domain))
    # 显式 ACL Allow 追加可见
    allow_conds = [
        and_(att.Attachment.domain == d, att.Attachment.id.in_(ids)) for d, ids in allow_pairs.items() if ids
    ]
    base_cond = or_(*conds, *allow_conds) if allow_conds else or_(*conds)
    # 显式 ACL Deny 一票否决（uploader 同样可被业务管控 Deny 下载；其自身 ACL 由引擎逐行精算兜底）
    deny_conds = [
        and_(att.Attachment.domain == d, att.Attachment.id.in_(ids)) for d, ids in deny_pairs.items() if ids
    ]
    where = [att.Attachment.deleted == 0, att.Attachment.domain != "knowledge", base_cond]
    if deny_conds:
        where.append(~or_(*deny_conds))
    if q:
        where.append(att.Attachment.file_name.like(f"%{q[:100]}%"))
    if domain:
        where.append(att.Attachment.domain == domain)
    if ext:
        where.append(att.Attachment.ext == ext.lower().lstrip("."))
    return (
        select(
            literal("attachment").label("kind"),
            att.Attachment.id.label("rid"),
            att.Attachment.domain.label("domain"),
            att.Attachment.file_name.label("title"),
            att.Attachment.ext.label("ext"),
            att.Attachment.size.label("size"),
            att.Attachment.uploader_id.label("owner_id"),
            att.Attachment.uploader_name.label("owner_name"),
            literal(None).label("space_id"),
            literal(None).label("folder_id"),
            att.Attachment.create_time.label("create_time"),
            att.Attachment.update_time.label("update_time"),
        )
        .where(*where)
        .subquery()
    )


def _kb_branch(
    db: Session,
    current: User,
    *,
    q: str = "",
    space_id: int | None = None,
    folder_id: int | None = None,
    ext: str = "",
) -> object:
    doc_where, _ = acl_mod.visible_doc_sql_where(db, current)
    where = [Document.deleted == 0, doc_where]
    if q:
        like = f"%{q[:100]}%"
        where.append(or_(Document.title.like(like), Document.tags.like(like), Document.code.like(like)))
    if space_id:
        where.append(Document.space_id == space_id)
    if folder_id:
        where.append(Document.folder_id == folder_id)
    if ext:
        where.append(Document.ext == ext.lower().lstrip("."))
    return (
        select(
            literal("kb").label("kind"),
            Document.id.label("rid"),
            literal("knowledge").label("domain"),
            Document.title.label("title"),
            Document.ext.label("ext"),
            Document.size.label("size"),
            Document.owner_id.label("owner_id"),
            Document.owner_name.label("owner_name"),
            Document.space_id.label("space_id"),
            Document.folder_id.label("folder_id"),
            Document.create_time.label("create_time"),
            Document.update_time.label("update_time"),
        )
        .where(*where)
        .subquery()
    )


def _union_table(
    db: Session,
    current: User,
    *,
    source: str = "all",
    q: str = "",
    domain: str = "",
    ext: str = "",
    space_id: int | None = None,
    folder_id: int | None = None,
) -> object:
    branches = []
    if source in ("all", "kb"):
        branches.append(
            _kb_branch(db, current, q=q, space_id=space_id, folder_id=folder_id, ext=ext)
        )
    if source in ("all", "attachment"):
        branches.append(_attachment_branch(db, current, q=q, domain=domain, ext=ext))
    if not branches:
        return None
    u = union_all(*branches).subquery() if len(branches) > 1 else branches[0]
    return u


def _enrich_item(db: Session, current: User, r: dict) -> dict | None:
    kind = r["kind"]
    base = {
        "kind": kind,
        "id": int(r["rid"]),
        "domain": r["domain"],
        "title": r["title"],
        "ext": r["ext"] or "",
        "size": int(r["size"] or 0),
        "ownerId": r["owner_id"],
        "ownerName": r["owner_name"] or "",
        "spaceId": r["space_id"],
        "folderId": r["folder_id"],
        "createTime": r["create_time"].strftime("%Y-%m-%d %H:%M:%S") if r["create_time"] else "",
        "updateTime": r["update_time"].strftime("%Y-%m-%d %H:%M:%S") if r["update_time"] else "",
    }
    if kind == "kb":
        doc = db.get(Document, int(r["rid"]))
        if not doc or doc.deleted:
            return None
        ev = acl_mod.evaluate_document(db, current, doc)
        if not (ev.caps & {acl_mod.CAP_BROWSE, acl_mod.CAP_PREVIEW, acl_mod.CAP_DOWNLOAD}):
            return None
        base.update(
            {
                "code": doc.code,
                "docStatus": doc.status,
                "currentVersion": doc.current_version,
                "perm": acl_mod.level_to_perm_name(ev.level),
                "permLevel": ev.level,
                "caps": sorted(ev.caps),
                "domainLabel": "文件中心",
            }
        )
        return base
    att_row = db.get(att.Attachment, (r["domain"], int(r["rid"])))
    if att_row is None or att_row.deleted:
        return None
    ev = acl_mod.evaluate_attachment(db, current, att_row, base_caps=_attachment_base_caps(db, current, att_row))
    if not (ev.caps & {acl_mod.CAP_BROWSE, acl_mod.CAP_PREVIEW, acl_mod.CAP_DOWNLOAD}):
        return None
    label = ATTACHMENT_VIEW_PERMS.get(att_row.domain, (att_row.domain, None))[0]
    base.update(
        {
            "code": "",
            "docStatus": "",
            "currentVersion": 0,
            "perm": acl_mod.level_to_perm_name(ev.level),
            "permLevel": ev.level,
            "caps": sorted(ev.caps),
            "domainLabel": label,
        }
    )
    return base


# ---------------- 文件中枢总览与统一列表（静态路径优先声明） ----------------


@router.get("/filehub/overview")
def filehub_overview(
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    """文件管理中枢总览（空间/文档/配额、存储目录与容量、权限与外链治理概况）。"""
    perms = user_perms(current, db)
    kb_where, _ = acl_mod.visible_doc_sql_where(db, current)
    my_doc_count, my_doc_size = db.execute(
        select(func.count(), func.coalesce(func.sum(Document.size), 0)).where(
            Document.deleted == 0, kb_where
        )
    ).one()
    space_cnt = len(svc.space_visible(db, current))

    root = att.current_storage_root(db)
    total_gb = free_gb = 0.0
    if hasattr(os, "statvfs") and root.exists():
        try:
            st = os.statvfs(str(root))
            total_gb = round(st.f_blocks * st.f_frsize / (1024 ** 3), 2)
            free_gb = round(st.f_bavail * st.f_frsize / (1024 ** 3), 2)
        except OSError:
            pass

    out = {
        "spaceCount": space_cnt,
        "visibleDocCount": int(my_doc_count or 0),
        "visibleDocSize": int(my_doc_size or 0),
        "personalQuotaMb": hub_config.personal_quota_mb(db) if hub_config.quota_enabled(db) else 0,
        "storage": {
            "mode": hub_config.storage_backend(db),
            "root": str(root),
            "totalGb": total_gb,
            "freeGb": free_gb,
        },
        "canManageAcl": "knowledge:acl:list" in perms or "super" in perms,
        "acl": None,
    }
    if out["canManageAcl"]:
        now = datetime.now()
        total_rules = int(
            db.scalar(
                select(func.count()).select_from(Permission).where(
                    Permission.deleted == 0, Permission.is_external == 0
                )
            )
            or 0
        )
        deny_rules = int(
            db.scalar(
                select(func.count()).select_from(Permission).where(
                    Permission.deleted == 0, Permission.is_external == 0, Permission.effect == "deny"
                )
            )
            or 0
        )
        expiring = int(
            db.scalar(
                select(func.count()).select_from(Permission).where(
                    Permission.deleted == 0,
                    Permission.expire_at.isnot(None),
                    Permission.expire_at > now,
                    Permission.expire_at <= now + timedelta(days=30),
                )
            )
            or 0
        )
        active_links = int(
            db.scalar(
                select(func.count()).select_from(ShareLink).where(
                    ShareLink.deleted == 0, ShareLink.status == "active"
                )
            )
            or 0
        )
        out["acl"] = {
            "ruleCount": total_rules,
            "denyCount": deny_rules,
            "expiringSoon": expiring,
            "activeLinks": active_links,
        }
    return out


@router.get("/filehub/counts")
def filehub_counts(
    source: str = Query("all", pattern="^(all|kb|attachment)$"),
    q: str = Query("", max_length=100),
    domain: str = Query("", max_length=32),
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    """统一文件列表页签计数（含 all，与列表查询条件一致）。"""
    out = {"all": 0, "kb": 0, "attachment": 0}
    for key in ("kb", "attachment"):
        u = _union_table(db, current, source=key, q=q, domain=domain)
        if u is None:
            continue
        n = int(db.scalar(select(func.count()).select_from(u)) or 0)
        out[key] = n
        out["all"] += n
    if source == "kb":
        out["attachment"] = 0
    elif source == "attachment":
        out["kb"] = 0
    return out


@router.get("/filehub/items")
def filehub_items(
    request: Request,
    source: str = Query("all", pattern="^(all|kb|attachment)$"),
    q: str = Query("", max_length=100),
    domain: str = Query("", max_length=32),
    ext: str = Query("", max_length=16),
    space_id: int | None = Query(None, alias="spaceId"),
    folder_id: int | None = Query(None, alias="folderId"),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    sort: str = Query("updateTime", pattern="^(updateTime|name|size)$"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    """统一文件检索：知识库文档 + 各业务域附件（UNION SQL 分页，逐行带细粒度 caps）。"""
    u = _union_table(
        db, current, source=source, q=q, domain=domain, ext=ext, space_id=space_id, folder_id=folder_id
    )
    if u is None:
        return {"items": [], "total": 0, "page": page, "size": size}
    total = int(db.scalar(select(func.count()).select_from(u)) or 0)
    col = {"updateTime": u.c.update_time, "name": u.c.title, "size": u.c.size}[sort]
    stmt = (
        select(u)
        .order_by(col.asc() if order == "asc" else col.desc(), u.c.rid.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    rows = db.execute(stmt).mappings().all()
    items = [x for r in rows if (x := _enrich_item(db, current, dict(r))) is not None]
    return {"items": items, "total": total, "page": page, "size": size}


def _load_biz_attachment(
    db: Session, current: User, domain: str, aid: int
) -> tuple[att.Attachment, acl_mod.Evaluation]:
    if domain == "knowledge":
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "知识库文件请走文档接口")
    row = db.get(att.Attachment, (domain, aid))
    if row is None or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文件不存在")
    # 父单据已软删时不允许通过文件中心下载
    if row.owner_id and _owner_deleted(db, row):
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "所属单据已删除")
    ev = acl_mod.evaluate_attachment(db, current, row, base_caps=_attachment_base_caps(db, current, row))
    return row, ev


def _owner_deleted(db: Session, row: att.Attachment) -> bool:
    from app.modules.contract.models import Contract
    from app.modules.crm.models import Customer
    from app.modules.feedback.models import Feedback
    from app.modules.oa.models import OaInstance
    from app.modules.report.models import Report

    model = {
        "contract": Contract,
        "customer": Customer,
        "report": Report,
        "oa_instance": OaInstance,
        "feedback": Feedback,
    }.get(row.owner_type)
    if model is None or not row.owner_id:
        return False
    parent = db.get(model, row.owner_id)
    return parent is None or bool(parent.deleted)


@router.get("/filehub/attachments/{domain}/{aid}/preview")
def preview_biz_attachment(
    domain: str,
    aid: int,
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    """业务附件在线预览原文件（统一入口鉴权 + 细粒度 preview 能力 + inline）。"""
    row, ev = _load_biz_attachment(db, current, domain, aid)
    if "preview" not in ev.caps and "download" not in ev.caps:
        raise BizException(R.KNOWLEDGE_PERMISSION_DENIED)
    if hub_config.audit_preview(db):
        audit(
            db,
            user_id=current.id,
            module="knowledge",
            action="filehub_attachment_preview",
            biz_type="sys_attachment",
            biz_id=row.id,
            detail={"domain": domain, "fileName": row.file_name},
        )
        db.commit()
    return att.file_response(row, inline=True)


@router.get("/filehub/attachments/{domain}/{aid}/download")
def download_biz_attachment(
    domain: str,
    aid: int,
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    """业务附件统一下载（校验 download 细粒度能力，防「只能预览不能下载」被绕过）。"""
    row, ev = _load_biz_attachment(db, current, domain, aid)
    if "download" not in ev.caps:
        raise BizException(R.KNOWLEDGE_PERMISSION_DENIED, "您只有预览权限，没有下载权限")
    if hub_config.audit_download(db):
        audit(
            db,
            user_id=current.id,
            module="knowledge",
            action="filehub_attachment_download",
            biz_type="sys_attachment",
            biz_id=row.id,
            detail={"domain": domain, "fileName": row.file_name},
        )
        db.commit()
    return att.file_response(row, inline=False)


# ---------------- ACL 目标解析与资源候选 ----------------


def _normalize_target(db: Session, rtype: str, rid: int, rkey: str) -> tuple[int, str, str]:
    """校验目标存在并返回 (rid, 规范 resource_key, 展示标签)。"""
    if rtype not in acl_mod.RESOURCE_TYPES:
        raise BizException(R.FILEHUB_ACL_INVALID, "不支持的资源类型")
    if rtype == "space":
        row = db.get(Space, rid)
        if not row or row.deleted:
            raise BizException(R.KNOWLEDGE_NOT_FOUND, "空间不存在")
        return row.id, "", row.name
    if rtype == "folder":
        row = db.get(Folder, rid)
        if not row or row.deleted:
            raise BizException(R.KNOWLEDGE_NOT_FOUND, "文件夹不存在")
        return row.id, "", row.name
    if rtype == "document":
        row = db.get(Document, rid)
        if not row or row.deleted:
            raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
        return row.id, "", row.title
    if rtype == "attachment":
        d = (rkey or "").strip()
        row = db.get(att.Attachment, (d, rid)) if d else None
        if row is None or row.deleted:
            raise BizException(R.KNOWLEDGE_NOT_FOUND, "业务附件不存在（请核对附件域与 ID）")
        return row.id, row.domain, f"{row.domain} · {row.file_name}"
    # path（NAS 路径预置）
    norm = acl_mod.normalize_acl_path(rkey)
    if not norm or len(norm) > 500 or ".." in norm.split("/"):
        raise BizException(R.FILEHUB_ACL_INVALID, "路径不能为空，且不能包含 '..'")
    return 0, norm, norm


def _load_target_label(db: Session, row: Permission) -> str:
    try:
        _, _, label = _normalize_target(
            db, row.resource_type, int(row.resource_id or 0), row.resource_key or ""
        )
        return label
    except BizException:
        return row.resource_key or f"{row.resource_type}#{row.resource_id}"


def _rule_out(db: Session, row: Permission) -> dict:
    data = svc.out_permission(row)
    now = datetime.now()
    data["targetLabel"] = _load_target_label(db, row)
    data["expired"] = bool(row.expire_at and row.expire_at < now)
    return data


def _validate_acl_fields(body: AclRuleIn) -> list[str]:
    unknown = [a for a in body.actions if a not in acl_mod.CAP_SET]
    if unknown:
        raise BizException(R.FILEHUB_ACL_INVALID, f"未知能力：{','.join(unknown)}")
    ordered = [c for c in acl_mod.CAPS if c in set(body.actions)]
    return ordered


@router.get("/acl/effective")
def acl_effective(
    resourceType: str = Query(..., pattern="^(space|folder|document|attachment|path)$"),
    resourceId: int = Query(0, ge=0),
    resourceKey: str = Query("", max_length=512),
    userId: int = Query(..., ge=1),
    current: User = Depends(
        require_any_perm("knowledge:acl:inspect", "knowledge:acl:edit", "knowledge:document:share")
    ),
    db: Session = Depends(get_db),
):
    """权限溯源：计算指定用户对目标资源的细粒度能力、档位与逐项来源解释。"""
    rid, rkey, label = _normalize_target(db, resourceType, resourceId, resourceKey)
    perms = user_perms(current, db)
    privileged = bool({"knowledge:acl:inspect", "knowledge:acl:edit", "super"} & perms)
    if not privileged:
        # 仅允许查看自己有管理权（manage）的知识库资源上的权限溯源，不能跨文档窥探
        if resourceType == "space":
            level = svc.perm_of_space(db, current, db.get(Space, rid))
        elif resourceType == "folder":
            level = svc.perm_of_folder(db, current, db.get(Folder, rid))
        elif resourceType == "document":
            level = svc.perm_of_document(db, current, db.get(Document, rid))
        else:
            raise BizException(R.KNOWLEDGE_PERMISSION_DENIED)
        if level < PERM_MANAGE:
            raise BizException(R.KNOWLEDGE_PERMISSION_DENIED)
    target_user = db.get(User, userId)
    if target_user is None or target_user.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "目标用户不存在")

    if resourceType == "space":
        space = db.get(Space, rid)
        ev = acl_mod.evaluate_space(db, target_user, space)
    elif resourceType == "folder":
        folder = db.get(Folder, rid)
        ev = acl_mod.evaluate_folder(db, target_user, folder)
    elif resourceType == "document":
        doc = db.get(Document, rid)
        ev = acl_mod.evaluate_document(db, target_user, doc)
    elif resourceType == "attachment":
        att_row = db.get(att.Attachment, (rkey, rid))
        ev = acl_mod.evaluate_attachment(
            db, target_user, att_row, base_caps=_attachment_base_caps(db, target_user, att_row)
        )
    else:
        ev = acl_mod.evaluate_path(db, target_user, rkey)

    return {
        "resourceType": resourceType,
        "resourceId": rid,
        "resourceKey": rkey,
        "targetLabel": label,
        "userId": target_user.id,
        "userName": target_user.name or target_user.username,
        "caps": sorted(ev.caps),
        "level": ev.level,
        "perm": acl_mod.level_to_perm_name(ev.level),
        "trace": ev.trace,
    }


@router.get("/acl/by-subject")
def acl_by_subject(
    subjectType: str = Query(..., pattern="^(user|role|dept)$"),
    subjectId: int = Query(..., ge=1),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(50, ge=1, le=200),
    current: User = Depends(require_perm("knowledge:acl:list")),
    db: Session = Depends(get_db),
):
    """反查某主体（用户/角色/部门）直接命中的所有 ACL 规则。"""
    stmt = select(Permission).where(
        Permission.deleted == 0,
        Permission.subject_type == subjectType,
        Permission.subject_id == subjectId,
    )
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(Permission.id.desc()).offset((page - 1) * size).limit(size)
    ).all()
    return {"items": [_rule_out(db, r) for r in rows], "total": total, "page": page, "size": size}


@router.get("/acl/counts")
def acl_counts(
    resourceType: str = Query("", max_length=16),
    current: User = Depends(require_perm("knowledge:acl:list")),
    db: Session = Depends(get_db),
):
    """ACL 状态页签计数（all / allow / deny）。"""
    base = [Permission.deleted == 0, Permission.is_external == 0]
    if resourceType:
        base.append(Permission.resource_type == resourceType)
    allow_n = int(
        db.scalar(
            select(func.count()).select_from(Permission).where(
                *base, Permission.effect != "deny"
            )
        )
        or 0
    )
    deny_n = int(
        db.scalar(
            select(func.count()).select_from(Permission).where(*base, Permission.effect == "deny")
        )
        or 0
    )
    return {"all": allow_n + deny_n, "allow": allow_n, "deny": deny_n}


@router.get("/acl")
def acl_list(
    resourceType: str = Query("", max_length=16),
    effect: str = Query("", pattern="^(|allow|deny)$"),
    q: str = Query("", max_length=64),
    onlyActive: int = Query(0, ge=0, le=1),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("knowledge:acl:list")),
    db: Session = Depends(get_db),
):
    """统一 ACL 规则分页列表（支持资源类型 / 允许拒绝 / 关键词过滤）。"""
    stmt = select(Permission).where(Permission.deleted == 0, Permission.is_external == 0)
    if resourceType:
        stmt = stmt.where(Permission.resource_type == resourceType)
    if effect:
        stmt = stmt.where(Permission.effect == effect)
    if onlyActive:
        stmt = stmt.where(or_(Permission.expire_at.is_(None), Permission.expire_at > datetime.now()))
    if q:
        like = f"%{q[:64]}%"
        stmt = stmt.where(
            or_(Permission.subject_name.like(like), Permission.resource_key.like(like))
        )
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(Permission.id.desc()).offset((page - 1) * size).limit(size)).all()
    items = [_rule_out(db, r) for r in rows]
    return {"items": items, "total": total, "page": page, "size": size}


@router.post("/acl", status_code=201)
def acl_create(
    body: AclRuleIn,
    current: User = Depends(require_perm("knowledge:acl:edit")),
    db: Session = Depends(get_db),
):
    rid, rkey, label = _normalize_target(db, body.resource_type, body.resource_id, body.resource_key)
    actions = _validate_acl_fields(body)
    dup = db.scalar(
        select(Permission).where(
            Permission.deleted == 0,
            Permission.resource_type == body.resource_type,
            Permission.resource_id == rid,
            Permission.resource_key == rkey,
            Permission.subject_type == body.subject_type,
            Permission.subject_id == body.subject_id,
            Permission.effect == body.effect,
        )
    )
    if dup:
        raise BizException(R.FILEHUB_ACL_DUPLICATE)
    row = Permission(
        resource_type=body.resource_type,
        resource_id=rid,
        resource_key=rkey,
        subject_type=body.subject_type,
        subject_id=body.subject_id,
        subject_name=(body.subject_name or "").strip(),
        perm=body.perm,
        effect=body.effect,
        actions=",".join(actions),
        propagate=1 if body.propagate else 0,
        is_external=0,
        expire_at=body.expire_at,
        create_by=current.id,
    )
    db.add(row)
    db.flush()
    acl_mod.invalidate_cache(db)
    audit(
        db, user_id=current.id, module="knowledge", action="acl_rule_create",
        biz_type="kb_permission", biz_id=row.id,
        detail={"target": label, "effect": row.effect, "subject": row.subject_name},
    )
    db.commit()
    return _rule_out(db, row)


def _load_acl_or_404(db: Session, aid: int) -> Permission:
    row = db.get(Permission, aid)
    if row is None or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "权限规则不存在")
    return row


@router.put("/acl/{aid}")
def acl_update(
    aid: int,
    body: AclRuleIn,
    current: User = Depends(require_perm("knowledge:acl:edit")),
    db: Session = Depends(get_db),
):
    row = _load_acl_or_404(db, aid)
    rid, rkey, label = _normalize_target(db, body.resource_type, body.resource_id, body.resource_key)
    actions = _validate_acl_fields(body)
    # 防止改完与另一条未删规则撞（同资源同主体同效果）
    dup = db.scalar(
        select(Permission).where(
            Permission.deleted == 0,
            Permission.id != row.id,
            Permission.resource_type == body.resource_type,
            Permission.resource_id == rid,
            Permission.resource_key == rkey,
            Permission.subject_type == body.subject_type,
            Permission.subject_id == body.subject_id,
            Permission.effect == body.effect,
        )
    )
    if dup:
        raise BizException(R.FILEHUB_ACL_DUPLICATE)
    row.resource_type = body.resource_type
    row.resource_id = rid
    row.resource_key = rkey
    row.subject_type = body.subject_type
    row.subject_id = body.subject_id
    row.subject_name = (body.subject_name or "").strip()
    row.perm = body.perm
    row.effect = body.effect
    row.actions = ",".join(actions)
    row.propagate = 1 if body.propagate else 0
    row.expire_at = body.expire_at
    acl_mod.invalidate_cache(db)
    audit(
        db, user_id=current.id, module="knowledge", action="acl_rule_update",
        biz_type="kb_permission", biz_id=row.id,
        detail={"target": label, "effect": row.effect},
    )
    db.commit()
    return _rule_out(db, row)


@router.delete("/acl/{aid}")
def acl_delete(
    aid: int,
    current: User = Depends(require_perm("knowledge:acl:edit")),
    db: Session = Depends(get_db),
):
    row = _load_acl_or_404(db, aid)
    recycle.soft_delete(db, Permission, row, user=current, module="knowledge", resource="Permission")
    acl_mod.invalidate_cache(db)
    audit(db, user_id=current.id, module="knowledge", action="acl_rule_delete", biz_type="kb_permission", biz_id=aid)
    db.commit()
    return None


@router.get("/filehub/lookup")
def filehub_lookup(
    type: str = Query(..., pattern="^(space|folder|document|attachment)$"),
    q: str = Query("", max_length=64),
    limit: int = Query(20, ge=1, le=100),
    current: User = Depends(require_any_perm("knowledge:acl:list", "knowledge:document:share")),
    db: Session = Depends(get_db),
):
    """ACL 资源候选：选空间 / 文件夹 / 知识文档 / 业务附件（attachment 返回 resourceKey=domain）。"""
    like = f"%{q[:64]}%"
    if type == "space":
        stmt = select(Space).where(Space.deleted == 0)
        if q:
            stmt = stmt.where(Space.name.like(like))
        rows = db.scalars(stmt.order_by(Space.id).limit(limit)).all()
        return {"items": [{"id": r.id, "resourceKey": "", "label": r.name, "sub": r.type} for r in rows]}
    if type == "folder":
        stmt = select(Folder).where(Folder.deleted == 0)
        if q:
            stmt = stmt.where(Folder.name.like(like))
        rows = db.scalars(stmt.order_by(Folder.id).limit(limit)).all()
        return {
            "items": [{"id": r.id, "resourceKey": "", "label": r.name, "sub": f"空间#{r.space_id}"} for r in rows]
        }
    if type == "document":
        stmt = select(Document).where(Document.deleted == 0)
        if q:
            stmt = stmt.where(Document.title.like(like))
        rows = db.scalars(stmt.order_by(Document.id.desc()).limit(limit)).all()
        return {
            "items": [{"id": r.id, "resourceKey": "", "label": r.title, "sub": r.code} for r in rows]
        }
    stmt = select(att.Attachment).where(att.Attachment.deleted == 0, att.Attachment.domain != "knowledge")
    if q:
        stmt = stmt.where(att.Attachment.file_name.like(like))
    rows = db.scalars(stmt.order_by(att.Attachment.id.desc()).limit(limit)).all()
    return {
        "items": [
            {"id": r.id, "resourceKey": r.domain, "label": r.file_name, "sub": r.domain} for r in rows
        ]
    }
