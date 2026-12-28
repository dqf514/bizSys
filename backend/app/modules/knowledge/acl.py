"""统一文件权限引擎（ACL）：应用于知识库文档/文件夹/空间、业务附件与未来 NAS 路径。

**单一真相表 = `kb_permission`**（不另建第二张 ACL 表，避免权限两份真相）：
- 资源类型 `resource_type`：`space` / `folder` / `document` / `attachment`（`sys_attachment`，
  `resource_key` 存附件 `domain`）/ `path`（NAS 目录路径前缀，`resource_key` 存规范化路径）；
- 细粒度能力（8 个）：`browse` 浏览目录 · `preview` 在线预览 · `download` 下载 · `upload` 上传/新建子项 ·
  `edit` 编辑/新版本 · `delete` 删除 · `share` 分享/外链 · `manage` 权限管理（隐含全部能力）。
  `actions` 为空时按原 `perm` 三档展开：`read`→浏览/预览/下载；`edit`→再加 上传/编辑；`manage`→全部。

## 判定规则（确定性，可溯源）

1. **超管**：拥有全部能力（系统超管语义与全站一致）。
2. **资源所有者（Owner）**：拥有 `owner_caps`（默认含 `manage`）且不受 Deny 影响 —— 防止所有者把自己锁死。
3. **显式拒绝 Deny（一票否决）**：作用于非 owner 主体时，任何链层匹配的 Deny 规则（含向下继承的祖先规则）
   声明了该能力 → 该能力为 False，优先于一切 Allow 与默认共享策略。
4. **显式允许 Allow（就近优先）**：沿继承链「自身 → 上级文件夹 → … → 空间」（或 NAS 路径「深层路径 → 父路径」）
   由近及远查找：某层匹配的规则里只要有一条 Allow 声明了该能力即生效；未声明该能力则继续往上级找。
5. **继承控制**：
   - 规则 `propagate = 0` 只在资源自身生效（不向下传给子目录/文件）；
   - 文件夹 `inherit_perm = 0`（独立权限）时，该文件夹**不读取上级文件夹与空间的 ACL 规则**。
6. **默认策略**：共享空间默认只读由企业设置 `filehub.shared_default_read` 控制；NAS `path` 资源默认拒绝
   （未配置 ACL 的路径默认无人可访问，最小权限原则）；业务附件基础权限由调用方传入（各域单据可见性），
   ACL 可在其上追加 Allow 或用 Deny 收紧。

兼容输出：`level` ∈ `0 / 1(read) / 2(edit) / 3(manage)` 供旧 `PERM_*` 校验零改动复用。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.knowledge import hub_config
from app.modules.knowledge.models import (
    PERM_EDIT,
    PERM_MANAGE,
    PERM_NAMES,
    PERM_READ,
    Document,
    Folder,
    Permission,
    Space,
)

CAP_BROWSE = "browse"
CAP_PREVIEW = "preview"
CAP_DOWNLOAD = "download"
CAP_UPLOAD = "upload"
CAP_EDIT = "edit"
CAP_DELETE = "delete"
CAP_SHARE = "share"
CAP_MANAGE = "manage"

CAPS: tuple[str, ...] = (
    CAP_BROWSE,
    CAP_PREVIEW,
    CAP_DOWNLOAD,
    CAP_UPLOAD,
    CAP_EDIT,
    CAP_DELETE,
    CAP_SHARE,
    CAP_MANAGE,
)
CAP_SET = frozenset(CAPS)

PRESET_ACTIONS: dict[str, frozenset[str]] = {
    "read": frozenset({CAP_BROWSE, CAP_PREVIEW, CAP_DOWNLOAD}),
    "edit": frozenset({CAP_BROWSE, CAP_PREVIEW, CAP_DOWNLOAD, CAP_UPLOAD, CAP_EDIT}),
    "manage": CAP_SET,
}

PERM_VALUES = ("read", "edit", "manage")
EFFECTS = ("allow", "deny")
SUBJECT_TYPES = ("user", "role", "dept")
RESOURCE_TYPES = ("space", "folder", "document", "attachment", "path")


@dataclass
class Evaluation:
    caps: frozenset[str]
    level: int
    trace: dict[str, dict]


def row_actions(row: Permission) -> frozenset[str]:
    raw = [x.strip() for x in (row.actions or "").split(",") if x.strip()]
    explicit = {x for x in raw if x in CAP_SET}
    if explicit:
        return CAP_SET if CAP_MANAGE in explicit else frozenset(explicit)
    return PRESET_ACTIONS.get(row.perm, PRESET_ACTIONS["read"])


def caps_to_level(caps: set[str] | frozenset[str]) -> int:
    if CAP_MANAGE in caps:
        return PERM_MANAGE
    if caps & {CAP_EDIT, CAP_UPLOAD}:
        return PERM_EDIT
    if caps & {CAP_BROWSE, CAP_PREVIEW, CAP_DOWNLOAD}:
        return PERM_READ
    return 0


def level_to_perm_name(level: int) -> str:
    return PERM_NAMES.get(level, "") if level else ""


def normalize_acl_path(raw: str) -> str:
    """规范化 NAS / 目录路径：反斜杠归一为正斜杠、折叠重复分隔符、去掉尾部 `/`。"""
    p = (raw or "").strip().replace("\\", "/")
    while "//" in p:
        p = p.replace("//", "/")
    if len(p) > 1:
        p = p.rstrip("/")
    return p


def path_chain(path: str) -> list[dict]:
    p = normalize_acl_path(path)
    if not p:
        return []
    parts = [seg for seg in p.split("/") if seg]
    leading = "/" if p.startswith("/") else ""
    prefixes: list[str] = []
    for i in range(1, len(parts) + 1):
        prefixes.append(leading + "/".join(parts[:i]))
    # 就近优先：自身在前，祖先在后
    out: list[dict] = []
    for idx, pref in enumerate(reversed(prefixes)):
        out.append({"rtype": "path", "rid": 0, "rkey": pref, "self_node": idx == 0, "label": pref})
    return out


def invalidate_cache(db: Session) -> None:
    db.info.pop("_acl_rules", None)


def _user_ctx(db: Session, user: Any) -> tuple[int | None, set[int], set[int], bool]:
    from app.core.deps import SUPER_ROLE, user_roles
    from app.modules.admin.models import UserDept, UserRole

    uid = getattr(user, "id", None) if user is not None else None
    cached = db.info.get("_acl_user_ctx")
    if cached is not None and cached[0] == uid:
        return cached[0], cached[1], cached[2], cached[3]
    role_ids: set[int] = set()
    dept_ids: set[int] = set()
    is_super = False
    if uid is not None:
        role_ids = {
            r[0]
            for r in db.execute(
                select(UserRole.role_id).where(UserRole.user_id == uid, UserRole.deleted == 0)
            ).all()
        }
        dept_ids = {
            r[0]
            for r in db.execute(
                select(UserDept.dept_id).where(UserDept.user_id == uid, UserDept.deleted == 0)
            ).all()
        }
        u_dept = getattr(user, "dept_id", None)
        if u_dept:
            dept_ids.add(u_dept)
        try:
            is_super = SUPER_ROLE in user_roles(user, db)
        except Exception:  # noqa: BLE001 —— 非标准 User 对象（测试替身）时按非超管处理
            is_super = SUPER_ROLE in (getattr(user, "role_codes", None) or [])
    ctx = (uid, role_ids, dept_ids, is_super)
    db.info["_acl_user_ctx"] = (uid, role_ids, dept_ids, is_super)
    return ctx


def _rules(db: Session) -> list[Permission]:
    rows = db.info.get("_acl_rules")
    if rows is None:
        rows = list(db.scalars(select(Permission).where(Permission.deleted == 0)).all())
        db.info["_acl_rules"] = rows
    return rows


def _subject_match(row: Permission, ctx: tuple) -> bool:
    _, role_ids, dept_ids, _ = ctx
    if row.is_external:
        return False
    uid = ctx[0]
    if row.subject_type == "user":
        return uid is not None and row.subject_id == uid
    if row.subject_type == "role":
        return bool(row.subject_id) and row.subject_id in role_ids
    if row.subject_type == "dept":
        return bool(row.subject_id) and row.subject_id in dept_ids
    return False


def _entry_match(row: Permission, entry: dict) -> bool:
    if row.resource_type != entry["rtype"]:
        return False
    if int(row.resource_id or 0) != int(entry.get("rid") or 0):
        return False
    if (row.resource_key or "") != (entry.get("rkey") or ""):
        return False
    if not entry["self_node"] and int(row.propagate if row.propagate is not None else 1) != 1:
        return False
    return True


def _rule_label(row: Permission) -> str:
    subj = {"user": "用户", "role": "角色", "dept": "部门"}.get(row.subject_type, row.subject_type)
    name = row.subject_name or str(row.subject_id)
    kind = "拒绝" if row.effect == "deny" else "允许"
    return f"{subj}「{name}」· {kind}"


def evaluate(
    db: Session,
    user: Any,
    chain: list[dict],
    *,
    owner_caps: set[str] | frozenset[str] = frozenset(),
    editor_caps: set[str] | frozenset[str] = frozenset(),
    default_caps: set[str] | frozenset[str] | None = None,
) -> Evaluation:
    ctx = _user_ctx(db, user)
    _, _, _, is_super = ctx
    default_set = frozenset(default_caps or frozenset())

    if is_super:
        trace = {
            cap: {"allowed": True, "source": "super", "sourceLabel": "超级管理员", "ruleId": 0, "inherited": False}
            for cap in CAPS
        }
        return Evaluation(frozenset(CAP_SET), PERM_MANAGE, trace)

    now = datetime.now()
    rows = [r for r in _rules(db) if r.expire_at is None or r.expire_at > now]
    pairs: list[tuple[Permission, dict]] = []
    for entry in chain:
        for row in rows:
            if _subject_match(row, ctx) and _entry_match(row, entry):
                pairs.append((row, entry))

    caps: set[str] = set()
    trace: dict[str, dict] = {}
    is_owner = bool(owner_caps)
    for cap in CAPS:
        # 1) 显式拒绝（owner 豁免防死锁）
        if not is_owner:
            denied = next(((r, e) for r, e in pairs if r.effect == "deny" and cap in row_actions(r)), None)
            if denied is not None:
                r, e = denied
                trace[cap] = {
                    "allowed": False,
                    "source": "deny",
                    "sourceLabel": _rule_label(r),
                    "ruleId": r.id,
                    "viaLabel": e["label"],
                    "inherited": not e["self_node"],
                }
                continue
        # 2) 所有者默认权限
        if cap in owner_caps:
            caps.add(cap)
            trace[cap] = {
                "allowed": True,
                "source": "owner",
                "sourceLabel": "资源所有者",
                "ruleId": 0,
                "inherited": False,
            }
            continue
        # 3) 文档显式编辑者（editor_ids 兼容）
        if cap in editor_caps:
            caps.add(cap)
            trace[cap] = {
                "allowed": True,
                "source": "editor_list",
                "sourceLabel": "文档指定编辑者",
                "ruleId": 0,
                "inherited": False,
            }
            continue
        # 4) 显式允许（就近优先）
        allowed_pair = next(
            ((r, e) for r, e in pairs if r.effect != "deny" and cap in row_actions(r)),
            None,
        )
        if allowed_pair is not None:
            r, e = allowed_pair
            caps.add(cap)
            trace[cap] = {
                "allowed": True,
                "source": "allow",
                "sourceLabel": _rule_label(r),
                "ruleId": r.id,
                "viaLabel": e["label"],
                "inherited": not e["self_node"],
            }
            continue
        # 5) 默认策略（如共享空间默认只读）
        if cap in default_set:
            caps.add(cap)
            trace[cap] = {
                "allowed": True,
                "source": "default",
                "sourceLabel": "共享空间默认策略",
                "ruleId": 0,
                "inherited": True,
            }
            continue
        trace[cap] = {
            "allowed": False,
            "source": "none",
            "sourceLabel": "无匹配授权规则",
            "ruleId": 0,
            "inherited": False,
        }

    return Evaluation(frozenset(caps), caps_to_level(caps), trace)


# ---------------- 继承链构造 ----------------


def space_chain(db: Session, space: Space) -> list[dict]:
    return [{"rtype": "space", "rid": space.id, "rkey": "", "self_node": True, "label": space.name}]


def _folder_ancestors_entries(db: Session, folder: Folder) -> tuple[list[dict], int | None]:
    """文件夹自身起向上一路收集（含文件夹自身的 `inherit_perm` 截断判断），返回 (entries, space_id 或 None)。"""
    entries: list[dict] = []
    cur: Folder | None = folder
    guard = 0
    cut = False
    while cur and not cur.deleted and guard < 30:
        guard += 1
        entries.append({"rtype": "folder", "rid": cur.id, "rkey": "", "self_node": False, "label": cur.name})
        if int(cur.inherit_perm if cur.inherit_perm is not None else 1) == 0:
            cut = True
            break
        cur = db.get(Folder, cur.parent_id) if cur.parent_id else None
    return entries, (None if cut else folder.space_id)


def folder_chain(db: Session, folder: Folder) -> list[dict]:
    fentries, space_id = _folder_ancestors_entries(db, folder)
    chain = []
    for i, e in enumerate(fentries):
        chain.append({**e, "self_node": i == 0})
    if space_id is not None:
        space = db.get(Space, space_id)
        chain.append(
            {
                "rtype": "space",
                "rid": space_id,
                "rkey": "",
                "self_node": False,
                "label": space.name if space else str(space_id),
            }
        )
    return chain


def doc_chain(db: Session, doc: Document) -> list[dict]:
    chain: list[dict] = [
        {"rtype": "document", "rid": doc.id, "rkey": "", "self_node": True, "label": doc.title}
    ]
    space_id = doc.space_id
    if doc.folder_id:
        folder = db.get(Folder, doc.folder_id)
        if folder and not folder.deleted:
            fentries, space_id = _folder_ancestors_entries(db, folder)
            chain.extend({**e, "self_node": False} for e in fentries)
            if space_id is None:
                return chain  # 文件夹独立权限：不继承空间
    space = db.get(Space, space_id) if space_id else None
    if space and not space.deleted:
        chain.append({"rtype": "space", "rid": space.id, "rkey": "", "self_node": False, "label": space.name})
    return chain


# ---------------- 各类型求值 ----------------


def evaluate_space(db: Session, user: Any, space: Space) -> Evaluation:
    uid = getattr(user, "id", None)
    owner_caps = PRESET_ACTIONS["manage"] if (uid is not None and space.owner_id == uid) else frozenset()
    default_caps = (
        PRESET_ACTIONS["read"]
        if (space.type == "shared" and space.deleted == 0 and hub_config.shared_default_read(db))
        else frozenset()
    )
    return evaluate(db, user, space_chain(db, space), owner_caps=owner_caps, default_caps=default_caps)


def evaluate_folder(db: Session, user: Any, folder: Folder) -> Evaluation:
    space = db.get(Space, folder.space_id)
    uid = getattr(user, "id", None)
    is_owner = space is not None and space.deleted == 0 and uid is not None and space.owner_id == uid
    default_caps = frozenset()
    if space is not None and space.deleted == 0 and space.type == "shared" and hub_config.shared_default_read(db):
        # 若上级继承未被切断（chain 中含 space），才应用空间默认只读
        chain = folder_chain(db, folder)
        if any(e["rtype"] == "space" for e in chain):
            default_caps = PRESET_ACTIONS["read"]
    else:
        chain = folder_chain(db, folder)
    return evaluate(
        db,
        user,
        chain,
        owner_caps=PRESET_ACTIONS["manage"] if is_owner else frozenset(),
        default_caps=default_caps,
    )


def evaluate_document(db: Session, user: Any, doc: Document) -> Evaluation:
    uid = getattr(user, "id", None)
    owner_caps = PRESET_ACTIONS["manage"] if (uid is not None and doc.owner_id == uid) else frozenset()
    editor_ids = {int(x) for x in (doc.editor_ids or "").split(",") if x.strip().isdigit()}
    editor_caps = PRESET_ACTIONS["edit"] if (uid is not None and uid in editor_ids) else frozenset()
    chain = doc_chain(db, doc)
    default_caps = frozenset()
    if any(e["rtype"] == "space" and e.get("label") for e in chain):
        space = db.get(Space, doc.space_id)
        if space and space.deleted == 0 and space.type == "shared" and hub_config.shared_default_read(db):
            default_caps = PRESET_ACTIONS["read"]
    return evaluate(
        db,
        user,
        chain,
        owner_caps=owner_caps,
        editor_caps=editor_caps,
        default_caps=default_caps,
    )


def evaluate_attachment(
    db: Session,
    user: Any,
    att_row: Any,
    *,
    base_caps: set[str] | frozenset[str] = frozenset(),
) -> Evaluation:
    """统一附件（`sys_attachment`）：`base_caps` 为各业务域自身查看权限给出的基础能力，ACL 可追加或 Deny 收紧。"""
    uid = getattr(user, "id", None)
    is_owner = uid is not None and att_row.uploader_id == uid
    chain = [
        {
            "rtype": "attachment",
            "rid": att_row.id,
            "rkey": att_row.domain,
            "self_node": True,
            "label": att_row.file_name,
        }
    ]
    default = frozenset(base_caps) | (PRESET_ACTIONS["read"] if is_owner else frozenset())
    return evaluate(db, user, chain, owner_caps=frozenset(), default_caps=default)


def evaluate_path(db: Session, user: Any, path: str) -> Evaluation:
    """NAS 目录路径（预置）：无显式规则默认无权（最小权限），配了 `path` ACL 后按前缀继承。"""
    return evaluate(db, user, path_chain(path))


# ---------------- 权限校验 ----------------


def assert_caps(ev: Evaluation, *need: str, msg: str = "") -> Evaluation:
    missing = [c for c in need if c not in ev.caps]
    if missing:
        raise BizException(R.KNOWLEDGE_PERMISSION_DENIED, msg or "没有该资源的操作权限")
    return ev


def assert_doc_perm(db: Session, user: Any, doc: Document, need_level: int) -> Evaluation:
    ev = evaluate_document(db, user, doc)
    if ev.level < need_level:
        raise BizException(R.KNOWLEDGE_PERMISSION_DENIED)
    return ev


def assert_doc_caps(db: Session, user: Any, doc: Document, *caps: str, any_of: bool = False) -> Evaluation:
    ev = evaluate_document(db, user, doc)
    ok = (set(ev.caps) & set(caps)) if any_of else all(c in ev.caps for c in caps)
    if not ok:
        raise BizException(R.KNOWLEDGE_PERMISSION_DENIED)
    return ev


# ---------------- 列表可见范围（SQL 下推 + Deny 排除） ----------------


def _folder_descendant_ids(db: Session, folder_id: int) -> set[int]:
    rows = db.execute(select(Folder.id, Folder.parent_id).where(Folder.deleted == 0)).all()
    children: dict[int, list[int]] = {}
    for fid, pid in rows:
        if pid is not None:
            children.setdefault(int(pid), []).append(int(fid))
    out = {int(folder_id)}
    stack = [int(folder_id)]
    while stack:
        cur = stack.pop()
        for child in children.get(cur, []):
            if child not in out:
                out.add(child)
                stack.append(child)
    return out


def visible_kb_scope(db: Session, user: Any) -> dict:
    """当前用户在知识库空间的 SQL 可见范围与 Deny 排除集合。"""
    ctx = _user_ctx(db, user)
    uid, _, _, is_super = ctx
    now = datetime.now()
    doc_ids: set[int] = set()
    folder_ids: set[int] = set()
    space_ids: set[int] = set()
    deny_docs: set[int] = set()
    deny_folder_tree: set[int] = set()
    deny_folder_self: set[int] = set()
    deny_spaces: set[int] = set()

    shared_all = True if is_super else hub_config.shared_default_read(db)

    for row in _rules(db):
        if row.expire_at and row.expire_at < now:
            continue
        if not _subject_match(row, ctx):
            continue
        acts = row_actions(row)
        has_browse = bool(acts & {CAP_BROWSE})
        if row.effect == "deny":
            if has_browse:
                if row.resource_type == "document":
                    deny_docs.add(int(row.resource_id))
                elif row.resource_type == "folder":
                    if int(row.propagate if row.propagate is not None else 1) == 1:
                        deny_folder_tree |= _folder_descendant_ids(db, int(row.resource_id))
                    else:
                        deny_folder_self.add(int(row.resource_id))
                elif row.resource_type == "space":
                    if int(row.propagate if row.propagate is not None else 1) == 1:
                        deny_spaces.add(int(row.resource_id))
            continue
        if row.resource_type == "document" and acts & PRESET_ACTIONS["read"]:
            doc_ids.add(int(row.resource_id))
        elif row.resource_type == "folder" and acts & PRESET_ACTIONS["read"]:
            folder_ids.add(int(row.resource_id))
        elif row.resource_type == "space" and acts & PRESET_ACTIONS["read"]:
            space_ids.add(int(row.resource_id))

    shared_space_ids = {
        s.id
        for s in db.scalars(select(Space).where(Space.deleted == 0, Space.type == "shared")).all()
    }
    if shared_all:
        space_ids |= shared_space_ids

    return {
        "docIds": doc_ids,
        "folderIds": folder_ids,
        "spaceIds": space_ids,
        "ownerId": uid,
        "deniedDocIds": deny_docs,
        "deniedFolderTreeIds": deny_folder_tree,
        "deniedFolderSelfIds": deny_folder_self,
        "deniedSpaceIds": deny_spaces,
        "sharedDefaultRead": shared_all,
    }


def visible_doc_sql_where(db: Session, user: Any):
    from sqlalchemy import false, or_

    scope = visible_kb_scope(db, user)
    ors = []
    if scope["spaceIds"]:
        ors.append(Document.space_id.in_(scope["spaceIds"]))
    if scope["ownerId"] is not None:
        ors.append(Document.owner_id == scope["ownerId"])
    if scope["docIds"]:
        ors.append(Document.id.in_(scope["docIds"]))
    if scope["folderIds"]:
        ors.append(Document.folder_id.in_(scope["folderIds"]))
    stmt = or_(*ors) if ors else false()
    uid = scope["ownerId"]

    def _excl(col, ids: set[int]):
        if not ids:
            return false()
        cond = col.in_(ids)
        if uid is not None:
            cond = cond & (Document.owner_id != uid)
        return cond

    stmt = stmt & ~_excl(Document.id, scope["deniedDocIds"])
    stmt = stmt & ~_excl(Document.folder_id, scope["deniedFolderTreeIds"])
    stmt = stmt & ~_excl(Document.space_id, scope["deniedSpaceIds"])
    return stmt, scope


def space_visible_list(db: Session, user: Any) -> list[Space]:
    from sqlalchemy import or_

    uid = getattr(user, "id", None)
    scope = visible_kb_scope(db, user)
    stmt = select(Space).where(Space.deleted == 0, Space.status == "enabled")
    conds = []
    if uid is not None:
        conds.append(Space.owner_id == uid)
    if scope["spaceIds"]:
        conds.append(Space.id.in_(scope["spaceIds"]))
    stmt = stmt.where(or_(*conds) if conds else False)
    rows = list(db.scalars(stmt.order_by(Space.pinned.desc(), Space.type, Space.id)).all())
    out = []
    for s in rows:
        ev = evaluate_space(db, user, s)
        if ev.caps & {CAP_BROWSE, CAP_PREVIEW, CAP_DOWNLOAD} or s.owner_id == uid:
            out.append(s)
    return out


__all__ = [
    "CAPS",
    "CAP_BROWSE",
    "CAP_PREVIEW",
    "CAP_DOWNLOAD",
    "CAP_UPLOAD",
    "CAP_EDIT",
    "CAP_DELETE",
    "CAP_SHARE",
    "CAP_MANAGE",
    "PRESET_ACTIONS",
    "PERM_VALUES",
    "EFFECTS",
    "SUBJECT_TYPES",
    "RESOURCE_TYPES",
    "Evaluation",
    "row_actions",
    "caps_to_level",
    "level_to_perm_name",
    "normalize_acl_path",
    "invalidate_cache",
    "evaluate",
    "evaluate_space",
    "evaluate_folder",
    "evaluate_document",
    "evaluate_attachment",
    "evaluate_path",
    "assert_caps",
    "assert_doc_perm",
    "assert_doc_caps",
    "visible_kb_scope",
    "visible_doc_sql_where",
    "space_visible_list",
]
