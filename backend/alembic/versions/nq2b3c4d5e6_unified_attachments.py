"""全站统一附件：7 套独立实现收敛为一张 `sys_attachment`

Revision ID: nq2b3c4d5e6
Revises: np2b3c4d5e6
Create Date: 2026-12-13

手写迁移（不 autogenerate，避免误删既有索引/列）。

此前 7 个域各自实现附件：合同 `ctr_contract_attachment`、往来单位 `crm_partner_attachment`、
报告 `rpt_file`、OA `oa_attachment`、反馈 `fb_attachment`、知识库 `kb_file`、
AI 知识库 `ai_knowledge.attachment_path/name`（路径列）。校验强度、删除语义、下载响应头、
归属鉴权四套口径互不一致。本迁移建 `sys_attachment` 并把存量行**按域原 id** 搬过去
（存量 id 已被 `oa_instance.data` JSON、`rpt_report.file_id/pdf_file_id`、`kb_document.file_id`、
`kb_version.file_id`、`crm_customer.license_file_id` 引用，重排 id 等于要求同步改写引用），
校验行数一致后删掉 7 张旧表与 2 个列。

**复合主键 `(domain, id)`**：`id` 仍是自增列，迁移回填显式写 id，计数器自动越过存量最大值。
物理列序必须是 `PRIMARY KEY (id, domain)` —— MySQL 要求自增列是某个索引的**首列**，
复合主键里把 id 排第二会直接报 1075（`Incorrect table definition`）。

**归属是多态列**（`owner_type`/`owner_id` + `ref_type`/`ref_id`），不建外键 ——
外键会让回收站的 `_purge_children` 反向扫描、把 7 个域绑死在一张表上；
合同 / 客户 / 文档的「删父即删附件」由各域注册的回收站钩子承担。

存储路径口径：`storage_dir` = `uploads` 下的子目录，`storage_name` = 磁盘文件名。
Windows 上 `str(Path("contract") / uuid)` 会写成 `contract\\uuid`，回填时统一把 `\\` 归一成 `/`。
"""

import re

import sqlalchemy as sa

from alembic import op

revision = "nq2b3c4d5e6"
down_revision = "np2b3c4d5e6"
branch_labels = None
depends_on = None

#: 统一附件的存储名守卫（与 `app/common/attachments.py::STORAGE_NAME_RE` 一致）
STORAGE_NAME_RE = re.compile(r"[a-f0-9]{32}(?:\.[a-z0-9]{1,8})?")

#: (旧表, 域, 默认 uploads 子目录)
LEGACY_TABLES = (
    ("ctr_contract_attachment", "contract", "contract"),
    ("crm_partner_attachment", "partner", "partner"),
    ("rpt_file", "report", "report"),
    ("oa_attachment", "oa", "oa"),
    ("fb_attachment", "feedback", "feedback"),
    ("kb_file", "knowledge", "knowledge"),
)

_INSERT = sa.text(
    """
    INSERT INTO sys_attachment (
        domain, id, owner_type, owner_id, ref_type, ref_id,
        uploader_id, uploader_name, file_name, ext, content_type, size,
        storage_dir, storage_name, sha256, category, remark, sort_no, extra,
        create_time, create_by, update_time, update_by, version, deleted
    ) VALUES (
        :domain, :id, :owner_type, :owner_id, :ref_type, :ref_id,
        :uploader_id, :uploader_name, :file_name, :ext, :content_type, :size,
        :storage_dir, :storage_name, :sha256, :category, :remark, :sort_no, :extra,
        :create_time, :create_by, :update_time, :update_by, :version, :deleted
    )
    """
)


def _split_path(rel: str, default_dir: str) -> tuple[str, str]:
    """`contract\\abc` / `contract/abc` / `abc` → (`contract`, `abc`)。"""
    raw = (rel or "").replace("\\", "/").strip().lstrip("./")
    directory, _, name = raw.rpartition("/")
    return (directory or default_dir, name or raw)


def _ext_of(file_name: str, fallback: str = "") -> str:
    name = (file_name or "").replace("\\", "/").rsplit("/", 1)[-1]
    return (name.rsplit(".", 1)[-1].lower() if "." in name else fallback)[:16]


def _has_table(bind, name: str) -> bool:
    return sa.inspect(bind).has_table(name)


def _has_column(bind, table: str, column: str) -> bool:
    return any(c["name"] == column for c in sa.inspect(bind).get_columns(table))


def _rows(bind, sql: str) -> list[dict]:
    return [dict(r) for r in bind.execute(sa.text(sql)).mappings().all()]


def upgrade() -> None:
    bind = op.get_bind()

    op.create_table(
        "sys_attachment",
        sa.Column("domain", sa.String(32), nullable=False, comment="域（= 主键第一列，也是 uploads 默认子目录）"),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="域内 id（按域保留存量 id）"),
        sa.Column("owner_type", sa.String(32), nullable=False, server_default="", comment="多态归属类型"),
        sa.Column("owner_id", sa.BigInteger(), nullable=True, comment="多态归属 id"),
        sa.Column("ref_type", sa.String(32), nullable=False, server_default="", comment="二级引用类型"),
        sa.Column("ref_id", sa.BigInteger(), nullable=True, comment="二级引用 id"),
        sa.Column("uploader_id", sa.BigInteger(), nullable=True, comment="上传人 id"),
        sa.Column("uploader_name", sa.String(64), nullable=False, server_default="", comment="上传人姓名"),
        sa.Column("file_name", sa.String(255), nullable=False, comment="原始文件名（已去路径）"),
        sa.Column("ext", sa.String(16), nullable=False, server_default="", comment="扩展名（小写）"),
        sa.Column("content_type", sa.String(128), nullable=False, server_default="", comment="MIME"),
        sa.Column("size", sa.BigInteger(), nullable=False, server_default="0", comment="字节数"),
        sa.Column("storage_dir", sa.String(64), nullable=False, server_default="", comment="uploads 下的子目录"),
        sa.Column("storage_name", sa.String(128), nullable=False, server_default="", comment="磁盘文件名"),
        sa.Column("sha256", sa.String(64), nullable=False, server_default="", comment="内容哈希"),
        sa.Column("category", sa.String(32), nullable=False, server_default="", comment="域内分类"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="说明"),
        sa.Column("sort_no", sa.Integer(), nullable=False, server_default="0", comment="展示顺序"),
        sa.Column("extra", sa.Text(), nullable=True, comment="域内扩展（JSON 文本；TEXT 不能带 DEFAULT）"),
        sa.Column("create_time", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("create_by", sa.BigInteger(), nullable=True),
        sa.Column("update_time", sa.DateTime(), nullable=True),
        sa.Column("update_by", sa.BigInteger(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("deleted", sa.Integer(), nullable=False, server_default="0"),
        # 主键列序必须是 (id, domain)：MySQL 要求自增列是某个索引的**首列**，
        # 复合主键里 id 排第二会直接报 1075（与 SQLAlchemy create_all 产出的列序一致）。
        sa.PrimaryKeyConstraint("id", "domain", name="pk_sys_attachment"),
        mysql_charset="utf8mb4",
    )
    # 单列 id 索引（模型里声明，autogenerate 才不会认为漂移）
    op.create_index("ix_sys_attachment_id", "sys_attachment", ["id"])
    op.create_index("ix_sys_attachment_owner", "sys_attachment", ["domain", "owner_type", "owner_id"])
    op.create_index("ix_sys_attachment_ref", "sys_attachment", ["domain", "ref_type", "ref_id"])
    op.create_index("ix_sys_attachment_uploader", "sys_attachment", ["uploader_id"])
    op.create_index("ix_sys_attachment_storage", "sys_attachment", ["storage_dir", "storage_name"])

    user_names = {int(r["id"]): (r["name"] or "") for r in _rows(bind, "SELECT id, name FROM sys_user")}
    expected: dict[str, int] = {}
    bad_names = 0

    def emit(domain: str, row: dict) -> None:
        nonlocal bad_names
        explicit_name = (row.get("storage_name") or "").replace("\\", "/").rsplit("/", 1)[-1]
        if explicit_name:
            storage_dir, storage_name = (row.get("storage_dir") or domain), explicit_name
        else:
            storage_dir, storage_name = _split_path(row.get("storage_dir") or "", domain)
        if not STORAGE_NAME_RE.fullmatch(storage_name):
            bad_names += 1
        uploader_id = row.get("uploader_id")
        bind.execute(
            _INSERT,
            {
                "domain": domain,
                "id": int(row["id"]),
                "owner_type": row.get("owner_type") or "",
                "owner_id": row.get("owner_id"),
                "ref_type": row.get("ref_type") or "",
                "ref_id": row.get("ref_id"),
                "uploader_id": uploader_id,
                "uploader_name": (user_names.get(int(uploader_id), "") if uploader_id else "")[:64],
                "file_name": (row.get("file_name") or "file")[:255],
                "ext": row.get("ext") or _ext_of(row.get("file_name") or ""),
                "content_type": (row.get("content_type") or "application/octet-stream")[:128],
                "size": int(row.get("size") or 0),
                "storage_dir": storage_dir[:64],
                "storage_name": storage_name[:128],
                "sha256": (row.get("sha256") or "")[:64],
                "category": (row.get("category") or "")[:32],
                "remark": (row.get("remark") or "")[:500],
                "sort_no": int(row.get("sort_no") or 0),
                "extra": row.get("extra"),
                "create_time": row.get("create_time"),
                "create_by": row.get("create_by"),
                "update_time": row.get("update_time"),
                "update_by": row.get("update_by"),
                "version": int(row.get("version") or 0),
                "deleted": int(row.get("deleted") or 0),
            },
        )
        expected[domain] = expected.get(domain, 0) + 1

    # 1) 合同附件
    if _has_table(bind, "ctr_contract_attachment"):
        for r in _rows(
            bind,
            """
            SELECT id, contract_id, file_name, category, size, content_type, path,
                   create_time, create_by, update_time, update_by, version, deleted
            FROM ctr_contract_attachment
            """,
        ):
            r["storage_dir"] = r.pop("path")
            r["owner_type"], r["owner_id"] = "contract", r.pop("contract_id")
            emit("contract", r)

    # 2) 往来单位附件
    if _has_table(bind, "crm_partner_attachment"):
        for r in _rows(
            bind,
            """
            SELECT id, customer_id, category, file_name, size, content_type, path, remark,
                   create_time, create_by, update_time, update_by, version, deleted
            FROM crm_partner_attachment
            """,
        ):
            r["storage_dir"] = r.pop("path")
            r["owner_type"], r["owner_id"] = "customer", r.pop("customer_id")
            emit("partner", r)

    # 3) 报告文件（原件 / 转换 PDF / 签章 PDF 都归到报告单上）
    if _has_table(bind, "rpt_file"):
        owner_of: dict[int, tuple[int, str]] = {}
        for r in _rows(bind, "SELECT id, file_id, pdf_file_id, status FROM rpt_report"):
            if r.get("file_id"):
                owner_of[int(r["file_id"])] = (int(r["id"]), "source")
            if r.get("pdf_file_id"):
                cat = "sealed" if r.get("status") == "sealed" else "pdf"
                owner_of.setdefault(int(r["pdf_file_id"]), (int(r["id"]), cat))
        for r in _rows(
            bind,
            """
            SELECT id, file_name, size, content_type, path,
                   create_time, create_by, update_time, update_by, version, deleted
            FROM rpt_file
            """,
        ):
            r["storage_dir"] = r.pop("path")
            owner = owner_of.get(int(r["id"]))
            r["owner_type"] = "report" if owner else ""
            r["owner_id"] = owner[0] if owner else None
            r["category"] = owner[1] if owner else ""
            emit("report", r)

    # 4) OA 附件（storage_name 不带目录，目录固定 `oa`）
    if _has_table(bind, "oa_attachment"):
        for r in _rows(
            bind,
            """
            SELECT id, storage_name, file_name, content_type, size, uploader_id, instance_id,
                   create_time, create_by, update_time, update_by, version, deleted
            FROM oa_attachment
            """,
        ):
            name = (r.pop("storage_name") or "").replace("\\", "/").rsplit("/", 1)[-1]
            r["storage_dir"] = "oa"
            r["storage_name"] = name
            r["owner_type"] = "oa_instance" if r.get("instance_id") else ""
            r["owner_id"] = r.pop("instance_id")
            emit("oa", r)

    # 5) 反馈截图（回复截图写二级引用）
    if _has_table(bind, "fb_attachment"):
        for r in _rows(
            bind,
            """
            SELECT id, storage_name, file_name, content_type, size, uploader_id,
                   feedback_id, reply_id, sort_no,
                   create_time, create_by, update_time, update_by, version, deleted
            FROM fb_attachment
            """,
        ):
            name = (r.pop("storage_name") or "").replace("\\", "/").rsplit("/", 1)[-1]
            r["storage_dir"] = "feedback"
            r["storage_name"] = name
            r["owner_type"] = "feedback" if r.get("feedback_id") else ""
            r["owner_id"] = r.pop("feedback_id")
            reply_id = r.pop("reply_id")
            r["ref_type"] = "feedback_reply" if reply_id else ""
            r["ref_id"] = reply_id
            emit("feedback", r)

    # 6) 知识库文件（优先挂当前文档，其次挂历史版本）
    if _has_table(bind, "kb_file"):
        owner_of = {}
        for r in _rows(bind, "SELECT file_id, id FROM kb_version WHERE file_id IS NOT NULL"):
            owner_of[int(r["file_id"])] = int(r["id"])
        for r in _rows(bind, "SELECT file_id, id FROM kb_document WHERE file_id IS NOT NULL"):
            owner_of[int(r["file_id"])] = int(r["id"])
        for r in _rows(
            bind,
            """
            SELECT id, file_name, ext, size, path, content_type, sha256,
                   create_time, create_by, update_time, update_by, version, deleted
            FROM kb_file
            """,
        ):
            r["storage_dir"] = r.pop("path")
            owner = owner_of.get(int(r["id"]))
            r["owner_type"] = "kb_document" if owner else ""
            r["owner_id"] = owner
            r["category"] = "document"
            emit("knowledge", r)

    # 7) AI 知识库条目附件（路径列 → 行）
    if _has_table(bind, "ai_knowledge") and _has_column(bind, "ai_knowledge", "attachment_path"):
        for r in _rows(
            bind,
            """
            SELECT id, attachment_path, attachment_name,
                   create_time, create_by, update_time, update_by, version, deleted
            FROM ai_knowledge
            WHERE attachment_path IS NOT NULL AND attachment_path <> ''
            """,
        ):
            r["storage_dir"] = r.pop("attachment_path")
            r["file_name"] = r.pop("attachment_name") or "file"
            r["owner_type"], r["owner_id"] = "ai_knowledge", int(r["id"])
            r["category"] = "knowledge"
            emit("ai", r)

    # 校验：每个域搬过来的行数必须与新表一致（不一致说明有唯一键撞车 / 漏行）
    for domain, count in expected.items():
        actual = bind.execute(
            sa.text("SELECT COUNT(*) FROM sys_attachment WHERE domain = :d"), {"d": domain}
        ).scalar_one()
        if int(actual) != count:
            raise RuntimeError(f"统一附件回填行数不一致：domain={domain} 期望 {count} 实际 {actual}")
    if bad_names:
        print(f"[nq2b3c4d5e6] 警告：{bad_names} 行存量存储名不符合 uuid 守卫（下载会报「附件文件不存在」）")

    # 删旧表 / 旧列
    for table, _domain, _dir in LEGACY_TABLES:
        if _has_table(bind, table):
            op.drop_table(table)
    if _has_column(bind, "ai_knowledge", "attachment_path"):
        op.drop_column("ai_knowledge", "attachment_path")
    if _has_column(bind, "ai_knowledge", "attachment_name"):
        op.drop_column("ai_knowledge", "attachment_name")


def _legacy_table(name: str) -> sa.Table:
    """按旧模型重建表结构（downgrade 用）。"""
    base = [
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("create_time", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("create_by", sa.BigInteger(), nullable=True),
        sa.Column("update_time", sa.DateTime(), nullable=True),
        sa.Column("update_by", sa.BigInteger(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("deleted", sa.Integer(), nullable=False, server_default="0"),
    ]
    if name == "ctr_contract_attachment":
        cols = [
            sa.Column("contract_id", sa.BigInteger(), nullable=False),
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("category", sa.String(32), nullable=False, server_default="other"),
            sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("content_type", sa.String(128), nullable=False, server_default=""),
            sa.Column("path", sa.String(255), nullable=False),
        ]
    elif name == "crm_partner_attachment":
        cols = [
            sa.Column("customer_id", sa.BigInteger(), nullable=False),
            sa.Column("category", sa.String(32), nullable=False, server_default="other"),
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("content_type", sa.String(128), nullable=False, server_default=""),
            sa.Column("path", sa.String(255), nullable=False),
            sa.Column("remark", sa.String(500), nullable=False, server_default=""),
        ]
    elif name == "rpt_file":
        cols = [
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("content_type", sa.String(128), nullable=False, server_default=""),
            sa.Column("path", sa.String(255), nullable=False),
        ]
    elif name == "oa_attachment":
        cols = [
            sa.Column("storage_name", sa.String(64), nullable=False),
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("content_type", sa.String(128), nullable=False, server_default="application/octet-stream"),
            sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("uploader_id", sa.BigInteger(), nullable=False),
            sa.Column("instance_id", sa.BigInteger(), nullable=True),
        ]
    elif name == "fb_attachment":
        cols = [
            sa.Column("storage_name", sa.String(64), nullable=False),
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("content_type", sa.String(128), nullable=False, server_default="application/octet-stream"),
            sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("uploader_id", sa.BigInteger(), nullable=False),
            sa.Column("feedback_id", sa.BigInteger(), nullable=True),
            sa.Column("reply_id", sa.BigInteger(), nullable=True),
            sa.Column("sort_no", sa.Integer(), nullable=False, server_default="0"),
        ]
    else:  # kb_file
        cols = [
            sa.Column("file_name", sa.String(255), nullable=False, server_default=""),
            sa.Column("ext", sa.String(32), nullable=False, server_default=""),
            sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("path", sa.String(255), nullable=False, server_default=""),
            sa.Column("content_type", sa.String(128), nullable=False, server_default=""),
            sa.Column("sha256", sa.String(64), nullable=False, server_default=""),
        ]
    return sa.Table(name, sa.MetaData(), *(base + cols), sa.PrimaryKeyConstraint("id"), mysql_charset="utf8mb4")


def downgrade() -> None:
    """回滚：重建 7 张旧表 / 2 个列并把行搬回去。

    id 按域原样保留，所以 `rpt_report.file_id` / `kb_document.file_id` / `oa_instance.data`
    里的引用在回滚后依然指向同一行。文件本身不动（路径口径两边一致）。
    """
    bind = op.get_bind()
    op.add_column("ai_knowledge", sa.Column("attachment_path", sa.String(255), nullable=False, server_default=""))
    op.add_column("ai_knowledge", sa.Column("attachment_name", sa.String(255), nullable=False, server_default=""))

    for table, domain, _dir in LEGACY_TABLES:
        if _has_table(bind, table):
            continue
        tbl = _legacy_table(table)
        tbl.create(bind=bind)
        rows = [
            dict(r)
            for r in bind.execute(sa.text("SELECT * FROM sys_attachment WHERE domain = :d"), {"d": domain}).mappings().all()
        ]
        for r in rows:
            path = f"{r['storage_dir']}/{r['storage_name']}"
            common = {
                "id": int(r["id"]),
                "create_time": r["create_time"],
                "create_by": r["create_by"],
                "update_time": r["update_time"],
                "update_by": r["update_by"],
                "version": int(r["version"] or 0),
                "deleted": int(r["deleted"] or 0),
            }
            if table == "ctr_contract_attachment":
                payload = {
                    **common,
                    "contract_id": r["owner_id"] or 0,
                    "file_name": r["file_name"],
                    "category": r["category"] or "other",
                    "size": r["size"],
                    "content_type": r["content_type"],
                    "path": path,
                }
            elif table == "crm_partner_attachment":
                payload = {
                    **common,
                    "customer_id": r["owner_id"] or 0,
                    "category": r["category"] or "other",
                    "file_name": r["file_name"],
                    "size": r["size"],
                    "content_type": r["content_type"],
                    "path": path,
                    "remark": r["remark"],
                }
            elif table == "rpt_file":
                payload = {
                    **common,
                    "file_name": r["file_name"],
                    "size": r["size"],
                    "content_type": r["content_type"],
                    "path": path,
                }
            elif table == "oa_attachment":
                payload = {
                    **common,
                    "storage_name": r["storage_name"],
                    "file_name": r["file_name"],
                    "content_type": r["content_type"],
                    "size": r["size"],
                    "uploader_id": r["uploader_id"] or 0,
                    "instance_id": r["owner_id"],
                }
            elif table == "fb_attachment":
                payload = {
                    **common,
                    "storage_name": r["storage_name"],
                    "file_name": r["file_name"],
                    "content_type": r["content_type"],
                    "size": r["size"],
                    "uploader_id": r["uploader_id"] or 0,
                    "feedback_id": r["owner_id"],
                    "reply_id": r["ref_id"],
                    "sort_no": r["sort_no"],
                }
            else:  # kb_file
                payload = {
                    **common,
                    "file_name": r["file_name"],
                    "ext": r["ext"],
                    "size": r["size"],
                    "path": path,
                    "content_type": r["content_type"],
                    "sha256": r["sha256"],
                }
            bind.execute(tbl.insert().values(**payload))

    for r in _rows(
        bind,
        "SELECT id, file_name, storage_dir, storage_name FROM sys_attachment WHERE domain = 'ai'",
    ):
        bind.execute(
            sa.text(
                "UPDATE ai_knowledge SET attachment_path = :p, attachment_name = :n WHERE id = :i"
            ),
            {"p": f"{r['storage_dir']}/{r['storage_name']}", "n": r["file_name"], "i": int(r["id"])},
        )

    for idx in (
        "ix_sys_attachment_storage",
        "ix_sys_attachment_uploader",
        "ix_sys_attachment_ref",
        "ix_sys_attachment_owner",
        "ix_sys_attachment_id",
    ):
        op.drop_index(idx, table_name="sys_attachment")
    op.drop_table("sys_attachment")
