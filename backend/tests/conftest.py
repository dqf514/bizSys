"""pytest 基建：默认 create_all 建 bizsys_test；BIZSYS_TEST_ALEMBIC=1 时用 alembic 库 bizsys_mig_test（保留触发器）。"""

import os
import pathlib
import re

# 优先级：环境变量 DB_URL（CI）> 本地 .env > 默认（本机 3307 开发库）
_ENV = pathlib.Path(__file__).resolve().parent.parent / ".env"
_URL = "mysql+pymysql://root:bizsys123@127.0.0.1:3307/bizsys?charset=utf8mb4"
if _ENV.exists():
    for _line in _ENV.read_text(encoding="utf-8").splitlines():
        if _line.startswith("DB_URL="):
            _URL = _line.split("=", 1)[1].strip()
if os.environ.get("DB_URL"):
    _URL = os.environ["DB_URL"]

_USE_ALEMBIC = os.environ.get("BIZSYS_TEST_ALEMBIC") == "1"
_DB_NAME = "bizsys_mig_test" if _USE_ALEMBIC else "bizsys_test"
TEST_URL = re.sub(r"(//[^/]+/)[^?/]+", lambda m: m.group(1) + _DB_NAME, _URL, count=1)
os.environ["DB_URL"] = TEST_URL

# 隔离上传目录：test_zz_purge 会执行真实 purge()，其中删除 uploads 业务子目录是
# 文件系统操作（不随测试库回滚）。必须在导入 app（settings 单例化）之前重定向，
# 否则每次全量测试都会清空生产 uploads（report/contract/partner/portal/task_progress）。
import tempfile  # noqa: E402

os.environ.setdefault("UPLOAD_DIR", tempfile.mkdtemp(prefix="bizsys_test_uploads_"))
# 审计链锚点文件同样隔离到临时目录（锚点写在 DB 之外，不能污染开发目录）。
# 必须强制覆盖：部署 compose 会注入 AUDIT_ANCHOR_DIR 指向生产锚点卷，在容器内
# 跑测试时 setdefault 拿不到控制权，生产锚点(seq=765) 对上测试链(seq=1..) 必然校验失败。
os.environ["AUDIT_ANCHOR_DIR"] = tempfile.mkdtemp(prefix="bizsys_test_audit_anchor_")
# 备份根目录：0.16.0 起 backup_dir() 只接受 BACKUP_ROOT_DIR 之下的目录，而
# 测试用例把备份目录指到 pytest 的 tmp_path（<临时根>/pytest-of-*/...）——
# 根目录必须与 pytest 的临时根一致才能覆盖这些路径，同时仍把生产 /app/backups 挡在外面。
# 用 tempfile.gettempdir() 而不是硬编码 "/tmp"：Linux 上它就是 /tmp（或 $TMPDIR），
# Windows 上 pytest 的 tmp_path 落在 %TEMP% 下，硬编码 /tmp 会被解析成 C:\tmp 而越界。
os.environ["BACKUP_ROOT_DIR"] = tempfile.gettempdir()
# 全量套件要跑 20+ 分钟，而 session 级 auth 头（套件开始登录一次）在默认 15 分钟
# access token 下必然中途过期（20001 登录已过期，setup/后置用例连环挂）——
# 测试 token 统一放宽到 4 小时（仅测试进程生效，不动生产口径）。
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "240"
os.environ["BIZSYS_DISABLE_INTG_WORKER"] = "1"
# Redis 与生产隔离到 db15（同一实例不同 DB）：限流计数 / 验证码 / MFA 码 / 刷新令牌
# 若与生产共库，整套跑几百次登录会把 auth_login 20/60s 窗口打爆（20015 连环失败），
# 同时测试也会清掉真实用户的限流计数。
import re as _re  # noqa: E402

_redis_url = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
_head, _sep, _query = _redis_url.partition("?")
os.environ["REDIS_URL"] = _re.sub(r"/\d+$", "/15", _head) + (_sep + _query if _sep else "")

import pytest  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

# 确保测试库存在（连 server 级）
_server_url = re.sub(r"/[^?/]+(\?.*)?$", r"\1", TEST_URL)
_admin_engine = create_engine(_server_url, isolation_level="AUTOCOMMIT")
with _admin_engine.connect() as _conn:
    _conn.execute(text(f"CREATE DATABASE IF NOT EXISTS {_DB_NAME} CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci"))
_admin_engine.dispose()

from app.core.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402  导入即注册全部模块表

if not _USE_ALEMBIC:
    Base.metadata.create_all(bind=engine)


def _ensure_columns(table: str, cols: dict[str, str]) -> None:
    """测试库跨次运行残留：create_all 只建新表，不会给已存在的表补列。

    这里按需补齐后续新增的列（幂等），保证本地旧测试库也能跑新用例。
    """
    with engine.begin() as conn:
        existing = {r[0] for r in conn.execute(text(f"SHOW COLUMNS FROM {table}")).all()}
        for name, ddl in cols.items():
            if name not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))


def _drop_columns(table: str, cols: list[str]) -> None:
    """删列（幂等）—— 用于把旧测试库调整到"只追加"的新结构。"""
    with engine.begin() as conn:
        existing = {r[0] for r in conn.execute(text(f"SHOW COLUMNS FROM {table}")).all()}
        for name in cols:
            if name in existing:
                conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {name}"))


def _ensure_indexes(table: str, idx: dict[str, str]) -> None:
    # SHOW INDEX 的列序：Table, Non_unique, Key_name, ... → 索引名在第 3 列
    with engine.begin() as conn:
        existing = {r[2] for r in conn.execute(text(f"SHOW INDEX FROM {table}")).all()}
        for name, ddl in idx.items():
            if name not in existing:
                conn.execute(text(ddl))


def _modify_column(table: str, column: str, ddl: str) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {table} MODIFY COLUMN {column} {ddl}"))


if not _USE_ALEMBIC:
    _ensure_columns(
        "ctr_contract",
        {
            "final_task_type": "final_task_type VARCHAR(32) NOT NULL DEFAULT ''",
            "biz_block": "biz_block VARCHAR(32) NOT NULL DEFAULT ''",
            "lead_center": "lead_center VARCHAR(32) NOT NULL DEFAULT ''",
            "is_subcontract": "is_subcontract INT NOT NULL DEFAULT 0",
            "subcontract_scope": "subcontract_scope VARCHAR(500) NOT NULL DEFAULT ''",
        },
    )
    _ensure_columns(
        "task_task",
        {
            "entrust_id": "entrust_id BIGINT NULL",
            "parent_task_id": "parent_task_id BIGINT NULL",
            "project_id": "project_id BIGINT NULL",
            "deliverable_id": "deliverable_id BIGINT NULL",
            "executor_id": "executor_id BIGINT NULL",
            "executor_name": "executor_name VARCHAR(64) NOT NULL DEFAULT ''",
            "route_source": "route_source VARCHAR(16) NOT NULL DEFAULT ''",
            "route_request_id": "route_request_id VARCHAR(64) NOT NULL DEFAULT ''",
        },
    )
    _ensure_columns("task_item", {"entrust_item_id": "entrust_item_id BIGINT NULL"})
    _ensure_columns(
        "prj_process_template_item",
        {
            "task_type": "task_type VARCHAR(32) NOT NULL DEFAULT ''",
            "biz_block": "biz_block VARCHAR(32) NOT NULL DEFAULT ''",
            "center": "center VARCHAR(32) NOT NULL DEFAULT ''",
        },
    )

    _ensure_columns(
        "prd_plan",
        {
            "base_plan_id": "base_plan_id BIGINT NULL",
            "revision_no": "revision_no INT NOT NULL DEFAULT 1",
            "change_reason": "change_reason VARCHAR(500) NOT NULL DEFAULT ''",
            "dirty_flag": "dirty_flag INT NOT NULL DEFAULT 0",
            "calendar_snapshot": "calendar_snapshot TEXT NULL",
        },
    )
    _ensure_columns(
        "prd_schedule",
        {
            "wbs_id": "wbs_id BIGINT NULL",
            "process_id": "process_id BIGINT NULL",
        },
    )
    _ensure_columns(
        "ast_tool_loan",
        {
            "target_type": "target_type VARCHAR(16) NOT NULL DEFAULT 'tool'",
            "instrument_id": "instrument_id BIGINT NULL",
            "task_id": "task_id BIGINT NULL",
            "task_no": "task_no VARCHAR(32) NOT NULL DEFAULT ''",
            "project_id": "project_id BIGINT NULL",
            "project_no": "project_no VARCHAR(32) NOT NULL DEFAULT ''",
            "plan_id": "plan_id BIGINT NULL",
            "return_condition": "return_condition VARCHAR(16) NOT NULL DEFAULT ''",
        },
    )
    _modify_column("ast_tool_loan", "tool_id", "BIGINT NULL")
    _ensure_columns("ast_maint_order", {"equipment_id": "equipment_id BIGINT NULL"})
    _ensure_columns("ops_action_item", {"quantity": "quantity NUMERIC(18,4) NULL"})
    _ensure_columns(
        "mes_kitting",
        {
            "task_id": "task_id BIGINT NULL",
            "manual_note": "manual_note VARCHAR(500) NOT NULL DEFAULT ''",
            "last_recalc_at": "last_recalc_at DATETIME NULL",
            "confirm_note": "confirm_note VARCHAR(500) NOT NULL DEFAULT ''",
        },
    )
    _ensure_columns(
        "task_assignment",
        {
            "doc_id": "doc_id BIGINT NULL",
            "instrument_id": "instrument_id BIGINT NULL",
            "env_zone": "env_zone VARCHAR(64) NOT NULL DEFAULT ''",
        },
    )

    _ensure_columns(
        "intg_link",
        {
            "last_test_at": "last_test_at DATETIME NULL",
            "last_test_result": "last_test_result VARCHAR(500) NOT NULL DEFAULT ''",
        },
    )
    _ensure_columns(
        "intg_job",
        {
            "idempotency_key": "idempotency_key VARCHAR(128) NULL",
            "next_retry_at": "next_retry_at DATETIME NULL",
            "error_kind": "error_kind VARCHAR(24) NOT NULL DEFAULT ''",
            "is_stub": "is_stub INT NOT NULL DEFAULT 0",
        },
    )
    _ensure_indexes(
        "intg_job",
        {"uq_intg_job_idem": "CREATE UNIQUE INDEX uq_intg_job_idem ON intg_job (link_key, idempotency_key)"},
    )
    _ensure_columns("approval_instance", {"biz_block": "biz_block VARCHAR(32) NULL"})
    _ensure_indexes(
        "approval_instance",
        {
            "ix_approval_instance_biz_block": (
                "CREATE INDEX ix_approval_instance_biz_block ON approval_instance (biz_block)"
            )
        },
    )
    _ensure_columns("sys_role", {"center_scope": "center_scope VARCHAR(128) NOT NULL DEFAULT ''"})
    _ensure_columns(
        "mes_outsourcing",
        {
            "project_id": "project_id BIGINT NULL",
            "supplier_id": "supplier_id BIGINT NULL",
            "item_id": "item_id BIGINT NULL",
            "asset_id": "asset_id VARCHAR(64) NOT NULL DEFAULT ''",
            "change_request_id": "change_request_id BIGINT NULL",
            "request_id": "request_id BIGINT NULL",
            "request_no": "request_no VARCHAR(32) NOT NULL DEFAULT ''",
            "contract_id": "contract_id BIGINT NULL",
            "contract_no": "contract_no VARCHAR(32) NOT NULL DEFAULT ''",
            "iqc_inspection_id": "iqc_inspection_id BIGINT NULL",
            "review_passed": "review_passed INT NOT NULL DEFAULT 0",
            "archived_at": "archived_at DATETIME NULL",
            "biz_supplier_fields": "biz_supplier_fields TEXT NULL",
        },
    )
    _ensure_columns(
        "crm_customer",
        {
            "admit_stage": "admit_stage VARCHAR(32) NOT NULL DEFAULT ''",
            "risk_level": "risk_level VARCHAR(16) NOT NULL DEFAULT ''",
            "parent_supplier_id": "parent_supplier_id BIGINT NULL",
        },
    )
    _ensure_columns("qms_nonconformity", {"supplier_audit_id": "supplier_audit_id BIGINT NULL"})
    _ensure_columns("qms_capa", {"supplier_audit_id": "supplier_audit_id BIGINT NULL"})
    _ensure_columns(
        "task_task",
        {
            "subcontract_supplier_id": "subcontract_supplier_id BIGINT NULL",
            "client_consent_status": "client_consent_status VARCHAR(16) NOT NULL DEFAULT ''",
            "client_consent_at": "client_consent_at DATETIME NULL",
            "client_consent_by": "client_consent_by VARCHAR(128) NOT NULL DEFAULT ''",
            "subcontract_agreement_no": "subcontract_agreement_no VARCHAR(64) NOT NULL DEFAULT ''",
            "subcontract_result_status": "subcontract_result_status VARCHAR(16) NOT NULL DEFAULT ''",
            "subcontract_scope_confirmed": "subcontract_scope_confirmed INT NOT NULL DEFAULT 0",
        },
    )
    _ensure_columns(
        "rpt_report",
        {
            "has_subcontract": "has_subcontract INT NOT NULL DEFAULT 0",
            "subcontract_note": "subcontract_note VARCHAR(1000) NOT NULL DEFAULT ''",
        },
    )
    _ensure_columns("vis_freight", {"shipment_id": "shipment_id BIGINT NULL", "leg_id": "leg_id BIGINT NULL"})
    _ensure_columns("vis_sample_handover", {"shipment_id": "shipment_id BIGINT NULL"})
    _ensure_columns(
        "task_sample",
        {
            "owner_type": "owner_type VARCHAR(16) NOT NULL DEFAULT 'customer'",
            "storage_condition": "storage_condition VARCHAR(255) NOT NULL DEFAULT ''",
            "retention_until": "retention_until DATE NULL",
            "destructive_allowed": "destructive_allowed INT NOT NULL DEFAULT 0",
            "disposed_at": "disposed_at DATETIME NULL",
        },
    )
    _ensure_columns(
        "ai_knowledge",
        {
            "visibility": "visibility VARCHAR(16) NOT NULL DEFAULT 'all'",
            "visible_roles": "visible_roles VARCHAR(255) NOT NULL DEFAULT ''",
        },
    )
    _ensure_columns(
        "prj_review",
        {
            "customer_participants": "customer_participants VARCHAR(500) NOT NULL DEFAULT ''",
            "internal_participant_ids": "internal_participant_ids VARCHAR(500) NOT NULL DEFAULT ''",
        },
    )

if not _USE_ALEMBIC:
    _ensure_columns(
        "sys_user",
        {
            "perm_version": "perm_version INT NOT NULL DEFAULT 0 "
            "COMMENT '权限版本号：角色/菜单授权变更自增，权限缓存按版本隔离'",
        },
    )
if not _USE_ALEMBIC:
    _ensure_columns(
        "kb_permission",
        {
            "resource_key": "resource_key VARCHAR(512) NOT NULL DEFAULT '' "
            "COMMENT '扩展资源键（附件domain/NAS路径前缀）'",
            "effect": "effect VARCHAR(8) NOT NULL DEFAULT 'allow' COMMENT 'allow/deny'",
            "actions": "actions VARCHAR(255) NOT NULL DEFAULT '' COMMENT '细粒度能力CSV，空按perm档位'",
            "propagate": "propagate INT NOT NULL DEFAULT 1 COMMENT '是否向下继承 1/0'",
        },
    )
    _ensure_columns(
        "kb_folder",
        {
            "inherit_perm": "inherit_perm INT NOT NULL DEFAULT 1 COMMENT '是否继承上级目录/空间权限 1/0'",
        },
    )
    _ensure_indexes(
        "kb_permission",
        {"ix_kb_permission_effect": "CREATE INDEX ix_kb_permission_effect ON kb_permission (effect)"},
    )
if not _USE_ALEMBIC:
    _ensure_columns(
        "partner_user",
        {
            "account_type": "account_type VARCHAR(16) NULL DEFAULT 'supplier' COMMENT 'customer/supplier'",
            "perm_scope": "perm_scope VARCHAR(64) NULL DEFAULT 'tender' COMMENT 'tender/entrust/staff'",
            "manager_id": "manager_id BIGINT NULL COMMENT '归属客户经理'",
            "manager_name": "manager_name VARCHAR(64) NULL DEFAULT '' COMMENT '归属客户经理姓名'",
            "staff_limit": "staff_limit INT NULL DEFAULT 5 COMMENT '人员登记名额上限'",
        },
    )

    _modify_column(
        "crm_customer",
        "supply_category",
        "VARCHAR(255) NOT NULL DEFAULT '' COMMENT '字典 supply_category 多值，逗号分隔（供应商）'",
    )

    # B4 补充：存货呆滞预警阈值（ast_item.stagnant_days）
    _ensure_columns(
        "ast_item",
        {
            "stagnant_days": "stagnant_days INT NULL DEFAULT 90 COMMENT '呆滞预警阈值（天，0=不预警）'",
        },
    )

    # 0.59.1 处置单资产源维度（FB202612160003 #21①）：asset=固定资产 / equipment=设备台账
    _ensure_columns(
        "ast_disposal",
        {
            "asset_kind": "asset_kind VARCHAR(16) NOT NULL DEFAULT 'asset' COMMENT '处置对象源：asset/equipment'",
        },
    )
    _ensure_indexes(
        "ast_disposal",
        {
            "ix_ast_disposal_asset_kind": "CREATE INDEX ix_ast_disposal_asset_kind ON ast_disposal (asset_kind)",
        },
    )

    # 0.26.0 库存一本账：采购出入库接 ast_ledger + 物资采购订单挂采购合同
    _ensure_columns(
        "pur_stock_order",
        {
            "warehouse_id": "warehouse_id BIGINT NULL COMMENT '台账仓库 ast_warehouse.id'",
            "warehouse_name": "warehouse_name VARCHAR(128) NOT NULL DEFAULT '' COMMENT '台账仓库名冗余'",
        },
    )
    _ensure_columns(
        "pur_stock_item",
        {
            "item_id": "item_id BIGINT NULL COMMENT '存货 ast_item.id'",
            "item_code": "item_code VARCHAR(32) NOT NULL DEFAULT '' COMMENT '存货编码冗余'",
        },
    )
    _ensure_columns(
        "ast_purchase_order",
        {
            "contract_id": "contract_id BIGINT NULL COMMENT '关联采购合同 pur_contract.id'",
            "contract_no": "contract_no VARCHAR(32) NOT NULL DEFAULT '' COMMENT '采购合同号冗余'",
            "contract_name": "contract_name VARCHAR(255) NOT NULL DEFAULT '' COMMENT '采购合同名冗余'",
        },
    )

    # 0.27.0 样品三台账单向收敛：任务样品 / 访客交接 → 样件台账
    _ensure_columns(
        "task_sample",
        {
            "prototype_id": "prototype_id BIGINT NULL COMMENT '样件 ast_prototype.id'",
            "prototype_code": "prototype_code VARCHAR(64) NOT NULL DEFAULT '' COMMENT '样件编号冗余'",
        },
    )
    _ensure_columns(
        "vis_sample_handover",
        {
            "prototype_id": "prototype_id BIGINT NULL COMMENT '样件 ast_prototype.id'",
            "prototype_code": "prototype_code VARCHAR(64) NOT NULL DEFAULT '' COMMENT '样件编号冗余'",
        },
    )

    # 0.28.0 结算金额口径：推导基数 + 调整留痕 + 合同报价双向链
    _ensure_columns(
        "fin_settlement",
        {
            "base_amount": "base_amount NUMERIC(18,2) NOT NULL DEFAULT 0.00 COMMENT '推导基数（合同可开票余额）'",
            "adjust_amount": "adjust_amount NUMERIC(18,2) NOT NULL DEFAULT 0.00 COMMENT '人工调整累计（可正可负）'",
        },
    )
    _ensure_columns(
        "ctr_contract",
        {
            "quotation_id": "quotation_id BIGINT NULL COMMENT 'sales_quotation.id（由报价转合同时回填）'",
        },
    )

    # B5 补充：任务字段扩展（task_task）
    _ensure_columns(
        "task_task",
        {
            "plan_start_date": "plan_start_date DATE NULL COMMENT '计划开始日期'",
            "duration_hours": "duration_hours NUMERIC(10,2) NULL DEFAULT 8 COMMENT '预计工时（小时）'",
            "progress": "progress INT NULL DEFAULT 0 COMMENT '进度百分比 0-100'",
            "priority": "priority INT NULL DEFAULT 5 COMMENT '优先级 1(最高)~9(最低)'",
            "role_group": "role_group VARCHAR(32) NULL DEFAULT '' COMMENT '角色分组 sim/model/test/outsource'",
            "process_stage": "process_stage VARCHAR(32) NULL DEFAULT '' COMMENT '当前工序编码'",
            "mesh_count": "mesh_count INT NULL COMMENT '网格数（万单元）'",
            "solver": "solver VARCHAR(32) NULL DEFAULT '' COMMENT '求解器'",
            "compute_resource": "compute_resource VARCHAR(64) NULL DEFAULT '' COMMENT '算力资源池'",
            "compute_cores": "compute_cores INT NULL DEFAULT 0 COMMENT '核数'",
            "compute_nodes": "compute_nodes INT NULL DEFAULT 0 COMMENT '节点数'",
        },
    )

    # F5 补充：流程驱动支撑列
    _ensure_columns(
        "prj_project",
        {
            "flow_instance_id": "flow_instance_id BIGINT NULL COMMENT '立项审批实例'",
        },
    )

    _ensure_columns(
        "hr_timesheet",
        {
            "flow_instance_id": "flow_instance_id BIGINT NULL COMMENT '工时审批实例'",
        },
    )

    _ensure_columns(
        "fin_payment",
        {
            "status": "status VARCHAR(16) NOT NULL DEFAULT 'draft' COMMENT 'draft/approving/confirmed/rejected'",
            "flow_instance_id": "flow_instance_id BIGINT NULL COMMENT '回款复核审批实例'",
        },
    )

    # 0.62.0 制造域任务关联（FB202612170001 P1-1）：task_id 软引用 → task_task.id
    # （迁移 d12b3c4d5e6；测试库 create_all 不给已存在表加列，这里幂等补齐）
    for _t in ("mes_work_order", "mes_clay_batch", "mes_change_request", "qms_inspection"):
        _ensure_columns(
            _t,
            {"task_id": "task_id BIGINT NULL COMMENT '关联任务 id（task_task.id，软引用不建外键）'"},
        )
        _ensure_indexes(
            _t,
            {f"ix_{_t}_task_id": f"CREATE INDEX ix_{_t}_task_id ON {_t} (task_id)"},
        )

    _ensure_columns(
        "ast_disposal",
        {
            "flow_instance_id": "flow_instance_id BIGINT NULL COMMENT '处置审批实例'",
        },
    )

    _ensure_columns(
        "ast_receipt",
        {
            "flow_instance_id": "flow_instance_id BIGINT NULL COMMENT '验收审批实例'",
        },
    )

    _ensure_columns(
        "rpt_report",
        {
            "seal_flow_instance_id": "seal_flow_instance_id BIGINT NULL COMMENT '用章申请审批实例'",
        },
    )

    # F6 补充：访客单挂审批实例 + 门户提交账号
    _ensure_columns(
        "vis_visit",
        {
            "flow_instance_id": "flow_instance_id BIGINT NULL COMMENT '审批引擎实例 id'",
            "partner_user_id": "partner_user_id BIGINT NULL COMMENT '门户合作方账号 id'",
        },
    )

    # 0.44.0 对外免登录自助预约：证件类型 / 同行人数 / 同行人 / 对外查询令牌
    _ensure_columns(
        "vis_visit",
        {
            "id_type": "id_type VARCHAR(16) NOT NULL DEFAULT '' COMMENT '证件类型'",
            "companion_count": "companion_count INT NOT NULL DEFAULT 0 COMMENT '同行人数'",
            "companion_names": "companion_names VARCHAR(500) NOT NULL DEFAULT '' COMMENT '同行人姓名'",
            "public_token": "public_token VARCHAR(64) NOT NULL DEFAULT '' COMMENT '对外自助查询令牌'",
        },
    )
    _ensure_indexes(
        "vis_visit",
        {"ix_vis_visit_public_token": "CREATE INDEX ix_vis_visit_public_token ON vis_visit (public_token)"},
    )

    # 0.85.0 门岗手续（证件/手机寄存 + 访客卡）与角色预约资格
    _ensure_columns(
        "vis_visit",
        {
            "id_deposit": "id_deposit INT NOT NULL DEFAULT 0 COMMENT '身份证是否留存门卫 0/1'",
            "id_deposited_at": "id_deposited_at DATETIME NULL COMMENT '证件留存时间'",
            "phone_deposit": "phone_deposit INT NOT NULL DEFAULT 0 COMMENT '手机是否存入保密套 0/1'",
            "phone_deposited_at": "phone_deposited_at DATETIME NULL COMMENT '手机寄存时间'",
            "card_no": "card_no VARCHAR(32) NOT NULL DEFAULT '' COMMENT '访客卡卡号'",
            "card_issued_at": "card_issued_at DATETIME NULL COMMENT '发卡时间'",
            "card_returned_at": "card_returned_at DATETIME NULL COMMENT '回收卡时间'",
        },
    )
    _ensure_columns(
        "sys_role",
        {
            "visit_book_scope": "visit_book_scope VARCHAR(16) NOT NULL DEFAULT 'all' COMMENT '访客预约资格'",
        },
    )

    # B9 补充：审计证据链（字段级 + 哈希链）+ 只追加结构
    _ensure_columns(
        "sys_audit_log",
        {
            "field_name": "field_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '变更字段名'",
            "old_value": "old_value TEXT NULL COMMENT '变更前值'",
            "new_value": "new_value TEXT NULL COMMENT '变更后值'",
            "reason": "reason TEXT NULL COMMENT '变更原因'",
            "user_agent": "user_agent VARCHAR(255) NOT NULL DEFAULT '' COMMENT '终端 UA'",
            "chain_seq": "chain_seq BIGINT NULL COMMENT '链上序号'",
            "prev_hash": "prev_hash VARCHAR(64) NOT NULL DEFAULT '' COMMENT '上一行哈希'",
            "row_hash": "row_hash VARCHAR(64) NOT NULL DEFAULT '' COMMENT '本行哈希'",
            "hash_alg": "hash_alg VARCHAR(16) NOT NULL DEFAULT '' COMMENT '哈希算法标识'",
        },
    )
    # 毫秒精度：row_hash 含 create_time，秒精度会让链校验重算必然不一致
    _modify_column(
        "sys_audit_log",
        "create_time",
        "DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '写入时间'",
    )
    # 只追加：物理删掉可改可删的列（与迁移 n8 一致）
    _drop_columns("sys_audit_log", ["deleted", "version", "update_time", "update_by", "create_by"])
    _ensure_indexes(
        "sys_audit_log",
        {
            "ix_sys_audit_log_chain_seq": (
                "CREATE UNIQUE INDEX ix_sys_audit_log_chain_seq ON sys_audit_log (chain_seq)"
            ),
        },
    )
    # 链头单行（链上唯一权威游标）
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT IGNORE INTO sys_audit_chain_head "
                "(chain_key, last_seq, last_hash, last_row_id, anchored_seq, anchored_hash, "
                "write_failures, key_version, deleted, version) "
                "VALUES ('main', 0, '', 0, 0, '', 0, 'v1', 0, 0)"
            )
        )
        # 测试库跨次运行残留：上一轮用例可能删过链行（篡改检测用例），
        # 整链校验会因此必然失败。这里把链行清掉、链头归零，让每个测试会话
        # 都从 seq=1 重新开始，保证链校验用例可重复。存量无链行（chain_seq IS NULL）
        # 的历史审计保留不动（验证 legacyRows 口径）。
        conn.execute(text("DELETE FROM sys_audit_log WHERE chain_seq IS NOT NULL"))
        conn.execute(
            text(
                "UPDATE sys_audit_chain_head SET last_seq=0, last_hash='', last_row_id=0, "
                "anchored_seq=0, anchored_hash='', write_failures=0 WHERE chain_key='main'"
            )
        )

    # B9 补充：NDA 密码学签名绑定列（存量标 legacy）
    _ensure_columns(
        "vis_nda",
        {
            "signed_by_id": "signed_by_id BIGINT NULL COMMENT '签署人 id'",
            "signed_by_name": "signed_by_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '签署人姓名'",
            "signed_ip": "signed_ip VARCHAR(64) NOT NULL DEFAULT '' COMMENT '签署真实 IP'",
            "sign_alg": "sign_alg VARCHAR(16) NOT NULL DEFAULT '' COMMENT '签名算法'",
            "sign_version": "sign_version VARCHAR(16) NOT NULL DEFAULT '' COMMENT '签名口径'",
        },
    )

    # B9 补充：报告签章绑定列 + 三级审核角色
    _ensure_columns(
        "rpt_report",
        {
            "seal_by_name": "seal_by_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '签章人姓名'",
            "seal_content_hash": "seal_content_hash VARCHAR(64) NOT NULL DEFAULT '' COMMENT '签章内容哈希'",
            "seal_signature": "seal_signature VARCHAR(64) NOT NULL DEFAULT '' COMMENT '签章签名'",
            "seal_alg": "seal_alg VARCHAR(16) NOT NULL DEFAULT '' COMMENT '签名算法'",
            "preparer_id": "preparer_id BIGINT NULL COMMENT '编制人 id'",
            "preparer_name": "preparer_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '编制人姓名'",
            "reviewer_id": "reviewer_id BIGINT NULL COMMENT '复核人 id'",
            "reviewer_name": "reviewer_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '复核人姓名'",
            "approver_id": "approver_id BIGINT NULL COMMENT '批准人 id'",
            "approver_name": "approver_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '批准人姓名'",
        },
    )

    # 存量回款行按迁移口径置为已确认（测试库跨次运行残留）
    with engine.begin() as conn:
        conn.execute(text("UPDATE fin_payment SET status = 'confirmed' WHERE status IS NULL OR status = 'draft'"))

    # B10-1 补充：组织架构扩展列（sys_dept 是既有表，create_all 不会补列）
    _ensure_columns(
        "sys_dept",
        {
            "dept_type": "dept_type VARCHAR(16) NOT NULL DEFAULT 'dept' "
            "COMMENT '层级 site/company/division/dept/lab/team'",
            "site_code": "site_code VARCHAR(32) NOT NULL DEFAULT '' COMMENT '场所编码'",
            "address": "address VARCHAR(255) NOT NULL DEFAULT '' COMMENT '办公地址'",
            "manager_id": "manager_id BIGINT NULL COMMENT '部门负责人 sys_user.id'",
            "effective_from": "effective_from DATE NULL COMMENT '生效日期'",
            "effective_to": "effective_to DATE NULL COMMENT '失效日期'",
        },
    )

    # B10-1 补充：人事事务单的「开账号」字段（迁移 nb2b3c4d5e6）
    # 测试库跨次运行残留：hr_employment 已在早前的 create_all 中建过，
    # 后续新增的列不会自动补上 → 必须显式 _ensure_columns。
    _ensure_columns(
        "hr_employment",
        {
            "create_account": "create_account INT NOT NULL DEFAULT 0 COMMENT '生效时是否创建系统账号 0/1'",
            "account_username": "account_username VARCHAR(64) NOT NULL DEFAULT '' COMMENT '账号登录名（留空则用工号）'",
            "account_password": "account_password VARCHAR(255) NOT NULL DEFAULT '' "
            "COMMENT '初始密码（AES-GCM 密文 enc: 前缀）'",
            "account_roles": "account_roles VARCHAR(255) NOT NULL DEFAULT '' COMMENT '逗号分隔的角色 id'",
        },
    )

    # E1 补充：流程通用选项 + 节点字段权限（老测试库残留表不会自动补列）
    _ensure_columns(
        "approval_definition",
        {
            "options": "options TEXT NULL COMMENT '流程通用选项 JSON'",
        },
    )
    _ensure_columns(
        "approval_node",
        {
            "field_permissions": "field_permissions TEXT NULL COMMENT '节点字段权限 JSON'",
            "field_node_required": "field_node_required TEXT NULL COMMENT '节点可编辑字段必填 JSON'",
            "field_must_modify": "field_must_modify TEXT NULL COMMENT '节点可编辑字段必改 JSON'",
            "notification_config": "notification_config TEXT NULL COMMENT '节点通知配置 JSON'",
        },
    )
    _ensure_columns(
        "oa_form",
        {
            "scope_json": "scope_json TEXT NULL COMMENT '模板可见范围 JSON'",
        },
    )
    # B12 补充：微盘式空间置顶（kb_space.pinned）
    _ensure_columns(
        "kb_space",
        {
            "pinned": "pinned INT NULL DEFAULT 0 COMMENT '是否置顶'",
        },
    )

    # B9-C3 补充：人员授权台账（hr_authorization 是新表，create_all 自动建）
    # 变更轨迹的生效时间改毫秒精度 —— 同一秒内的多次状态变更要能区分先后，
    # 否则「回溯任一历史时点状态」只能精确到秒。
    _modify_column(
        "hr_authorization_event",
        "effective_at",
        "DATETIME(3) NULL DEFAULT NULL COMMENT '生效时间（毫秒精度）'",
    )

    # 0.32.0 七维分配的类型化资源引用列（人 / 机 / 料 / 样车）
    _ensure_columns(
        "task_assignment",
        {
            "person_id": "person_id BIGINT NULL COMMENT '人员 sys_user.id'",
            "equipment_id": "equipment_id BIGINT NULL COMMENT '设备 ast_equipment.id'",
            "material_id": "material_id BIGINT NULL COMMENT '物料 ast_item.id'",
            "vehicle_id": "vehicle_id BIGINT NULL COMMENT '样车 ast_prototype.id'",
        },
    )

    # 0.30.0 全站统一附件：AI 知识库条目的附件列已下线（附件落 sys_attachment）
    # 老测试库残留的 NOT NULL 列会让种子插入报 1364，必须显式删掉。
    _drop_columns("ai_knowledge", ["attachment_path", "attachment_name"])

    # 0.33.0 客户方人员备案的死列（全仓无任何写入）：模型已删，残留测试库要同步删列
    _drop_columns("crm_partner_staff", ["visitor_id"])

    # ---------------------------------------------------------------------------
    # 0.34.0 模型中心基础层：15 处扩列（65 列）+ 10 个新索引 + hr_timesheet 唯一键换列
    # 测试库用 create_all 建表：4 张新表（prj_quote / prj_rate_card / prj_process_template /
    # prj_process_template_item）自动建出，但**已存在的表不会补列**，必须显式补齐（幂等）。
    # ---------------------------------------------------------------------------
    _ensure_columns(
        "ast_bom",
        {
            "bom_type": "bom_type VARCHAR(32) NOT NULL DEFAULT '' COMMENT '字典 mc_bom_type'",
            "project_id": "project_id BIGINT NULL COMMENT '所属项目 prj_project.id'",
        },
    )
    _ensure_columns(
        "ast_bom_line",
        {
            "material_grade": "material_grade VARCHAR(64) NOT NULL DEFAULT '' COMMENT '材料牌号'",
            "heat_lot_no": "heat_lot_no VARCHAR(64) NOT NULL DEFAULT '' COMMENT '炉批号'",
            "source_type": "source_type VARCHAR(16) NOT NULL DEFAULT '' COMMENT '字典 mc_source_type'",
            "proc_route_no": "proc_route_no VARCHAR(64) NOT NULL DEFAULT '' COMMENT '工艺路线号'",
            "sop_doc_id": "sop_doc_id VARCHAR(64) NOT NULL DEFAULT '' COMMENT '作业指导书受控文件号'",
            "is_temp": "is_temp INT NOT NULL DEFAULT 0 COMMENT '临时替代料 0/1'",
        },
    )
    _ensure_columns(
        "ast_equipment",
        {
            "source": "source VARCHAR(16) NOT NULL DEFAULT 'manual' COMMENT 'manual 手工 / sync 集成同步'",
            "resource_id": "resource_id BIGINT NULL COMMENT '资源注册表 ast_resource.id（0.45.0）'",
        },
    )
    _ensure_indexes(
        "ast_equipment",
        {"ix_ast_equipment_resource_id": "CREATE INDEX ix_ast_equipment_resource_id ON ast_equipment (resource_id)"},
    )
    _ensure_columns(
        "ast_asset",
        {
            "resource_id": "resource_id BIGINT NULL COMMENT '资源注册表 ast_resource.id（0.45.0）'",
        },
    )
    _ensure_indexes(
        "ast_asset",
        {"ix_ast_asset_resource_id": "CREATE INDEX ix_ast_asset_resource_id ON ast_asset (resource_id)"},
    )
    _ensure_columns(
        "ast_item",
        {
            "inspect_status": "inspect_status VARCHAR(16) NOT NULL DEFAULT 'none' "
            "COMMENT '字典 mc_inspect_status（none/pending/inspecting/judged）'",
            "frozen_flag": "frozen_flag INT NOT NULL DEFAULT 0 COMMENT '冻结 0/1（冻结物料不可出库）'",
        },
    )
    _ensure_columns(
        "ast_prototype_loan",
        {
            "project_id": "project_id BIGINT NULL COMMENT '所属项目 prj_project.id'",
            "approver_name": "approver_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '审批人姓名'",
            "return_check": "return_check TEXT NULL COMMENT '归还检查结论'",
            "overdue": "overdue INT NOT NULL DEFAULT 0 COMMENT '逾期标记 0/1（每日扫描落库）'",
        },
    )
    _ensure_columns(
        "ast_purchase_order",
        {
            "request_id": "request_id BIGINT NULL COMMENT '来源采购申请 pur_request.id'",
            "request_no": "request_no VARCHAR(32) NOT NULL DEFAULT '' COMMENT '来源采购申请号冗余'",
            "price_unit": "price_unit VARCHAR(16) NOT NULL DEFAULT '' "
            "COMMENT '字典 mc_price_source（agreement/inquiry/single_source）'",
            "actual_date": "actual_date DATE NULL COMMENT '实际到货日期'",
        },
    )
    _ensure_columns(
        "ast_tool",
        {
            "tool_type": "tool_type VARCHAR(32) NOT NULL DEFAULT '' COMMENT '字典 mc_tool_type'",
            "diameter": "diameter NUMERIC(10,2) NULL COMMENT '直径 mm'",
            "length": "length NUMERIC(10,2) NULL COMMENT '刃长/总长 mm'",
            "coating": "coating VARCHAR(64) NOT NULL DEFAULT '' COMMENT '涂层'",
            "vendor": "vendor VARCHAR(128) NOT NULL DEFAULT '' COMMENT '供应商名称'",
            "life_threshold": "life_threshold NUMERIC(12,2) NOT NULL DEFAULT 0.00 COMMENT '寿命阈值（h）'",
            "life_used": "life_used NUMERIC(12,2) NOT NULL DEFAULT 0.00 COMMENT '已用寿命（h）'",
            "bind_machine": "bind_machine VARCHAR(64) NOT NULL DEFAULT '' COMMENT '绑定设备编号'",
            "gauge_result": "gauge_result VARCHAR(64) NOT NULL DEFAULT '' COMMENT '最近一次检定/校准结论'",
            "replaced_by": "replaced_by VARCHAR(32) NOT NULL DEFAULT '' COMMENT '被哪把刀替换（tool_no）'",
        },
    )
    _ensure_columns(
        "crm_customer",
        {
            "secrecy_level": "secrecy_level VARCHAR(16) NOT NULL DEFAULT '' COMMENT '字典 mc_secrecy_level'",
            "spec_note": "spec_note TEXT NULL COMMENT '保密/技术要求说明'",
            "cooperation_status": "cooperation_status VARCHAR(16) NOT NULL DEFAULT '' "
            "COMMENT '字典 mc_cooperation_status'",
            "admit_status": "admit_status VARCHAR(16) NOT NULL DEFAULT '' COMMENT '字典 mc_supplier_admit_status'",
            "nda_valid_to": "nda_valid_to DATE NULL COMMENT '保密协议有效期至'",
            "tax_legacy": "tax_legacy TINYINT(1) NOT NULL DEFAULT 0 COMMENT '旧证税号：跳过格式校验'",
        },
    )
    _ensure_columns(
        "hr_timesheet",
        {
            "project_id": "project_id BIGINT NULL COMMENT '所属项目 prj_project.id'",
            "wbs_id": "wbs_id BIGINT NULL COMMENT '所属 WBS 行 prj_project_task.id'",
            "kind": "kind VARCHAR(64) NOT NULL DEFAULT '' COMMENT '工种/设备名称（费率卡目录，非枚举）'",
            "category": "category VARCHAR(16) NOT NULL DEFAULT 'person' COMMENT '字典 mc_rate_category'",
        },
    )
    _ensure_columns(
        "prd_plan",
        {
            "project_id": "project_id BIGINT NULL COMMENT '所属项目 prj_project.id'",
            "check_item": "check_item TEXT NULL COMMENT '齐套/产能检查项 JSON 文本'",
            "check_result": "check_result VARCHAR(16) NOT NULL DEFAULT '' "
            "COMMENT '字典 mc_check_result（pass/fail/warn）'",
            "check_detail": "check_detail TEXT NULL COMMENT '检查明细'",
        },
    )
    _ensure_columns(
        "prj_project",
        {
            "secrecy_level": "secrecy_level VARCHAR(16) NOT NULL DEFAULT '' COMMENT '字典 mc_secrecy_level'",
            "project_type": "project_type VARCHAR(32) NOT NULL DEFAULT '' COMMENT '字典 mc_project_type'",
            "budget_man_hour": "budget_man_hour NUMERIC(12,2) NOT NULL DEFAULT 0.00 COMMENT '预算人工工时（人时）'",
            "budget_cnc_hour": "budget_cnc_hour NUMERIC(12,2) NOT NULL DEFAULT 0.00 COMMENT '预算 CNC 工时（机时）'",
            "current_revision": "current_revision VARCHAR(32) NOT NULL DEFAULT 'R0' COMMENT '当前数模/方案版本号'",
        },
    )
    _ensure_columns(
        "prj_project_task",
        {
            "wbs_code": "wbs_code VARCHAR(32) NOT NULL DEFAULT '' COMMENT 'WBS 编码（如 0100）'",
            "phase": "phase VARCHAR(32) NOT NULL DEFAULT '' COMMENT '字典 mc_phase'",
            "is_critical": "is_critical INT NOT NULL DEFAULT 0 COMMENT '关键路径 0/1'",
            "gate": "gate INT NOT NULL DEFAULT 0 COMMENT '门禁节点 0/1'",
            "auto_docs": "auto_docs VARCHAR(255) NOT NULL DEFAULT '' COMMENT '自动生成单据类型，逗号分隔'",
            "template_code": "template_code VARCHAR(32) NOT NULL DEFAULT '' COMMENT '来源工艺模板 code'",
            "actual_date": "actual_date DATE NULL COMMENT '实际完成日期'",
        },
    )
    _ensure_columns(
        "pur_request",
        {
            "demand_source": "demand_source VARCHAR(32) NOT NULL DEFAULT '' COMMENT '字典 mc_demand_source'",
            "material_category": "material_category VARCHAR(32) NOT NULL DEFAULT '' "
            "COMMENT '字典 mc_material_category'",
            "project_id": "project_id BIGINT NULL COMMENT '所属项目 prj_project.id'",
            "supplier_id": "supplier_id BIGINT NULL COMMENT '拟定供应商 crm_customer.id'",
        },
    )
    _ensure_columns(
        "vis_access_log",
        {
            "zone_level": "zone_level VARCHAR(16) NOT NULL DEFAULT '' COMMENT '当时区域分级快照'",
            "escort_name": "escort_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '陪同人姓名'",
            "device_surrender": "device_surrender VARCHAR(16) NOT NULL DEFAULT '' "
            "COMMENT '字典 mc_device_deposited（yes/no）'",
        },
    )
    _ensure_columns(
        "vis_zone",
        {
            "zone_level": "zone_level VARCHAR(16) NOT NULL DEFAULT '' COMMENT '字典 mc_zone_level'",
            "access_method": "access_method VARCHAR(16) NOT NULL DEFAULT '' COMMENT '字典 mc_access_method'",
            "cam_retention_days": "cam_retention_days INT NOT NULL DEFAULT 0 COMMENT '监控录像保留天数，0=不录像'",
            "device_surrender": "device_surrender VARCHAR(16) NOT NULL DEFAULT '' COMMENT '字典 mc_device_surrender'",
        },
    )

    # 扩列后模型带 index=True 的列（create_all 不会给已存在的表补索引）
    for _table, _col in (
        ("ast_bom", "project_id"),
        ("ast_prototype_loan", "project_id"),
        ("ast_purchase_order", "request_id"),
        ("hr_timesheet", "project_id"),
        ("hr_timesheet", "wbs_id"),
        ("prd_plan", "project_id"),
        ("prj_project", "project_type"),
        ("prj_project_task", "wbs_code"),
        ("pur_request", "project_id"),
        ("pur_request", "supplier_id"),
    ):
        _ensure_indexes(
            _table,
            {f"ix_{_table}_{_col}": f"CREATE INDEX ix_{_table}_{_col} ON {_table} ({_col})"},
        )

    # 0.41.0 导航收藏夹扩容：sys_user_pref.pref_value 255 → 1024（create_all 不改既有列）
    _ensure_columns(
        "ast_install_record",
        {"status": "status VARCHAR(16) NOT NULL DEFAULT 'pending' COMMENT 'pending/pass/fail'"},
    )
    _ensure_indexes(
        "ast_install_record",
        {"ix_ast_install_record_status": "CREATE INDEX ix_ast_install_record_status ON ast_install_record (status)"},
    )
    _modify_column("sys_user_pref", "pref_value", "VARCHAR(1024) NOT NULL DEFAULT ''")
    # 0.45.0：资源统一码在 B2 才生成，B1 阶段必须允许 NULL（唯一键 (code, deleted) 靠 MySQL
    # 「多个 NULL 不冲突」放过存量行；写成空串会让所有资源撞同一个唯一键）。
    _modify_column("ast_resource", "code", "VARCHAR(32) NULL COMMENT '统一管理编码（B2 的 17 位码）'")
    with engine.begin() as _conn:
        _conn.execute(text("UPDATE ast_resource SET code = NULL WHERE code = ''"))

    # hr_timesheet 唯一键换列：旧键（用户+日期+任务）→ 新键（加 kind 工种/设备）。
    # 新键是旧键的超集（多一列），不会比旧键更严格，存量行不会因此冲突。
    with engine.begin() as conn:
        _keys = {r[2] for r in conn.execute(text("SHOW INDEX FROM hr_timesheet")).all()}
        if "uq_hr_timesheet_user_date_task" in _keys:
            conn.execute(text("ALTER TABLE hr_timesheet DROP INDEX uq_hr_timesheet_user_date_task"))
        if "uq_hr_timesheet_user_date_task_kind" not in _keys:
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX uq_hr_timesheet_user_date_task_kind "
                    "ON hr_timesheet (user_id, work_date, task_id, kind, deleted)"
                )
            )

    # 0.51.0：WBS 工序流转扩 4 列（create_all 不给已存在的表加列）
    _ensure_columns(
        "prj_project_task",
        {
            "actual_man_hours": "actual_man_hours DECIMAL(10,2) NOT NULL DEFAULT 0",
            "actual_cnc_hours": "actual_cnc_hours DECIMAL(10,2) NOT NULL DEFAULT 0",
            "last_progress_at": "last_progress_at DATETIME NULL",
            "last_progress_by": "last_progress_by VARCHAR(64) NOT NULL DEFAULT ''",
            "suggested_man_hours": "suggested_man_hours DECIMAL(10,2) NOT NULL DEFAULT 0",
            "suggested_cnc_hours": "suggested_cnc_hours DECIMAL(10,2) NOT NULL DEFAULT 0",
        },
    )

    # 0.45.0：证书业务版本列从 `version` 改名为 `cert_version`（`BaseModel.version` 是乐观锁）。
    # `create_all` 不会改既有列 —— 测试库直接重建这张新表（无外键、无跨会话依赖数据）。
    with engine.begin() as _conn:
        _conn.execute(text("DROP TABLE IF EXISTS ast_calibration_cert"))
    Base.metadata.tables["ast_calibration_cert"].create(bind=engine)

from app.seeds import init_data as seed  # noqa: E402

_seed_session = SessionLocal()
try:
    seed.main()
finally:
    _seed_session.close()


@pytest.fixture(autouse=True)
def _reset_rate_limit_windows():
    """每个用例前清零限流窗口计数（rl:*）。

    整套测试几百次登录共用同一 IP/账号维度，60 秒窗口内必然打爆
    auth_login 20/60s 上限（20015 连环失败）。MFA 冷却等业务键（mfa_send:*）
    不受影响；单个用例内部的限流语义（如 test_login_security 的 429）也保留。
    """
    from app.core.redis import get_redis

    try:
        r = get_redis()
        keys = r.keys("rl:*")
        if keys:
            r.delete(*keys)
    except Exception:  # noqa: BLE001 Redis 不可用时不限流即可，不阻断测试
        pass
    yield


@pytest.fixture(scope="session")
def client():
    from starlette.testclient import TestClient

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture(scope="session")
def admin_headers(client):
    return _login(client, "admin", "Admin@123456")


def captcha_fields(client) -> dict:
    """获取图形验证码并直接从 Redis 读答案（测试与 dev 共用 Redis 实例）。"""
    from app.core.redis import get_redis

    r = client.get("/api/v1/auth/captcha").json()
    cid = r["data"]["captchaId"]
    return {"captchaId": cid, "captchaText": get_redis().get(f"captcha:{cid}")}


def post_login(client, username: str, password: str):
    """带图形验证码的登录请求，返回原始响应（不断言）。"""
    return client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password, **captcha_fields(client)},
    )


def uscc_no(suf: str) -> str:
    """生成符合 GB 32100-2015 字符集的 18 位统一社会信用代码样本（测试专用）。

    FB202612170001 §四.4：税号默认按 18 位统一社会信用代码校验——测试里的假税号
    （f"913401XX{suf}" 等 17/14 位）会被 422 拒绝。结构：91 + 340100（6 位数字）
    + 10 位主体码（hex 大写 ⊂ 允许字符集，补 XY）。`suf` 保证跨用例唯一
    （税号有查重，重复会 40001）。
    """
    tail = (str(suf).upper() + "XYXYXYXYXY")[:10]
    return f"91340100{tail}"


def _login(client, username: str, password: str) -> dict:
    r = post_login(client, username, password)
    data = r.json()
    assert data["code"] == 0, data
    return {"Authorization": f"Bearer {data['data']['access_token']}"}


@pytest.fixture(scope="session")
def manager_headers(client):
    return _login(client, "manager1", "Test@123456")


@pytest.fixture(scope="session")
def leader_headers(client):
    return _login(client, "leader1", "Test@123456")


def approve_instance(biz_type: str, biz_id: int, times: int = 1, comment: str = "ok") -> None:
    """在测试库中直接推进某业务单据的审批实例（F5 流程驱动用例专用）。

    与 HTTP 待办接口等价，但不受"谁有权限看到待办"影响。
    """
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.modules.approval import service as approval
    from app.modules.approval.models import ApprovalInstance, ApprovalTask
    from app.modules.auth.models import User

    db = SessionLocal()
    try:
        for _ in range(times):
            target = None
            for t in db.scalars(
                select(ApprovalTask).where(ApprovalTask.status == "pending", ApprovalTask.deleted == 0)
            ):
                inst = db.get(ApprovalInstance, t.instance_id)
                if inst and inst.biz_type == biz_type and inst.biz_id == biz_id:
                    target = t
                    break
            assert target, f"no pending task for {biz_type}/{biz_id}"
            approval.approve(db, target.id, db.get(User, target.assignee_id), comment)
            db.commit()
    finally:
        db.close()


@pytest.fixture()
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    """每个用例前清空限流计数（Redis `rl:*`）。

    限流是防滥用层（IP 维固定窗口，如门户注册 5 次/600s、门户登录 10 次/60s），
    不是业务前置条件；测试库与 dev 共用 Redis，计数**跨用例、跨进程**残留，
    会让「本用例只是又注册了一个账号」这类无关断言随机变成 20015
    （`tests/test_tender.py` 单文件就要注册 6 个以上门户账号，必然超限）。
    真要验证限流行为的用例，应在用例内自行计数并断言 429。
    """
    from app.core.redis import get_redis

    try:
        r = get_redis()
        keys = list(r.scan_iter("rl:*", count=500))
        if keys:
            r.delete(*keys)
    except Exception:  # noqa: BLE001 —— Redis 不可用时限流本身 fail-open
        pass
    yield
