"""2026-12 全量审计加固：索引漂移对齐 + 敏感列加宽 + 复合索引 + 并发兜底 + 只追加触发器

Revision ID: nk2b3c4d5e6
Revises: nj2b3c4d5e6
Create Date: 2026-12-04

本迁移由 `docs/audit-report-2026-12-04.md` 驱动，分五组：

1. **索引漂移对齐（27 + 6）** —— `tests/conftest.py` 用 `Base.metadata.create_all` 建测试库、
   不跑 alembic，导致「模型声明的索引」与「迁移建的索引」长期漂移而**没有任何测试能发现**。
   `scripts/check_migration_drift.py` 静态重放迁移链后比对，2026-12-04 查出 71 处漂移；
   其中 34 处已通过**改模型向库看齐**消除（`saf_*` 唯一索引显式命名、`vis_*` 24 个索引补
   `index=True`、8 处 `unique=True, index=True` 改 `unique=True`），本迁移处理剩下的
   「生产真缺」（23 个 create）与「冗余/失效」（6 个 drop）。
   **为什么不让迁移向模型看齐**：`saf_*` / `pur_*` / `partner_user` 的唯一性在库里已经
   生效，改迁移要 DROP 唯一索引再重建，窗口期内可写入重复单号；改模型则零风险。

2. **敏感列加宽（5）** —— `crm_partner_staff.id_no` / `vis_visit.id_no` / `vis_nda.id_no` /
   `vis_blacklist.id_no` / `user_bank_account.card_no` 现在存 AES-GCM 密文
   （`enc:` + base64(nonce+ct)），原 `VARCHAR(64)` / `VARCHAR(32)` **存不下**，
   不加宽则生产写入直接截断/报错。

3. **新增列（2）** —— `sys_audit_log.key_version`（根密钥分离后按行选密钥校验）；
   `hr_employee.id_no_hash`（证件号 HMAC 盲索引，把唯一性校验从「解密全表逐条比对」
   变成一条 SQL）。

4. **复合索引（8）** —— 待办/实例/任务/审计的高频查询列组合；`deleted` 放末位
   （`app/common/filters.py` 让几乎每个查询都带 `deleted != 0`，MySQL 需要它参与
   索引条件下推）。

5. **并发兜底（3）+ 只追加触发器（5）** —— 用**生成列 + 唯一索引**表达 MySQL 缺失的
   部分唯一索引（`approval_instance` 同单据只能一个 running、`approval_task` 同节点同
   人只能一个 pending、`task_process` 同任务只能一道 running）；
   给 5 张「只追加」的合规留痕表补 `BEFORE UPDATE` / `BEFORE DELETE` 触发器
   （此前只有 `sys_audit_log` 有，其余 4 张只靠应用层约束）。

## 部署注意

- **必须先清理存量重复行**：第 5 组的三个唯一索引在存量数据有重复时会直接失败。
  迁移内置了重复检测，遇到重复会**抛错中止并打印清理 SQL**，不会静默跳过。
- MySQL DDL 不支持事务回滚，迁移中途失败会留下半成品状态 —— 请先备份
  （`deploy/RESTORE.md`）。
- 本迁移**不做** `sys_audit_log` 分区：分区要求把分区键并入主键并重建表，
  且与 `BEFORE DELETE` 触发器语义冲突，属独立工程（见报告 P1-62）。
"""

import sqlalchemy as sa

from alembic import op

revision = "nk2b3c4d5e6"
down_revision = "nj2b3c4d5e6"
branch_labels = None
depends_on = None


# ---------------------------------------------------------------- 工具

def _index_exists(table: str, name: str) -> bool:
    """库中是否已有该索引（幂等：重复执行迁移不会因 duplicate key name 崩）。"""
    conn = op.get_bind()
    row = conn.execute(
        sa.text(
            "SELECT COUNT(*) FROM information_schema.statistics "
            "WHERE table_schema = DATABASE() AND table_name = :t AND index_name = :n"
        ),
        {"t": table, "n": name},
    ).scalar()
    return bool(row)


def _column_exists(table: str, column: str) -> bool:
    conn = op.get_bind()
    row = conn.execute(
        sa.text(
            "SELECT COUNT(*) FROM information_schema.columns "
            "WHERE table_schema = DATABASE() AND table_name = :t AND column_name = :c"
        ),
        {"t": table, "c": column},
    ).scalar()
    return bool(row)


def _create_index(name: str, table: str, cols: list[str], unique: bool = False) -> None:
    if _index_exists(table, name):
        return
    op.create_index(name, table, cols, unique=unique)


def _drop_index(name: str, table: str) -> None:
    if not _index_exists(table, name):
        return
    op.drop_index(name, table_name=table)


def _assert_no_duplicates(table: str, key_expr: str, label: str, cleanup_sql: str) -> None:
    """建唯一索引前确认存量无重复；有则抛错并给出清理 SQL（不静默跳过）。"""
    conn = op.get_bind()
    dup = conn.execute(
        sa.text(f"SELECT COUNT(*) FROM (SELECT 1 FROM {table} WHERE {key_expr} IS NOT NULL GROUP BY {key_expr} HAVING COUNT(*) > 1) x")  # noqa: S608
    ).scalar()
    if dup:
        raise RuntimeError(
            f"无法为 {label} 建唯一索引：{table} 存在 {dup} 组重复。\n"
            f"请先清理后重跑迁移，参考 SQL：\n{cleanup_sql}"
        )


# ---------------------------------------------------------------- upgrade

def upgrade() -> None:
    # ============ 1. 新增列 ============
    if not _column_exists("sys_audit_log", "key_version"):
        op.add_column(
            "sys_audit_log",
            sa.Column(
                "key_version",
                sa.String(16),
                nullable=False,
                server_default="v1",
                comment="哈希密钥版本：v1=jwt_secret 派生 / v2=独立根密钥 AUDIT_CHAIN_KEY",
            ),
        )
    if not _column_exists("hr_employee", "id_no_hash"):
        op.add_column(
            "hr_employee",
            sa.Column(
                "id_no_hash",
                sa.String(64),
                nullable=False,
                server_default="",
                comment="证件号 HMAC 盲索引（域 hr-employee-idno-index）",
            ),
        )

    # ============ 2. 敏感列加宽（密文存不下） ============
    for table, column, old_len, new_len, comment in (
        ("crm_partner_staff", "id_no", 64, 255, "证件号（AES-GCM 密文，域 crm-partner-staff-idno）"),
        ("vis_visit", "id_no", 64, 255, "证件号（AES-GCM 密文，域 vis-visit-idno）"),
        ("vis_nda", "id_no", 64, 255, "证件号（AES-GCM 密文，域 vis-nda-idno；签名载荷用明文）"),
        ("vis_blacklist", "id_no", 64, 255, "证件号（AES-GCM 密文，域 vis-blacklist-idno）"),
        ("user_bank_account", "card_no", 32, 255, "卡号（AES-GCM 密文，域 user-bank-card）"),
    ):
        op.alter_column(
            table,
            column,
            existing_type=sa.String(old_len),
            type_=sa.String(new_len),
            existing_nullable=False,
            existing_server_default="",
            comment=comment,
        )

    # ============ 3. 生产真缺的索引（模型有、迁移无） ============
    for name, table, cols in (
        ("ix_ast_asset_custodian_id", "ast_asset", ["custodian_id"]),
        ("ix_ast_prototype_location_id", "ast_prototype", ["location_id"]),
        ("ix_hr_employee_id_no_hash", "hr_employee", ["id_no_hash"]),
        ("ix_kb_category_parent_id", "kb_category", ["parent_id"]),
        ("ix_kb_category_status", "kb_category", ["status"]),
        ("ix_kb_document_category_id", "kb_document", ["category_id"]),
        ("ix_kb_document_folder_id", "kb_document", ["folder_id"]),
        ("ix_kb_document_owner_id", "kb_document", ["owner_id"]),
        ("ix_kb_document_space_id", "kb_document", ["space_id"]),
        ("ix_kb_folder_category_id", "kb_folder", ["category_id"]),
        ("ix_kb_folder_parent_id", "kb_folder", ["parent_id"]),
        ("ix_kb_folder_space_id", "kb_folder", ["space_id"]),
        ("ix_kb_folder_status", "kb_folder", ["status"]),
        ("ix_kb_link_log_link_id", "kb_link_log", ["link_id"]),
        ("ix_kb_permission_resource_type", "kb_permission", ["resource_type"]),
        ("ix_kb_permission_subject_type", "kb_permission", ["subject_type"]),
        ("ix_kb_space_dept_id", "kb_space", ["dept_id"]),
        ("ix_kb_space_owner_id", "kb_space", ["owner_id"]),
        ("ix_kb_space_status", "kb_space", ["status"]),
        ("ix_kb_version_document_id", "kb_version", ["document_id"]),
        ("ix_prd_schedule_resource_id", "prd_schedule", ["resource_id"]),
        ("ix_sys_recycle_bin_status", "sys_recycle_bin", ["status"]),
    ):
        _create_index(name, table, cols)

    # ============ 4. 冗余 / 失效索引清理 ============
    # 4a. 唯一约束已自带索引，这几个非唯一索引纯冗余（模型已改 unique=True 不再声明）
    for name, table in (
        ("ix_partner_user_username", "partner_user"),
        ("ix_pur_contract_contract_no", "pur_contract"),
        ("ix_pur_request_request_no", "pur_request"),
        ("ix_pur_stock_order_order_no", "pur_stock_order"),
        ("ix_pur_tender_tender_no", "pur_tender"),
    ):
        _drop_index(name, table)
    # 4b. vis_blacklist.id_no 现在是随机 nonce 密文，索引无法用于任何查询（也不等值）
    _drop_index("ix_vis_blacklist_id_no", "vis_blacklist")

    # ============ 5. 高频查询复合索引（deleted 放末位） ============
    for name, table, cols in (
        ("ix_approval_task_assignee_status", "approval_task", ["assignee_id", "status", "deleted"]),
        ("ix_approval_instance_biz", "approval_instance", ["biz_type", "biz_id", "deleted"]),
        ("ix_approval_instance_initiator", "approval_instance", ["initiator_id", "status", "create_time"]),
        ("ix_task_task_owner_status", "task_task", ["owner_id", "status", "deleted"]),
        ("ix_task_task_customer_status", "task_task", ["customer_id", "status", "create_time"]),
        ("ix_sys_audit_log_create_time", "sys_audit_log", ["create_time"]),
        ("ix_prd_sched_res_time", "prd_schedule", ["resource_type", "resource_id", "plan_start", "plan_end"]),
    ):
        _create_index(name, table, cols)

    # ============ 6. 并发兜底：MySQL 无部分唯一索引，用生成列表达 ============
    # 6a. 同一 (biz_type, biz_id) 同时只能有一个 running 实例
    _assert_no_duplicates(
        "approval_instance",
        "CONCAT(biz_type, ':', biz_id)",
        "approval_instance 同单据多 running",
        "UPDATE approval_instance SET status='withdrawn' "
        "WHERE status='running' AND id NOT IN ("
        "  SELECT MAX(id) FROM (SELECT id, biz_type, biz_id FROM approval_instance WHERE status='running' AND deleted=0) t "
        "  GROUP BY biz_type, biz_id);",
    )
    if not _column_exists("approval_instance", "running_key"):
        op.add_column(
            "approval_instance",
            sa.Column(
                "running_key",
                sa.String(64),
                sa.Computed(
                    "IF(status='running' AND deleted=0, CONCAT(biz_type, ':', biz_id), NULL)",
                    persisted=True,
                ),
                comment="并发兜底生成列：同一单据只能一个 running 实例",
            ),
        )
    _create_index("uq_approval_instance_running", "approval_instance", ["running_key"], unique=True)

    # 6b. 同一实例同一节点同一审批人只能有一个 pending 待办（并发加签会重复建）
    _assert_no_duplicates(
        "approval_task",
        "CONCAT(instance_id, ':', seq, ':', assignee_id)",
        "approval_task 同节点同人多个 pending",
        "UPDATE approval_task SET status='cancelled' "
        "WHERE status='pending' AND id NOT IN ("
        "  SELECT MAX(id) FROM (SELECT id, instance_id, seq, assignee_id FROM approval_task WHERE status='pending' AND deleted=0) t "
        "  GROUP BY instance_id, seq, assignee_id);",
    )
    if not _column_exists("approval_task", "pending_key"):
        op.add_column(
            "approval_task",
            sa.Column(
                "pending_key",
                sa.String(96),
                sa.Computed(
                    "IF(status='pending' AND deleted=0, CONCAT(instance_id, ':', seq, ':', assignee_id), NULL)",
                    persisted=True,
                ),
                comment="并发兜底生成列：同实例同节点同审批人只能一个 pending",
            ),
        )
    _create_index("uq_approval_task_pending", "approval_task", ["pending_key"], unique=True)

    # 6c. 同一任务同时只能一道工序 running（60020 口径）
    _assert_no_duplicates(
        "task_process",
        "task_id",
        "task_process 同任务多道 running",
        "UPDATE task_process SET status='cancelled' "
        "WHERE status='running' AND id NOT IN ("
        "  SELECT MAX(id) FROM (SELECT id, task_id FROM task_process WHERE status='running' AND deleted=0) t "
        "  GROUP BY task_id);",
    )
    if not _column_exists("task_process", "running_key"):
        # 必须 VIRTUAL 而非 STORED：task_process.task_id 上有 ON DELETE CASCADE 外键
        # （fk_task_process_task，n5a2 建），MySQL 8.4 对「已有 CASCADE 外键的表」执行
        # ALTER ADD STORED 生成列会在重建表时抛 1215（Cannot add foreign key constraint），
        # 且 STORED 列一旦存在就无法再加外键（3192 Cannot add foreign key on the base
        # column of stored column）—— 两条路都死。approval_instance / approval_task 的
        # 外键是 NO ACTION（无级联），不受影响，保持 STORED。
        # VIRTUAL + 唯一索引的并发强制力与 STORED 完全一致（索引在 DML 时物化并校验，
        # 重复 running 行照常 1062）；模型侧同步 persisted=False。
        op.add_column(
            "task_process",
            sa.Column(
                "running_key",
                sa.BigInteger(),
                sa.Computed("IF(status='running' AND deleted=0, task_id, NULL)", persisted=False),
                comment="并发兜底生成列：同一任务只能一道工序 running（60020）",
            ),
        )
    _create_index("uq_task_process_running", "task_process", ["running_key"], unique=True)

    # ============ 7. 只追加表的 UPDATE/DELETE 触发器 ============
    # 此前只有 sys_audit_log 有触发器；下面 5 张「只追加」的合规留痕表只靠应用层约束，
    # 一条绕过 ORM 的 SQL 就能改写或删除证据。
    for table in (
        "vis_access_log",  # 访客通行审计
        "vis_nda",  # NDA 电子签证据
        "hr_authorization_event",  # 授权变更轨迹（B9-C3）
        "kb_link_log",  # 外部分享访问/上传留痕
        "sys_audit_failure",  # 审计写失败台账
    ):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_update")
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_delete")
        op.execute(
            f"CREATE TRIGGER trg_{table}_no_update BEFORE UPDATE ON {table} "
            "FOR EACH ROW SIGNAL SQLSTATE '45000' "
            f"SET MESSAGE_TEXT = '{table} 是只追加的合规留痕表，禁止 UPDATE'"
        )
        op.execute(
            f"CREATE TRIGGER trg_{table}_no_delete BEFORE DELETE ON {table} "
            "FOR EACH ROW SIGNAL SQLSTATE '45000' "
            f"SET MESSAGE_TEXT = '{table} 是只追加的合规留痕表，禁止 DELETE'"
        )


# ---------------------------------------------------------------- downgrade

def downgrade() -> None:
    # —— 触发器 ——
    for table in (
        "vis_access_log",
        "vis_nda",
        "hr_authorization_event",
        "kb_link_log",
        "sys_audit_failure",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_update")
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_delete")

    # —— 并发兜底 ——
    _drop_index("uq_task_process_running", "task_process")
    if _column_exists("task_process", "running_key"):
        op.drop_column("task_process", "running_key")
    _drop_index("uq_approval_task_pending", "approval_task")
    if _column_exists("approval_task", "pending_key"):
        op.drop_column("approval_task", "pending_key")
    _drop_index("uq_approval_instance_running", "approval_instance")
    if _column_exists("approval_instance", "running_key"):
        op.drop_column("approval_instance", "running_key")

    # —— 复合索引 ——
    for name, table in (
        ("ix_prd_sched_res_time", "prd_schedule"),
        ("ix_sys_audit_log_create_time", "sys_audit_log"),
        ("ix_task_task_customer_status", "task_task"),
        ("ix_task_task_owner_status", "task_task"),
        ("ix_approval_instance_initiator", "approval_instance"),
        ("ix_approval_instance_biz", "approval_instance"),
        ("ix_approval_task_assignee_status", "approval_task"),
    ):
        _drop_index(name, table)

    # —— 恢复被清理的索引（downgrade 要能还原到升级前）——
    for name, table, cols in (
        ("ix_partner_user_username", "partner_user", ["username"]),
        ("ix_pur_contract_contract_no", "pur_contract", ["contract_no"]),
        ("ix_pur_request_request_no", "pur_request", ["request_no"]),
        ("ix_pur_stock_order_order_no", "pur_stock_order", ["order_no"]),
        ("ix_pur_tender_tender_no", "pur_tender", ["tender_no"]),
        ("ix_vis_blacklist_id_no", "vis_blacklist", ["id_no"]),
    ):
        _create_index(name, table, cols)

    # —— 本迁移新增的索引 ——
    for name, table in (
        ("ix_sys_recycle_bin_status", "sys_recycle_bin"),
        ("ix_prd_schedule_resource_id", "prd_schedule"),
        ("ix_kb_version_document_id", "kb_version"),
        ("ix_kb_space_status", "kb_space"),
        ("ix_kb_space_owner_id", "kb_space"),
        ("ix_kb_space_dept_id", "kb_space"),
        ("ix_kb_permission_subject_type", "kb_permission"),
        ("ix_kb_permission_resource_type", "kb_permission"),
        ("ix_kb_link_log_link_id", "kb_link_log"),
        ("ix_kb_folder_status", "kb_folder"),
        ("ix_kb_folder_space_id", "kb_folder"),
        ("ix_kb_folder_parent_id", "kb_folder"),
        ("ix_kb_folder_category_id", "kb_folder"),
        ("ix_kb_document_space_id", "kb_document"),
        ("ix_kb_document_owner_id", "kb_document"),
        ("ix_kb_document_folder_id", "kb_document"),
        ("ix_kb_document_category_id", "kb_document"),
        ("ix_kb_category_status", "kb_category"),
        ("ix_kb_category_parent_id", "kb_category"),
        ("ix_hr_employee_id_no_hash", "hr_employee"),
        ("ix_ast_prototype_location_id", "ast_prototype"),
        ("ix_ast_asset_custodian_id", "ast_asset"),
    ):
        _drop_index(name, table)

    # —— 列 ——
    # 注意：加宽不可逆（密文缩回 64/32 会被截断），downgrade 只做「尽量还原」并在
    # 生产上应视为不可回滚 —— 缩列前请确认该列已无密文。
    for table, column, old_len, new_len in (
        ("crm_partner_staff", "id_no", 64, 255),
        ("vis_visit", "id_no", 64, 255),
        ("vis_nda", "id_no", 64, 255),
        ("vis_blacklist", "id_no", 64, 255),
        ("user_bank_account", "card_no", 32, 255),
    ):
        op.alter_column(
            table,
            column,
            existing_type=sa.String(new_len),
            type_=sa.String(old_len),
            existing_nullable=False,
            existing_server_default="",
        )
    if _column_exists("hr_employee", "id_no_hash"):
        op.drop_column("hr_employee", "id_no_hash")
    if _column_exists("sys_audit_log", "key_version"):
        op.drop_column("sys_audit_log", "key_version")
