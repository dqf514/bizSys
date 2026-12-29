"""AI 知识库：条目 CRUD / 关键词检索 / AI 问答（无 AI 时降级为关键词搜索展示原文）。"""

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.common.pagination import PageParams
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.aicenter.models import KnowledgeEntry
from app.modules.auth.models import User
from app.services import ai as ai_svc
from app.services import prompts

TOP_K = 3
DOMAIN = att.DOMAIN_AI
OWNER_ENTRY = "ai_knowledge"
#: AI 知识库附件沿用 `uploads/knowledge` 目录（与知识库域同一物理目录）
STORAGE_DIR = "knowledge"


def attachment_of(db: Session, entry_id: int) -> att.Attachment | None:
    """条目的附件（每条最多一个，取最新一条未删的）。"""
    rows = att.list_of(db, DOMAIN, owner_type=OWNER_ENTRY, owner_id=entry_id)
    return rows[-1] if rows else None


def _attachments_of(db: Session, entries: list[KnowledgeEntry]) -> dict[int, att.Attachment]:
    mapped = att.map_of(db, DOMAIN, OWNER_ENTRY, [e.id for e in entries])
    return {eid: rows[-1] for eid, rows in mapped.items() if rows}


def _entry_out(e: KnowledgeEntry, excerpt: str = "", attachment: att.Attachment | None = None) -> dict:
    return {
        "id": e.id,
        "title": e.title,
        "category": e.category,
        "content": e.content,
        "excerpt": excerpt,
        "attachmentName": attachment.file_name if attachment else "",
        "hasAttachment": attachment is not None,
        "createTime": str(e.create_time)[:19] if e.create_time else "",
        "updateTime": str(e.update_time)[:19] if e.update_time else "",
        "visibility": e.visibility or "all",
        "visibleRoles": e.visible_roles or "",
    }


# ---------------- 检索 ----------------


def _keywords(question: str) -> list[str]:
    """检索关键词：按标点/空白分词；长词（>4 字）展开为 2-gram，兼容无空格中文问句。"""
    import re

    toks = [w for w in re.split(r"[\s？?，,。.!！；;：:、]+", question.strip()) if len(w) >= 2]
    kws: list[str] = []
    for w in toks:
        kws.append(w)
        if len(w) > 4:
            kws += [w[i : i + 2] for i in range(len(w) - 1)]
    if not kws and question.strip():
        q = question.strip()
        kws = [q[i : i + 2] for i in range(len(q) - 1)] or [q[:32]]
    return kws[:30]


def _entry_visible_to_user(e: KnowledgeEntry, user: User | None) -> bool:
    """批复 6 AI 检索权限过滤：默认 all 全员；creator 仅创建人/超管；role 按角色码交集。

    user 为 None（无用户上下文调用）只放行全员公开条目（fail-closed 不泄露受限条目）。
    """
    vis = (e.visibility or "all").strip() or "all"
    if vis == "all":
        return True
    if user is None:
        return False
    roles = user.role_codes or []
    if "super" in roles:
        return True
    if vis == "creator":
        return e.create_by is not None and int(e.create_by) == int(user.id)
    if vis == "role":
        allowed = {x.strip() for x in (e.visible_roles or "").split(",") if x.strip()}
        return bool(allowed & set(roles))
    return False


def search_entries(
    db: Session, question: str, limit: int = TOP_K, *, user: User | None = None
) -> list[KnowledgeEntry]:
    """关键词检索：按问题分词在标题/分类/正文中匹配，并按当前用户可见范围过滤。"""
    keywords = _keywords(question)
    if not keywords:
        return []
    rows = list(
        db.scalars(select(KnowledgeEntry).where(KnowledgeEntry.deleted == 0).order_by(KnowledgeEntry.id)).all()
    )
    scored: list[tuple[int, KnowledgeEntry]] = []
    for e in rows:
        if not _entry_visible_to_user(e, user):
            continue
        hay = f"{e.title}\n{e.category}\n{e.content}"
        score = sum(hay.count(kw) * (3 if kw in e.title else 1) for kw in keywords)
        if score:
            scored.append((score, e))
    scored.sort(key=lambda x: (-x[0], x[1].id))
    return [e for _, e in scored[:limit]]


def _excerpt(e: KnowledgeEntry, keywords: list[str] | None = None, width: int = 120) -> str:
    text = (e.content or "").strip()
    if not text:
        return ""
    return text[:width] + ("…" if len(text) > width else "")


def search(db: Session, question: str, *, user: User | None = None) -> dict:
    """降级搜索（也是问答的检索层）：命中条目 + 摘要（按 user 过滤可见范围）。"""
    entries = search_entries(db, question, limit=5, user=user)
    files = _attachments_of(db, entries)
    return {"entries": [_entry_out(e, _excerpt(e), files.get(e.id)) for e in entries]}


# ---------------- 问答 ----------------


def ask(db: Session, user: User, question: str) -> dict:
    """检索相关条目 → AI 基于条目回答并标注来源；AI 不可用/功能关闭时降级为原文展示。"""
    question = question.strip()
    if not question:
        raise BizException(R.GENERIC_PARAM, "请输入问题")
    entries = search_entries(db, question, user=user)
    sources = [{"id": e.id, "title": e.title, "category": e.category} for e in entries]
    files = _attachments_of(db, entries)

    if not ai_svc.feature_enabled(db, "knowledge"):
        return {
            "answer": "",
            "sources": sources,
            "entries": [_entry_out(e, _excerpt(e), files.get(e.id)) for e in entries],
            "degraded": True,
        }

    ctx = "\n\n".join(
        f"[条目 {e.id}] {e.title}（{e.category or '未分类'}）\n{e.content[:1500]}" for e in entries
    ) or "（无命中条目）"
    messages = [
        {"role": "system", "content": prompts.get("knowledge")["system"]},
        {"role": "user", "content": f"知识库条目：\n{ctx}\n\n问题：{question}"},
    ]
    try:
        raw = ai_svc.gateway_chat(
            db, feature="knowledge", messages=messages, user=user,
            biz_type="knowledge", prompt_version=prompts.feature_version("knowledge"),
            json_mode=True, max_tokens=800,
        )
        parsed = json.loads(raw.strip().removeprefix("```json").removesuffix("```").strip())
        answer = str(parsed.get("answer") or "").strip()
        used = {int(i) for i in (parsed.get("usedIds") or []) if str(i).isdigit() or isinstance(i, int)}
    except (ai_svc.AiUnavailable, ValueError, TypeError):
        return {
            "answer": "",
            "sources": sources,
            "entries": [_entry_out(e, _excerpt(e), files.get(e.id)) for e in entries],
            "degraded": True,
        }
    valid_ids = {e.id for e in entries}
    sources = [s for s in sources if s["id"] in (used & valid_ids)] or sources
    return {"answer": answer[:2000], "sources": sources, "entries": [], "degraded": False}


# ---------------- 管理端 CRUD ----------------


def list_entries(db: Session, page: PageParams, q: str, category: str) -> dict:
    conds = [KnowledgeEntry.deleted == 0]
    if q:
        like = f"%{q}%"
        conds.append(
            KnowledgeEntry.title.like(like)
            | KnowledgeEntry.category.like(like)
            | KnowledgeEntry.content.like(like)
        )
    if category:
        conds.append(KnowledgeEntry.category == category)
    total = db.scalar(select(func.count(KnowledgeEntry.id)).where(*conds)) or 0
    rows = db.scalars(
        select(KnowledgeEntry).where(*conds)
        .order_by(KnowledgeEntry.id.desc())
        .offset((page.page - 1) * page.size)
        .limit(page.size)
    ).all()
    files = _attachments_of(db, list(rows))
    return {
        "items": [_entry_out(e, "", files.get(e.id)) for e in rows],
        "total": total,
        "page": page.page,
        "size": page.size,
    }


def _norm_visibility(body) -> tuple[str, str]:
    vis = str(getattr(body, "visibility", "all") or "all")
    roles = str(getattr(body, "visible_roles", "") or "").strip()
    if vis == "role" and not roles:
        raise BizException(R.GENERIC_PARAM, "可见范围为「指定角色(role)」时必须填写至少一个角色编码 visibleRoles")
    if vis != "role":
        roles = ""
    return vis, roles


def create_entry(db: Session, body, user: User) -> KnowledgeEntry:
    vis, roles = _norm_visibility(body)
    e = KnowledgeEntry(
        title=body.title.strip(),
        category=body.category.strip(),
        content=body.content.strip(),
        visibility=vis,
        visible_roles=roles,
        create_by=user.id,
    )
    db.add(e)
    db.flush()
    return e


def update_entry(db: Session, e: KnowledgeEntry, body, user: User) -> KnowledgeEntry:
    e.title = body.title.strip()
    e.category = body.category.strip()
    e.content = body.content.strip()
    vis, roles = _norm_visibility(body)
    e.visibility = vis
    e.visible_roles = roles
    e.update_by = user.id
    db.flush()
    return e


def save_attachment(
    db: Session, e: KnowledgeEntry, filename: str, data: bytes, user: User | None = None
) -> att.Attachment:
    """替换条目附件（0.30.0：走全站统一附件 —— 扩展名白名单 + 内容魔数 + 回收站软删旧件；
    0.58.0：白名单/大小走全站上传设置中心 ai_knowledge 模块）。"""
    from app.common import upload_policy

    name = att.clean_file_name(filename)
    p = upload_policy.resolve(db, "ai_knowledge")
    ext = att.ensure_ext(name, p.allowed_ext)
    if not data:
        raise BizException(R.GENERIC_PARAM, "文件为空")
    if len(data) > p.max_mb * 1024 * 1024:
        raise BizException(R.GENERIC_PARAM, f"文件超过大小上限 {p.max_mb}MB")
    att.verify_content(ext, data)
    old = attachment_of(db, e.id)
    if old is not None:
        # 旧件进回收站（不删盘），由回收站到期 / 彻底删除时清理
        att.soft_delete(db, old, user=user, module=DOMAIN)
    return att.create(
        db,
        domain=DOMAIN,
        data=data,
        file_name=name or "file",
        content_type="",
        uploader=user,
        storage_dir=STORAGE_DIR,
        owner_type=OWNER_ENTRY,
        owner_id=e.id,
        category="knowledge",
        ext=ext,
    )
