"""知识库与文档中心路由 `/api/v1/knowledge`。

内部端点（需登录）：
- 分类树：`GET/POST/PUT/DELETE /knowledge/categories`
- 空间：`GET/POST/PUT/DELETE /knowledge/spaces`
- 文件夹：`GET/POST/PUT/DELETE /knowledge/folders`
- 文档：列表 / 详情 / 单个与批量上传 / 元信息 / 新版本 / 版本历史 / 回滚 / 预览 / 下载
- 授权：`GET/PUT /knowledge/documents/{id}/permissions`、`DELETE /knowledge/permissions/{id}`
- 分享链接：`GET/POST /knowledge/links`、`DELETE /knowledge/links/{id}`
- 设置：`GET/PUT /knowledge/settings`

外部分享端点（**无需登录**，凭手机号 + 短信验证码）：
- `GET  /knowledge/public/links/{token}` 链接信息
- `POST /knowledge/public/links/{token}/code`   发送验证码
- `POST /knowledge/public/links/{token}/verify` 校验验证码 → 访问令牌
- `GET  /knowledge/public/links/{token}/documents` 文档清单
- `GET  /knowledge/public/links/{token}/raw/{docId}` 文件下载
- `POST /knowledge/public/links/{token}/upload`   上传（perm=upload/edit）
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.common import recycle
from app.common.audit import record as audit
from app.common.pagination import PAGE_MAX, PageParams
from app.core import ratelimit
from app.core import response as R
from app.core.client_ip import client_ip
from app.core.db import get_db
from app.core.deps import SUPER_ROLE, get_current_user, require_any_perm, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.core.upload import read_upload_limited
from app.modules.auth.models import User
from app.modules.knowledge import acl as acl_mod
from app.modules.knowledge import hub_config
from app.modules.knowledge import service as svc
from app.modules.knowledge.models import (
    Category,
    Document,
    Folder,
    Permission,
    ShareLink,
    Space,
    Version,
)
from app.modules.knowledge.schemas import (
    CategoryIn,
    DocumentIn,
    FolderIn,
    KnowledgeSettingIn,
    PermissionIn,
    ShareLinkIn,
    SpaceIn,
)

router = APIRouter(prefix="/knowledge", tags=["知识与文档"], route_class=EnvelopeRoute)


def _read_upload(db: Session, file: UploadFile) -> bytes:
    """分块读取上传内容（64KB 一块，累计超限立即中断）。

    知识库的大小上限来自系统管理区设置（`knowledge.max_mb`），不是全局
    `settings.upload_max_mb`，所以这里按域内配置取值。旧实现是 `file.file.read()`
    —— 先把整份（上限 50MB）读进内存再校验，批量上传时还会**同时持有多份**。
    """
    limit_mb = svc.max_mb(db)
    return read_upload_limited(
        file,
        limit_mb * 1024 * 1024,
        code=R.KNOWLEDGE_FILE_TOO_LARGE,
        message=f"文件超过大小上限 {limit_mb}MB",
    )


# ---------------- 分类 ----------------


@router.get("/categories")
def list_categories(
    current: User = Depends(require_any_perm("knowledge:document:list", "knowledge:category:list")),
    db: Session = Depends(get_db),
):
    """文档分类树（多级可定义）—— 文档中心左栏「分类」页签与管理抽屉共用。"""
    return {"items": svc.category_tree(db)}


@router.post("/categories")
def create_category(
    body: CategoryIn,
    current: User = Depends(require_perm("knowledge:category:edit")),
    db: Session = Depends(get_db),
):
    row = svc.create_category(db, body, current)
    audit(db, user_id=current.id, module="knowledge", action="category_create", biz_type="kb_category", biz_id=row.id)
    db.commit()
    return {"id": row.id, "name": row.name, "path": row.path, "level": row.level}


@router.put("/categories/{cid}")
def update_category(
    cid: int,
    body: CategoryIn,
    current: User = Depends(require_perm("knowledge:category:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(Category, cid)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "分类不存在")
    svc.update_category(db, row, body)
    audit(db, user_id=current.id, module="knowledge", action="category_update", biz_type="kb_category", biz_id=cid)
    db.commit()
    return {"id": row.id, "name": row.name, "path": row.path, "level": row.level}


@router.delete("/categories/{cid}")
def delete_category(
    cid: int,
    current: User = Depends(require_perm("knowledge:category:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(Category, cid)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "分类不存在")
    svc.delete_category(db, row)
    recycle.soft_delete(db, Category, row, user=current, module="knowledge", resource="Category")
    audit(db, user_id=current.id, module="knowledge", action="category_delete", biz_type="kb_category", biz_id=cid)
    db.commit()
    return None


# ---------------- 空间 ----------------


@router.get("/spaces")
def list_spaces(
    current: User = Depends(require_any_perm("knowledge:document:list", "knowledge:space:list")),
    db: Session = Depends(get_db),
):
    """可见空间（共享空间 + 自己拥有的空间，置顶优先）。"""
    from app.modules.admin.models import Dept

    rows = svc.space_visible(db, current)
    dept_cache: dict[int, str] = {}
    space_ids = [r.id for r in rows]
    usage: dict[int, int] = {}
    if space_ids:
        for sid, sz in db.execute(
            select(Document.space_id, func.coalesce(func.sum(Document.size), 0))
            .where(Document.deleted == 0, Document.space_id.in_(space_ids))
            .group_by(Document.space_id)
        ).all():
            usage[int(sid)] = int(sz or 0)
    quota_mb = hub_config.personal_quota_mb(db)
    items = []
    for r in rows:
        data = svc.out_space(r)
        if r.dept_id:
            if r.dept_id not in dept_cache:
                dept = db.get(Dept, r.dept_id)
                dept_cache[r.dept_id] = dept.name if dept else ""
            data["deptName"] = dept_cache[r.dept_id]
        else:
            data["deptName"] = ""
        data["usedSize"] = usage.get(r.id, 0)
        data["permLevel"] = svc.perm_of_space(db, current, r)
        data["quotaMb"] = quota_mb if (r.type == "personal" and hub_config.quota_enabled(db)) else 0
        items.append(data)
    return {"items": items}


@router.post("/spaces")
def create_space(
    body: SpaceIn,
    current: User = Depends(require_perm("knowledge:space:edit")),
    db: Session = Depends(get_db),
):
    row = svc.create_space(db, body, current)
    audit(db, user_id=current.id, module="knowledge", action="space_create", biz_type="kb_space", biz_id=row.id)
    db.commit()
    return svc.out_space(row)


@router.put("/spaces/{sid}")
def update_space(
    sid: int,
    body: SpaceIn,
    current: User = Depends(require_perm("knowledge:space:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(Space, sid)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "空间不存在")
    # 权限码 `knowledge:space:edit` 只说明「这个人被允许管空间」，**不等于**
    # 「这个人可以改别人的空间」。必须再做资源级校验（owner / 显式授权）。
    svc.assert_space_perm(db, current, row, svc.PERM_EDIT)
    # 改归属部门 / 拥有者 = 管理动作（会把别人的空间挪走），要求 manage
    if body.dept_id is not None and body.dept_id != row.dept_id:
        svc.assert_space_perm(db, current, row, svc.PERM_MANAGE)
    row.name = body.name or row.name
    row.description = body.description
    row.status = body.status or row.status
    row.dept_id = body.dept_id if body.dept_id is not None else row.dept_id
    row.pinned = 1 if body.pinned else 0
    audit(db, user_id=current.id, module="knowledge", action="space_update", biz_type="kb_space", biz_id=sid)
    db.commit()
    return svc.out_space(row)


@router.post("/spaces/{sid}/pin")
def pin_space(
    sid: int,
    body: dict,
    current: User = Depends(require_perm("knowledge:space:edit")),
    db: Session = Depends(get_db),
):
    """置顶 / 取消置顶空间（微盘左栏「置顶」分组）。"""
    row = db.get(Space, sid)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "空间不存在")
    svc.assert_space_perm(db, current, row, svc.PERM_EDIT)
    row.pinned = 1 if body.get("pinned") else 0
    audit(
        db,
        user_id=current.id,
        module="knowledge",
        action="space_pin",
        biz_type="kb_space",
        biz_id=sid,
        detail={"pinned": row.pinned},
    )
    db.commit()
    return svc.out_space(row)


@router.delete("/spaces/{sid}")
def delete_space(
    sid: int,
    current: User = Depends(require_perm("knowledge:space:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(Space, sid)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "空间不存在")
    # 删除整个空间是管理动作（连同其下文件夹 / 文档一起进回收站）
    svc.assert_space_perm(db, current, row, svc.PERM_MANAGE)
    svc.delete_space(db, row)
    recycle.soft_delete(db, Space, row, user=current, module="knowledge", resource="Space")
    audit(db, user_id=current.id, module="knowledge", action="space_delete", biz_type="kb_space", biz_id=sid)
    db.commit()
    return None


# ---------------- 微盘式目录浏览 ----------------


@router.get("/browse")
def browse_directory(
    space_id: int | None = Query(None, alias="spaceId"),
    folder_id: int | None = Query(None, alias="folderId"),
    category_id: int | None = Query(None, alias="categoryId"),
    q: str = Query("", description="关键词"),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(50, ge=1, le=200),
    sort: str = Query("updateTime", description="name / updateTime / size"),
    order: str = Query("desc", description="asc / desc"),
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    """微盘式目录浏览：一次返回「子文件夹 + 文档」。"""
    return svc.browse(
        db,
        current,
        space_id=space_id,
        folder_id=folder_id,
        category_id=category_id,
        q=q,
        page=page,
        size=size,
        sort=sort,
        order=order,
    )


# ---------------- 文件夹 ----------------


@router.get("/folders")
def list_folders(
    space_id: int | None = Query(None, alias="spaceId"),
    parent_id: int | None = Query(None, alias="parentId"),
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    rows = svc.folder_children(db, space_id, parent_id)
    return {"items": [svc.out_folder(r) for r in rows]}


@router.get("/folders/tree")
def folder_tree(
    space_id: int = Query(..., alias="spaceId"),
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    return {"items": svc.folder_tree(db, space_id)}


@router.post("/folders")
def create_folder(
    body: FolderIn,
    current: User = Depends(require_perm("knowledge:document:create")),
    db: Session = Depends(get_db),
):
    row = svc.create_folder(db, body, current)
    audit(db, user_id=current.id, module="knowledge", action="folder_create", biz_type="kb_folder", biz_id=row.id)
    db.commit()
    return svc.out_folder(row)


@router.put("/folders/{fid}")
def update_folder(
    fid: int,
    body: FolderIn,
    current: User = Depends(require_perm("knowledge:document:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(Folder, fid)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文件夹不存在")
    # 权限码 `knowledge:document:edit` 是 biz_user 普遍持有的 —— 不做资源级校验
    # 等于任何员工都能改名 / 改分类 / 改状态别人的（HR、财务）文件夹。
    svc.assert_folder_perm(db, current, row, svc.PERM_EDIT)
    if body.category_id is not None and body.category_id != row.category_id:
        # 改分类会影响该文件夹在整个分类树里的归属，按管理动作处理
        svc.assert_folder_perm(db, current, row, svc.PERM_MANAGE)
    row.name = body.name or row.name
    row.description = body.description
    row.status = body.status or row.status
    row.category_id = body.category_id if body.category_id is not None else row.category_id
    if body.inherit_perm is not None and int(body.inherit_perm) != int(row.inherit_perm or 1):
        svc.assert_folder_perm(db, current, row, svc.PERM_MANAGE)
        row.inherit_perm = int(body.inherit_perm)
    audit(db, user_id=current.id, module="knowledge", action="folder_update", biz_type="kb_folder", biz_id=fid)
    db.commit()
    return svc.out_folder(row)


@router.delete("/folders/{fid}")
def delete_folder(
    fid: int,
    current: User = Depends(require_perm("knowledge:document:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(Folder, fid)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文件夹不存在")
    # 软删文件夹是管理动作（会连带影响其下文档的可见性）
    svc.assert_folder_perm(db, current, row, svc.PERM_MANAGE)
    svc.delete_folder(db, row)
    recycle.soft_delete(db, Folder, row, user=current, module="knowledge", resource="Folder")
    audit(db, user_id=current.id, module="knowledge", action="folder_delete", biz_type="kb_folder", biz_id=fid)
    db.commit()
    return None


# ---------------- 文档 ----------------


def _visible_where(db: Session, user: User):
    return svc.visible_document_where(db, user)


@router.get("/documents")
def list_documents(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    q: str = Query("", description="关键词"),
    category_id: int | None = Query(None, alias="categoryId"),
    space_id: int | None = Query(None, alias="spaceId"),
    folder_id: int | None = Query(None, alias="folderId"),
    doc_type: str = Query("", alias="docType"),
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    """文档列表（按当前用户可见范围过滤）。"""
    where, _ = _visible_where(db, current)
    stmt = select(Document).where(Document.deleted == 0, where)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Document.title.like(like), Document.tags.like(like), Document.code.like(like)))
    if category_id:
        ids = svc.category_descendants(db, category_id)
        stmt = stmt.where(Document.category_id.in_(ids))
    if space_id:
        stmt = stmt.where(Document.space_id == space_id)
    if folder_id:
        stmt = stmt.where(Document.folder_id == folder_id)
    if doc_type:
        stmt = stmt.where(Document.doc_type == doc_type)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = stmt.order_by(Document.update_time.desc(), Document.id.desc()).offset((page - 1) * size).limit(size)
    rows = db.scalars(stmt).all()
    return {
        "items": [
            svc.out_document(r, svc.perm_of_document(db, current, r), caps=svc.document_caps(db, current, r))
            for r in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/documents/{did}")
def get_document(
    did: int,
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    row = db.get(Document, did)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    perm = svc.perm_of_document(db, current, row)
    if perm < svc.PERM_READ:
        raise BizException(R.KNOWLEDGE_PERMISSION_DENIED)
    return svc.out_document(row, perm, caps=svc.document_caps(db, current, row))


@router.post("/documents")
def upload_document(
    file: UploadFile = File(...),
    title: str = Form(""),
    space_id: int = Form(...),
    folder_id: int | None = Form(None),
    category_id: int | None = Form(None),
    doc_type: str = Form("document"),
    tags: str = Form(""),
    summary: str = Form(""),
    status: str = Form("published"),
    current: User = Depends(require_perm("knowledge:document:create")),
    db: Session = Depends(get_db),
):
    """单个文档上传。"""
    name = title.strip() or (file.filename or "文档")
    file_row = svc.store_file(db, file.filename or "file", _read_upload(db, file), current.id)
    doc = svc.create_document(
        db,
        title=name,
        space_id=space_id,
        user=current,
        file_row=file_row,
        folder_id=folder_id,
        category_id=category_id,
        doc_type=doc_type,
        tags=tags,
        summary=summary,
        status=status,
    )
    audit(db, user_id=current.id, module="knowledge", action="document_upload", biz_type="kb_document", biz_id=doc.id)
    db.commit()
    return svc.out_document(doc, svc.PERM_MANAGE)


@router.post("/documents/batch")
def upload_documents_batch(
    files: list[UploadFile] = File(...),
    space_id: int = Form(...),
    folder_id: int | None = Form(None),
    category_id: int | None = Form(None),
    doc_type: str = Form("document"),
    status: str = Form("published"),
    current: User = Depends(require_perm("knowledge:document:create")),
    db: Session = Depends(get_db),
):
    """批量上传（单文件失败不影响其余文件，逐个返回结果）。"""
    items: list[dict] = []
    for f in files:
        try:
            # 逐个分块读：批量上传不再「同时持有多份完整文件内容」。
            file_row = svc.store_file(db, f.filename or "file", _read_upload(db, f), current.id)
            doc = svc.create_document(
                db,
                title=(f.filename or "文档").rsplit(".", 1)[0],
                space_id=space_id,
                user=current,
                file_row=file_row,
                folder_id=folder_id,
                category_id=category_id,
                doc_type=doc_type,
                status=status,
            )
            items.append({"name": f.filename, "ok": True, "documentId": doc.id, "title": doc.title})
        except BizException as exc:
            items.append({"name": f.filename, "ok": False, "message": exc.message})
    audit(db, user_id=current.id, module="knowledge", action="document_batch_upload", detail={"count": len(items)})
    db.commit()
    return {"items": items, "total": len(items), "success": sum(1 for i in items if i["ok"])}


@router.put("/documents/{did}")
def update_document(
    did: int,
    body: DocumentIn,
    current: User = Depends(require_perm("knowledge:document:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(Document, did)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    svc.assert_doc_cap(db, current, row, "edit", "upload", any_of=True)
    # 移动文档 = 往目标文件夹写：必须校验目标文件夹存在、属于同一空间、且调用者对它有编辑权
    # （否则可把文档「塞进」别人的文件夹 / 别人的空间）
    if body.folder_id is not None and body.folder_id != row.folder_id:
        target = db.get(Folder, body.folder_id)
        if not target or target.deleted:
            raise BizException(R.KNOWLEDGE_NOT_FOUND, "目标文件夹不存在")
        if target.space_id != row.space_id:
            raise BizException(R.KNOWLEDGE_INVALID_STATE, "目标文件夹不属于该文档所在空间")
        svc.assert_folder_perm(db, current, target, svc.PERM_EDIT)
    row.title = body.title or row.title
    row.folder_id = body.folder_id if body.folder_id is not None else row.folder_id
    row.category_id = body.category_id if body.category_id is not None else row.category_id
    row.doc_type = body.doc_type if body.doc_type in svc.DOC_TYPES else row.doc_type
    row.tags = body.tags if body.tags is not None else row.tags
    row.summary = body.summary if body.summary is not None else row.summary
    row.status = body.status or row.status
    row.expired_at = body.expired_at if body.expired_at is not None else row.expired_at
    row.update_time = datetime.now()
    audit(db, user_id=current.id, module="knowledge", action="document_update", biz_type="kb_document", biz_id=did)
    db.commit()
    return svc.out_document(row, svc.perm_of_document(db, current, row), caps=svc.document_caps(db, current, row))


@router.delete("/documents/{did}")
def delete_document(
    did: int,
    current: User = Depends(require_perm("knowledge:document:delete")),
    db: Session = Depends(get_db),
):
    row = db.get(Document, did)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    svc.assert_doc_cap(db, current, row, "delete", "manage", any_of=True)
    recycle.soft_delete(db, Document, row, user=current, module="knowledge", resource="Document")
    audit(db, user_id=current.id, module="knowledge", action="document_delete", biz_type="kb_document", biz_id=did)
    db.commit()
    return None


@router.get("/documents/{did}/versions")
def list_versions(
    did: int,
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    row = db.get(Document, did)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    svc.assert_doc_cap(db, current, row, "preview", "download", any_of=True)
    return {"items": [svc.out_version(v) for v in svc.versions_of(db, did)]}


@router.post("/documents/{did}/versions")
def add_version(
    did: int,
    file: UploadFile = File(...),
    comment: str = Form(""),
    current: User = Depends(require_perm("knowledge:document:edit")),
    db: Session = Depends(get_db),
):
    """上传新版本。"""
    row = db.get(Document, did)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    svc.assert_doc_cap(db, current, row, "edit", "upload", any_of=True)
    file_row = svc.store_file(db, file.filename or "file", _read_upload(db, file), current.id)
    ver = svc.add_version(db, row, file_row, user=current, comment=comment)
    audit(
        db,
        user_id=current.id,
        module="knowledge",
        action="document_version",
        biz_type="kb_document",
        biz_id=did,
        detail={"version": ver.version_no},
    )
    db.commit()
    return svc.out_version(ver)


@router.post("/documents/{did}/rollback/{vid}")
def rollback(
    did: int,
    vid: int,
    current: User = Depends(require_perm("knowledge:document:edit")),
    db: Session = Depends(get_db),
):
    """回滚到历史版本（生成新版本，历史保留）。"""
    doc = db.get(Document, did)
    if not doc or doc.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    svc.assert_doc_cap(db, current, doc, "edit", "upload", any_of=True)
    ver = db.get(Version, vid)
    if not ver or ver.deleted or ver.document_id != did:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "版本不存在")
    new_ver = svc.rollback_version(db, doc, ver, current)
    audit(
        db,
        user_id=current.id,
        module="knowledge",
        action="document_rollback",
        biz_type="kb_document",
        biz_id=did,
        detail={"from": ver.version_no, "to": new_ver.version_no},
    )
    db.commit()
    return svc.out_version(new_ver)


@router.get("/documents/{did}/preview")
def preview_document(
    did: int,
    current: User = Depends(require_perm("knowledge:document:list")),
    db: Session = Depends(get_db),
):
    """在线浏览（服务端抽取文本 / 图片直出）。"""
    row = db.get(Document, did)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    svc.assert_doc_cap(db, current, row, "preview", any_of=True)
    if hub_config.audit_preview(db):
        audit(db, user_id=current.id, module="knowledge", action="document_preview", biz_type="kb_document", biz_id=did)
        db.commit()
    return svc.document_preview(db, row)


def _serve_file(doc: Document, db: Session, as_attachment: bool) -> Response:
    """统一下载响应（`app.common.attachments`：存储名守卫 + nosniff + UTF-8 文件名）。"""
    file_row = svc.load_file(db, doc.file_id)
    if file_row is None:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文件不存在")
    return att.file_response(file_row, inline=not as_attachment)


@router.get("/documents/{did}/raw")
def raw_document(
    did: int,
    current: User = Depends(require_perm("knowledge:preview")),
    db: Session = Depends(get_db),
):
    """在线预览原文件（图片 / pdf 浏览器直开）。"""
    row = db.get(Document, did)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    svc.assert_doc_cap(db, current, row, "preview", "download", any_of=True)
    return _serve_file(row, db, as_attachment=False)


@router.get("/documents/{did}/download")
def download_document(
    did: int,
    current: User = Depends(require_perm("knowledge:download")),
    db: Session = Depends(get_db),
):
    """下载原文件。"""
    row = db.get(Document, did)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    svc.assert_doc_cap(db, current, row, "download", any_of=True)
    if hub_config.audit_download(db):
        audit(
            db, user_id=current.id, module="knowledge", action="document_download",
            biz_type="kb_document", biz_id=did,
        )
        db.commit()
    return _serve_file(row, db, as_attachment=True)


# ---------------- 授权 ----------------


@router.get("/permission-options")
def permission_options(
    type: str = Query("user", pattern="^(user|role|dept)$"),
    q: str = Query("", max_length=64),
    limit: int = Query(50, ge=1, le=200),
    current: User = Depends(require_any_perm("knowledge:document:share", "knowledge:acl:list")),
    db: Session = Depends(get_db),
):
    """授权对象候选（人员 / 角色 / 部门）。

    **挂在知识库自己的权限上**（`knowledge:document:share`），不要求管理员权限 ——
    否则「给文档授权」的人为了选个人还得去要系统管理权限（与七维分配候选端点同一口径）。
    出参只有 id / 名称 / 副标题，不下发手机号、邮箱等无关字段。
    """
    from app.modules.admin.models import Dept, Role

    kw = q.strip()
    like = f"%{kw}%"
    if type == "role":
        stmt = select(Role).where(Role.deleted == 0, Role.status == "enabled")
        if kw:
            stmt = stmt.where(or_(Role.name.like(like), Role.code.like(like)))
        rows = db.scalars(stmt.order_by(Role.id).limit(limit)).all()
        return [{"id": r.id, "label": r.name or r.code, "sub": r.code} for r in rows]
    if type == "dept":
        stmt = select(Dept).where(Dept.deleted == 0)
        if kw:
            stmt = stmt.where(or_(Dept.name.like(like), Dept.code.like(like)))
        rows = db.scalars(stmt.order_by(Dept.id).limit(limit)).all()
        return [{"id": r.id, "label": r.name or r.code, "sub": r.code} for r in rows]
    stmt = select(User).where(User.deleted == 0, User.status == "enabled")
    if kw:
        stmt = stmt.where(or_(User.name.like(like), User.username.like(like)))
    rows = db.scalars(stmt.order_by(User.id).limit(limit)).all()
    return [{"id": u.id, "label": u.name or u.username, "sub": u.username} for u in rows]


@router.get("/documents/{did}/permissions")
def list_permissions(
    did: int,
    current: User = Depends(require_perm("knowledge:document:share")),
    db: Session = Depends(get_db),
):
    row = db.get(Document, did)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    svc.assert_perm(db, current, row, svc.PERM_MANAGE)
    rows = db.scalars(
        select(Permission).where(
            Permission.deleted == 0,
            Permission.resource_type == "document",
            Permission.resource_id == did,
        )
    ).all()
    return {"items": [svc.out_permission(r) for r in rows]}


@router.put("/documents/{did}/permissions")
def set_permissions(
    did: int,
    body: list[PermissionIn],
    current: User = Depends(require_perm("knowledge:document:share")),
    db: Session = Depends(get_db),
):
    """整体覆盖文档直接授权（支持 allow/deny 与细粒度能力；与统一 ACL 中心共用 `kb_permission`）。"""
    from app.modules.knowledge.models import Permission as PermissionModel

    row = db.get(Document, did)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    svc.assert_can_set_acl(db, current, svc.perm_of_document(db, current, row))
    for item in body:
        if item.perm not in svc.PERM_VALUES:
            raise BizException(R.GENERIC_PARAM, "perm 只支持 read / edit / manage")
        if item.subject_type not in ("user", "role", "dept"):
            raise BizException(R.GENERIC_PARAM, "subjectType 只支持 user / role / dept")
        unknown = [a for a in item.actions if a not in acl_mod.CAP_SET]
        if unknown:
            raise BizException(R.FILEHUB_ACL_INVALID, f"未知能力：{','.join(unknown)}")
    old = db.scalars(
        select(PermissionModel).where(
            PermissionModel.deleted == 0,
            PermissionModel.resource_type == "document",
            PermissionModel.resource_id == did,
            PermissionModel.resource_key == "",
        )
    ).all()
    for o in old:
        recycle.soft_delete(db, PermissionModel, o, user=current, module="knowledge", resource="Permission")
    for item in body:
        db.add(
            PermissionModel(
                resource_type="document",
                resource_id=did,
                resource_key="",
                subject_type=item.subject_type,
                subject_id=item.subject_id,
                subject_name=item.subject_name,
                perm=item.perm,
                effect=item.effect,
                actions=",".join(a for a in acl_mod.CAPS if a in set(item.actions)) if item.actions else "",
                propagate=1 if item.propagate else 0,
                is_external=item.is_external,
                expire_at=item.expire_at,
                create_by=current.id,
            )
        )
    db.flush()
    acl_mod.invalidate_cache(db)
    audit(db, user_id=current.id, module="knowledge", action="document_permission", biz_type="kb_document", biz_id=did)
    db.commit()
    rows = db.scalars(
        select(PermissionModel).where(
            PermissionModel.deleted == 0,
            PermissionModel.resource_type == "document",
            PermissionModel.resource_id == did,
            PermissionModel.resource_key == "",
        )
    ).all()
    return {"items": [svc.out_permission(r) for r in rows]}


@router.delete("/permissions/{pid}")
def delete_permission(
    pid: int,
    current: User = Depends(require_perm("knowledge:document:share")),
    db: Session = Depends(get_db),
):
    row = db.get(Permission, pid)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "授权记录不存在")
    recycle.soft_delete(db, Permission, row, user=current, module="knowledge", resource="Permission")
    acl_mod.invalidate_cache(db)
    audit(db, user_id=current.id, module="knowledge", action="permission_delete", biz_type="kb_permission", biz_id=pid)
    db.commit()
    return None


# ---------------- 分享链接 ----------------


@router.get("/links")
def list_links(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("knowledge:link:list")),
    db: Session = Depends(get_db),
):
    """外部分享链接列表 —— **只返回自己创建的**（超管可看全部）。

    历史漏洞：`knowledge:link:list` 是 biz_user 普遍持有的权限码，而这里的
    `select(ShareLink)` **没有任何 creator_id 过滤**，且每行原样回显 `token`。
    链接 token 就是免登录入口（`/knowledge/share/{token}`），任意最低权限员工
    拿到列表就能打开全站所有对外分享的文件夹 / 文档 —— 等于把「需要 manage 权限
    才能创建的外链」降级成「任何人都能读」。

    修复后：
    - 列表按 `creator_id` 过滤（超管保留全局视野，便于审计）；
    - `token` **只对创建者本人回显**，其他行下发空串（超管看得到全量，便于排障）。
    """
    from app.common.filters import apply_list_filters

    is_super = SUPER_ROLE in current.role_codes
    extra_where = None if is_super else [ShareLink.creator_id == current.id]
    stmt, total = apply_list_filters(
        select(ShareLink),
        ShareLink,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["title", "remark"],
        filter_cols={"status": "status", "resource_type": "resource_type", "perm": "perm"},
        sort_cols={"id", "expire_at", "create_time"},
        default_sort=("create_time", "desc"),
        extra_where=extra_where,
    )
    rows = db.scalars(stmt).all()
    return {
        "items": [
            {
                "id": r.id,
                # token 是访问凭证：非创建者一律不回显
                "token": r.token if (is_super or r.creator_id == current.id) else "",
                "tokenVisible": bool(is_super or r.creator_id == current.id),
                "title": r.title,
                "resourceType": r.resource_type,
                "resourceId": r.resource_id,
                "perm": r.perm,
                "requirePhone": bool(r.require_phone),
                "expireAt": r.expire_at.strftime("%Y-%m-%d %H:%M:%S") if r.expire_at else "",
                "maxUpload": r.max_upload,
                "uploadCount": r.upload_count,
                "downloadCount": r.download_count,
                "status": svc.link_status(db, r),
                "creatorId": r.creator_id,
                "creatorName": r.creator_name,
                "remark": r.remark,
                "createTime": r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@router.post("/links")
def create_link(
    body: ShareLinkIn,
    current: User = Depends(require_perm("knowledge:link:create")),
    db: Session = Depends(get_db),
):
    """生成外部分享链接（可只读 / 可上传 / 可编辑）。

    两个分支都必须校验资源级 manage 权限：外链一旦生成就是**免登录入口**，
    拿到 URL 的人可以列出并下载该文件夹下的全部文档。旧实现只在 document 分支
    调 `assert_perm(PERM_MANAGE)`，folder 分支只查存在性 —— 任何持
    `knowledge:link:create` 的账号都能给别人的个人空间文件夹开公开外链。
    """
    if body.resource_type == "document":
        doc = db.get(Document, body.resource_id)
        if not doc or doc.deleted:
            raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
        svc.assert_doc_cap(db, current, doc, "share", "manage", any_of=True)
    else:
        folder = db.get(Folder, body.resource_id)
        if not folder or folder.deleted:
            raise BizException(R.KNOWLEDGE_NOT_FOUND, "文件夹不存在")
        f_ev = acl_mod.evaluate_folder(db, current, folder)
        if not (set(f_ev.caps) & {"share", "manage"}):
            raise BizException(R.KNOWLEDGE_PERMISSION_DENIED)
    row = svc.create_link(db, body, current)
    audit(db, user_id=current.id, module="knowledge", action="link_create", biz_type="kb_share_link", biz_id=row.id)
    db.commit()
    return {
        "id": row.id,
        "token": row.token,
        "title": row.title,
        "perm": row.perm,
        "requirePhone": bool(row.require_phone),
        "expireAt": row.expire_at.strftime("%Y-%m-%d %H:%M:%S") if row.expire_at else "",
        "status": "active",
        "url": f"/knowledge/share/{row.token}",
    }


@router.delete("/links/{lid}")
def close_link(
    lid: int,
    current: User = Depends(require_perm("knowledge:link:delete")),
    db: Session = Depends(get_db),
):
    row = db.get(ShareLink, lid)
    if not row or row.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "分享链接不存在")
    # 同 P1-1：权限码不代替归属校验 —— 否则任何持 link:delete 的人都能关掉
    # 别人（甚至超管）开的外链，属于「越权撤销他人对外授权」。
    if row.creator_id != current.id and SUPER_ROLE not in current.role_codes:
        raise BizException(R.KNOWLEDGE_PERMISSION_DENIED, "只能关闭自己创建的分享链接")
    row.status = "closed"
    recycle.soft_delete(db, ShareLink, row, user=current, module="knowledge", resource="ShareLink")
    audit(db, user_id=current.id, module="knowledge", action="link_close", biz_type="kb_share_link", biz_id=lid)
    db.commit()
    return None


# ---------------- 设置 ----------------


@router.get("/settings")
def get_settings(
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """文件管理设置（企业级：上传/存储、权限、配额、审计）。"""
    return hub_config.settings_dict(db)


@router.put("/settings")
def update_settings(
    body: KnowledgeSettingIn,
    current: User = Depends(require_perm("knowledge:setting:edit")),
    db: Session = Depends(get_db),
):
    from app.modules.settings.service import set_value

    exts = [e.strip().lower().lstrip(".") for e in body.allowed_ext if e.strip()]
    set_value(db, svc.CFG_ALLOWED_EXT, ",".join(exts), current.id, "文件中心允许上传的格式")
    set_value(db, svc.CFG_MAX_MB, str(body.max_mb), current.id, "文件中心上传大小上限（MB）")
    set_value(db, svc.CFG_PREVIEW_CHARS, str(body.preview_max_chars), current.id, "文件中心在线预览抽文本上限")

    bool_map = {
        "shared_default_read": (hub_config.CFG_SHARED_DEFAULT_READ, "共享空间默认全员可读"),
        "allow_external_link": (hub_config.CFG_ALLOW_EXTERNAL_LINK, "允许外部分享链接"),
        "allow_self_acl": (hub_config.CFG_ALLOW_SELF_ACL, "允许文档管理者自助授权"),
        "quota_enabled": (hub_config.CFG_QUOTA_ENABLED, "启用个人空间配额"),
        "audit_download": (hub_config.CFG_AUDIT_DOWNLOAD, "下载写审计日志"),
        "audit_preview": (hub_config.CFG_AUDIT_PREVIEW, "预览写审计日志"),
    }
    for field, (key, label) in bool_map.items():
        val = getattr(body, field)
        if val is not None:
            set_value(db, key, "true" if val else "false", current.id, label)
    str_map = [
        ("storage_backend", hub_config.CFG_STORAGE_BACKEND, "存储后端模式"),
        ("storage_root", hub_config.CFG_STORAGE_ROOT, "文件存储根目录（NAS 挂载目录）"),
        ("link_default_expire_days", hub_config.CFG_LINK_DEFAULT_DAYS, "外部分享默认有效天数"),
        ("link_default_perm", hub_config.CFG_LINK_DEFAULT_PERM, "外部分享默认权限"),
        ("personal_quota_mb", hub_config.CFG_PERSONAL_QUOTA_MB, "个人空间配额（MB）"),
    ]
    for field, key, label in str_map:
        val = getattr(body, field)
        if val is not None:
            set_value(db, key, str(val).strip() if isinstance(val, str) else str(val), current.id, label)
    att.invalidate_root_cache()
    audit(
        db,
        user_id=current.id,
        module="knowledge",
        action="filehub_setting_update",
        detail={"ext": exts, "maxMb": body.max_mb, "storageRoot": body.storage_root},
    )
    db.commit()
    return hub_config.settings_dict(db)


@router.post("/settings/storage-test")
def test_storage_root(
    body: dict,
    current: User = Depends(require_perm("knowledge:setting:edit")),
    db: Session = Depends(get_db),
):
    """测试配置的存储目录：是否存在/可写、可用容量（供 NAS 挂载目录上线前验证）。"""
    import os
    import time
    import uuid as _uuid
    from pathlib import Path

    raw = str((body or {}).get("path") or "").strip()
    target_str = raw or str(att.current_storage_root(db))
    try:
        t0 = time.monotonic()
        p = Path(target_str).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        probe = p / f".bizsys_probe_{_uuid.uuid4().hex}.tmp"
        probe.write_bytes(b"bizsys-probe")
        ok_read = probe.read_bytes() == b"bizsys-probe"
        probe.unlink(missing_ok=True)
        total_gb = free_gb = 0.0
        if hasattr(os, "statvfs"):
            st = os.statvfs(str(p))
            total_gb = round(st.f_blocks * st.f_frsize / (1024 ** 3), 2)
            free_gb = round(st.f_bavail * st.f_frsize / (1024 ** 3), 2)
        ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": bool(ok_read),
            "path": str(p),
            "writable": True,
            "totalGb": total_gb,
            "freeGb": free_gb,
            "latencyMs": ms,
            "message": "",
        }
    except Exception as exc:  # noqa: BLE001 —— 路径不可写时返回结构化失败给前端展示
        return {"ok": False, "path": target_str, "writable": False, "message": f"{type(exc).__name__}: {exc}"}


# ---------------- 外部分享（无需登录） ----------------


def _load_link(db: Session, token: str) -> ShareLink:
    row = db.scalar(select(ShareLink).where(ShareLink.token == token, ShareLink.deleted == 0))
    if row is None:
        raise BizException(R.KNOWLEDGE_LINK_EXPIRED, "链接无效")
    return row


@router.get("/public/links/{token}")
def public_link_info(token: str, db: Session = Depends(get_db)):
    """分享链接信息（不含正文）。

    关闭后的链接仍能查到（状态 closed），便于访问者看到「链接已关闭」而不是通用报错。
    """
    link = db.scalar(select(ShareLink).where(ShareLink.token == token))
    if link is None:
        raise BizException(R.KNOWLEDGE_LINK_EXPIRED, "链接无效")
    if link.deleted or link.status == "closed":
        status = "closed"
    else:
        status = svc.link_status(db, link)
    return {
        "title": link.title,
        "perm": link.perm,
        "requirePhone": bool(link.require_phone),
        "status": status,
        "remark": link.remark,
        "expireAt": link.expire_at.strftime("%Y-%m-%d %H:%M:%S") if link.expire_at else "",
    }


@router.post("/public/links/{token}/code")
def public_link_send_code(
    token: str,
    body: dict,
    request: Request,
    db: Session = Depends(get_db),
):
    """发送短信验证码。

    两道限流（都在 `svc.link_send_code` 内按 **手机号 + IP** 计数，而不是按
    `link.token`）：历史实现按 link token 计冷却，同一手机号可以被**不同链接**
    反复触发短信（短信轰炸）；且完全没有 IP 维度，单 IP 可对同一链接无限换号。
    """
    link = _load_link(db, token)
    phone = str(body.get("phone", "") or "")
    ip = client_ip(request)
    out = svc.link_send_code(db, link, phone, ip=ip)
    svc.link_log(db, link, "code", phone, ip=ip)
    db.commit()
    return out


@router.post("/public/links/{token}/verify")
def public_link_verify(
    token: str,
    body: dict,
    request: Request,
    db: Session = Depends(get_db),
):
    """校验验证码 → 返回访问令牌。"""
    link = _load_link(db, token)
    phone = str(body.get("phone", "") or "")
    code = str(body.get("code", "") or "")
    ip = client_ip(request)
    # 验证码是 6 位数字，单链接 5 次即作废，但攻击者可以**换链接**继续猜；
    # 按 IP + 手机号再加一道跨链接的全局闸门。
    ratelimit.guard("kb_link_verify", ip=ip, account=phone, limit_ip=30, limit_account=10, window_sec=60)
    access = svc.link_verify(db, link, phone, code)
    svc.link_log(db, link, "verify", phone, ip=ip)
    db.commit()
    return {"token": access, "perm": link.perm, "title": link.title}


@router.get("/public/links/{token}/documents")
def public_link_documents(
    token: str,
    request: Request,
    access: str = Query("", description="访问令牌"),
    db: Session = Depends(get_db),
):
    """分享链接下的文档清单。"""
    link = _load_link(db, token)
    svc.link_check_token(db, link, access)
    items = svc.link_content(db, link)
    svc.link_log(db, link, "view", ip=client_ip(request))
    db.commit()
    return {"items": items, "perm": link.perm, "title": link.title}


@router.get("/public/links/{token}/raw/{did}")
def public_link_raw(
    token: str,
    did: int,
    request: Request,
    access: str = Query("", description="访问令牌"),
    db: Session = Depends(get_db),
):
    """下载分享链接下的文件。"""
    link = _load_link(db, token)
    svc.link_check_token(db, link, access)
    doc = db.get(Document, did)
    if not doc or doc.deleted:
        raise BizException(R.KNOWLEDGE_NOT_FOUND, "文档不存在")
    if link.resource_type == "document" and doc.id != link.resource_id:
        raise BizException(R.KNOWLEDGE_PERMISSION_DENIED)
    if link.resource_type == "folder" and doc.folder_id != link.resource_id:
        raise BizException(R.KNOWLEDGE_PERMISSION_DENIED)
    link.download_count = (link.download_count or 0) + 1
    svc.link_log(db, link, "download", ip=client_ip(request))
    db.commit()
    return _serve_file(doc, db, as_attachment=True)


@router.post("/public/links/{token}/upload")
def public_link_upload(
    token: str,
    request: Request,
    access: str = Query("", description="访问令牌"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """外部人员上传文件到分享文件夹。"""
    link = _load_link(db, token)
    svc.link_check_token(db, link, access)
    if link.perm not in ("upload", "edit"):
        raise BizException(R.KNOWLEDGE_PERMISSION_DENIED, "该链接不允许上传")
    if link.max_upload and (link.upload_count or 0) >= link.max_upload:
        raise BizException(R.KNOWLEDGE_INVALID_STATE, "上传次数已达上限")
    if link.resource_type != "folder":
        raise BizException(R.KNOWLEDGE_INVALID_STATE, "该链接不支持上传")
    file_row = svc.store_file(db, file.filename or "file", _read_upload(db, file), None)
    doc = svc.create_document(
        db,
        title=(file.filename or "上传文件").rsplit(".", 1)[0],
        space_id=db.get(Folder, link.resource_id).space_id,
        user=None,
        file_row=file_row,
        folder_id=link.resource_id,
        status="published",
        version_comment="外部上传",
    )
    link.upload_count = (link.upload_count or 0) + 1
    svc.link_log(db, link, "upload", file_name=file.filename or "", ip=client_ip(request))
    db.commit()
    return {"id": doc.id, "title": doc.title}
