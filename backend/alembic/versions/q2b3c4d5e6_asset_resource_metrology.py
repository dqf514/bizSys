"""资产计量与校准（B1a，0.45.0）：资源注册表 + 器具 / 计划 / 证书 / 机构 / 豁免 / 强检标准。

**只建表、只加两列**（`ast_equipment.resource_id` / `ast_asset.resource_id`），并把存量
`ast_calibration` 一次性回填成新器具台账与证书版本库。

口径（与模型 docstring 一致）：

- **不建外键**：资源 / 器具 / 机构之间是软引用，存在性由写入时校验。
- **唯一键含 `deleted`**：软删写行 id（`recycle.DELETED_AS_ID_TABLES`）。
- **回填不用取号器**：部署顺序是 `alembic upgrade head` → `init_data`，号规则此时还不存在；
  这里用确定性旧码 `JL-LEG-{id}` / `RS-LEG-{id}` / `JG-LEG-{序号}`。
- **迁移不 import app 模型/服务**：只做 `op.*` + 裸 SQL，保证 `check_migration_drift.py`
  的 fake-op 重放可执行。
- 旧 `ast_calibration` 保持原样（端点仍可写；菜单改指向新证书页）。存量证书文件只记录
  `legacy_file_path`，不复制磁盘文件（B5 再搬进统一附件）。

Revision ID: q2b3c4d5e6
Revises: p2b3c4d5e6
Create Date: 2026-12-14
"""

from __future__ import annotations

from datetime import date

import sqlalchemy as sa

from alembic import op

revision = "q2b3c4d5e6"
down_revision = "p2b3c4d5e6"
branch_labels = None
depends_on = None

_BASE_COLS = [
    sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
    sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
    sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建人"),
    sa.Column("update_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
    sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新人"),
    sa.Column("version", sa.Integer(), nullable=True, comment="乐观锁版本"),
    sa.Column("deleted", sa.Integer(), server_default="0", nullable=False, comment="逻辑删除 0/1"),
]

_NEW_TABLES = (
    "ast_resource_event",
    "ast_calibration_cert",
    "ast_calibration_plan",
    "ast_calibration_exemption",
    "ast_metrology_instrument",
    "ast_metrology_agency",
    "ast_strong_inspect_standard",
    "ast_resource",
)

_INDEXES: dict[str, tuple[str, ...]] = {
    "ast_resource": (
        "code",
        "name",
        "object_type",
        "legacy_type",
        "legacy_id",
        "legacy_code",
        "dept_id",
        "status",
        "next_calibration_date",
    ),
    "ast_resource_event": ("resource_id", "event_type"),
    "ast_metrology_instrument": (
        "instrument_no",
        "resource_id",
        "resource_code",
        "instrument_name",
        "category",
        "next_date",
        "status",
        "mandatory",
        "agency_id",
    ),
    "ast_calibration_plan": ("plan_no", "instrument_id", "instrument_no", "plan_date", "plan_type", "source", "status"),
    "ast_calibration_cert": ("cert_no", "is_latest", "instrument_id", "conclusion", "issue_date", "valid_to"),
    "ast_metrology_agency": ("code", "name", "type", "qual_valid_to", "status"),
    "ast_calibration_exemption": ("exemption_no", "instrument_id", "valid_to", "status"),
    "ast_strong_inspect_standard": ("category_code", "status"),
}

_CALIB_TYPE_MAP = {"internal": "verify", "external": "calibrate"}
_CONCLUSION_MAP = {"pass": "qualified", "adjust": "qualified", "fail": "unqualified"}


def _bind():
    return op.get_bind()


def _exec(sql: str, **params):
    return _bind().execute(sa.text(sql), params)


def _resource_id_for_code(code: str) -> tuple[int | None, str, str]:
    row = _exec(
        "SELECT id, code, legacy_code FROM ast_resource "
        "WHERE deleted = 0 AND (legacy_code = :c OR (code IS NOT NULL AND code = :c)) "
        "ORDER BY id ASC LIMIT 1",
        c=code,
    ).first()
    if row is None:
        return None, "", ""
    return int(row[0]), (row[1] or ""), (row[2] or "")


def _ensure_manual_resource(code: str, name: str) -> tuple[int | None, str, str]:
    rid, c1, c2 = _resource_id_for_code(code)
    if rid is not None:
        return rid, c1, c2
    _exec(
        "INSERT INTO ast_resource "
        "(legacy_type, legacy_id, legacy_code, name, object_type, source, status, "
        " metrology_required, metrology_status, create_time, update_time, version, deleted) "
        "VALUES ('manual', NULL, :code, :name, 'instrument', 'manual', 'in_use', 1, 'pending', now(), now(), 0, 0)",
        code=code,
        name=name or code,
    )
    rid, c1, c2 = _resource_id_for_code(code)
    return rid, c1, c2


def _status_of(rows: list, today: date) -> str:
    latest = rows[-1]
    valid_to = latest["valid_until"]
    result = (latest["result"] or "").strip()
    if result == "fail":
        return "stopped"
    if valid_to is not None and valid_to < today:
        return "stopped"
    if result in ("pass", "adjust"):
        return "qualified"
    return "pending"


def _backfill_resources() -> None:
    """设备 / 固定资产 → 资源注册表（只取未删行；状态映射与 resource_registry 一致）。"""
    _exec(
        "INSERT INTO ast_resource "
        "(legacy_type, legacy_id, legacy_code, name, object_type, source, status, "
        " category_code, category_name, dept_id, dept_name, location, custodian_id, custodian_name, "
        " original_value, purchase_date, enable_date, create_time, update_time, version, deleted) "
        "SELECT 'equipment', e.id, e.equipment_no, e.name, 'equipment', 'equipment', "
        "  CASE e.status WHEN 'running' THEN 'in_use' WHEN 'maintenance' THEN 'repairing' "
        "       WHEN 'fault' THEN 'to_repair' WHEN 'scrapped' THEN 'scrapped' ELSE 'idle' END, "
        "  COALESCE(e.category, ''), COALESCE(e.category, ''), e.dept_id, COALESCE(e.dept_name, ''), "
        "  COALESCE(e.location, ''), e.owner_id, COALESCE(e.owner_name, ''), "
        "  e.original_value, e.purchase_date, e.commission_date, now(), now(), 0, 0 "
        "FROM ast_equipment e "
        "WHERE e.deleted = 0 AND NOT EXISTS ("
        "  SELECT 1 FROM ast_resource r WHERE r.legacy_type = 'equipment' AND r.legacy_id = e.id AND r.deleted = 0)"
    )
    _exec(
        "INSERT INTO ast_resource "
        "(legacy_type, legacy_id, legacy_code, name, object_type, source, status, "
        " category_code, category_name, dept_id, dept_name, location, custodian_id, custodian_name, "
        " original_value, net_value, purchase_date, create_time, update_time, version, deleted) "
        "SELECT 'fixed_asset', a.id, a.asset_no, a.name, 'fixed_asset', 'fixed_asset', "
        "  CASE a.status WHEN 'repaired' THEN 'repairing' WHEN 'idle' THEN 'idle' "
        "       WHEN 'scrapped' THEN 'scrapped' ELSE 'in_use' END, "
        "  COALESCE(a.category, ''), COALESCE(a.category, ''), a.dept_id, COALESCE(a.dept_name, ''), "
        "  COALESCE(a.location, ''), a.custodian_id, COALESCE(a.custodian_name, ''), "
        "  a.original_value, a.net_value, a.purchase_date, now(), now(), 0, 0 "
        "FROM ast_asset a "
        "WHERE a.deleted = 0 AND NOT EXISTS ("
        "  SELECT 1 FROM ast_resource r WHERE r.legacy_type = 'fixed_asset' AND r.legacy_id = a.id AND r.deleted = 0)"
    )
    _exec(
        "UPDATE ast_equipment e JOIN ast_resource r "
        "  ON r.legacy_type = 'equipment' AND r.legacy_id = e.id AND r.deleted = 0 "
        "SET e.resource_id = r.id WHERE e.resource_id IS NULL"
    )
    _exec(
        "UPDATE ast_asset a JOIN ast_resource r "
        "  ON r.legacy_type = 'fixed_asset' AND r.legacy_id = a.id AND r.deleted = 0 "
        "SET a.resource_id = r.id WHERE a.resource_id IS NULL"
    )


def _backfill_agencies() -> None:
    rows = _exec(
        "SELECT DISTINCT agency FROM ast_calibration "
        "WHERE deleted = 0 AND agency IS NOT NULL AND agency <> '' ORDER BY agency"
    ).fetchall()
    for idx, row in enumerate(rows, start=1):
        name = str(row[0]).strip()
        if not name:
            continue
        exists = _exec(
            "SELECT id FROM ast_metrology_agency WHERE deleted = 0 AND name = :n LIMIT 1", n=name
        ).first()
        if exists is not None:
            continue
        _exec(
            "INSERT INTO ast_metrology_agency "
            "(code, name, type, status, qual_type, create_time, update_time, version, deleted) "
            "VALUES (:code, :name, 'calibration', 'active', '', now(), now(), 0, 0)",
            code=f"JG-LEG-{idx:04d}",
            name=name,
        )


def _backfill_instruments() -> None:
    today = date.today()
    rows = _exec(
        "SELECT id, calib_no, asset_no, asset_name, calib_type, agency, calib_date, valid_until, "
        "       cycle_days, result, file_path, status "
        "FROM ast_calibration WHERE deleted = 0 AND asset_no IS NOT NULL AND asset_no <> '' "
        "ORDER BY asset_no ASC, id ASC"
    ).mappings().all()
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(str(row["asset_no"]), []).append(dict(row))

    for asset_no, group in grouped.items():
        group.sort(key=lambda r: (r.get("calib_date") or date.min, r.get("id") or 0))
        latest = group[-1]
        rid, rid_code, rid_legacy = _ensure_manual_resource(asset_no, latest.get("asset_name") or asset_no)
        if rid is None:
            continue
        resource_code = rid_code or rid_legacy or asset_no
        instrument_no = f"JL-LEG-{group[0]['id']}"
        exists = _exec(
            "SELECT id FROM ast_metrology_instrument WHERE deleted = 0 AND instrument_no = :n LIMIT 1",
            n=instrument_no,
        ).first()
        if exists is not None:
            continue
        cycle_days = int(latest.get("cycle_days") or 0) or None
        cycle_months = cycle_days // 30 if cycle_days and cycle_days % 30 == 0 else None
        status = _status_of(group, today)
        category = _CALIB_TYPE_MAP.get((latest.get("calib_type") or "").strip(), "calibrate")
        _exec(
            "INSERT INTO ast_metrology_instrument "
            "(instrument_no, resource_id, resource_code, instrument_name, category, cycle_months, cycle_days, "
            " last_date, next_date, status, agency_name, last_cert_no, trace_type, "
            " create_time, update_time, version, deleted) "
            "VALUES (:no, :rid, :rc, :name, :cat, :cm, :cd, :last, :nxt, :st, :agency, :cert, "
            "        'external', now(), now(), 0, 0)",
            no=instrument_no,
            rid=rid,
            rc=resource_code,
            name=(latest.get("asset_name") or asset_no)[:128],
            cat=category,
            cm=cycle_months,
            cd=cycle_days,
            last=latest.get("calib_date"),
            nxt=latest.get("valid_until"),
            st=status,
            agency=(latest.get("agency") or "")[:128],
            cert=(latest.get("calib_no") or "")[:64],
        )
        inst_id = _exec(
            "SELECT id FROM ast_metrology_instrument WHERE instrument_no = :no LIMIT 1", no=instrument_no
        ).scalar()

        # 证书版本：同一 calib_no 在组内只出现一次（ast_calibration 唯一键），按签发日排序
        for version, row in enumerate(group, start=1):
            conclusion = _CONCLUSION_MAP.get((row.get("result") or "").strip(), "qualified")
            if (row.get("status") or "active") == "void":
                conclusion = conclusion or "qualified"
            _exec(
                "INSERT INTO ast_calibration_cert "
                "(cert_no, cert_version, is_latest, version_count, prev_version_id, instrument_id, instrument_no, "
                " resource_id, instrument_name, cert_type, agency_name, conclusion, issue_date, valid_to, "
                " legacy_file_path, create_time, update_time, version, deleted) "
                "VALUES (:cert, :ver, :latest, :cnt, NULL, :iid, :ino, :rid, :iname, :ctype, :agency, :conc, "
                "        :issue, :valid, :legacy, now(), now(), 0, 0)",
                cert=(row.get("calib_no") or "")[:64],
                ver=version,
                latest=1 if version == len(group) else 0,
                cnt=len(group),
                iid=inst_id,
                ino=instrument_no,
                rid=rid,
                iname=(row.get("asset_name") or asset_no)[:128],
                ctype=_CALIB_TYPE_MAP.get((row.get("calib_type") or "").strip(), category),
                agency=(row.get("agency") or "")[:128],
                conc=conclusion,
                issue=row.get("calib_date"),
                valid=row.get("valid_until"),
                legacy=(row.get("file_path") or "")[:500],
            )
        # 回写资源的计量字段
        _exec(
            "UPDATE ast_resource SET metrology_required = 1, metrology_status = :st, "
            " last_calibration_date = :last, next_calibration_date = :nxt WHERE id = :rid",
            st=status,
            last=latest.get("calib_date"),
            nxt=latest.get("valid_until"),
            rid=rid,
        )


def upgrade() -> None:
    # ---------------- 资源注册表 ----------------
    op.create_table(
        "ast_resource",
        *_BASE_COLS,
        sa.Column("code", sa.String(32), nullable=True, comment="统一管理编码（B2 的 17 位码）"),
        sa.Column("name", sa.String(128), server_default="", nullable=False, comment="资源名称"),
        sa.Column("object_type", sa.String(24), server_default="other", nullable=False, comment="对象类型"),
        sa.Column("legacy_type", sa.String(24), server_default="manual", nullable=False, comment="来源域"),
        sa.Column("legacy_id", sa.BigInteger(), nullable=True, comment="来源域行 id"),
        sa.Column("legacy_code", sa.String(64), server_default="", nullable=False, comment="来源域业务编号"),
        sa.Column("source", sa.String(16), server_default="manual", nullable=False, comment="来源"),
        sa.Column("gate_code", sa.String(16), server_default="", nullable=False),
        sa.Column("gate_name", sa.String(64), server_default="", nullable=False),
        sa.Column("category_code", sa.String(16), server_default="", nullable=False),
        sa.Column("category_name", sa.String(64), server_default="", nullable=False),
        sa.Column("sub_category_code", sa.String(16), server_default="", nullable=False),
        sa.Column("sub_category_name", sa.String(64), server_default="", nullable=False),
        sa.Column("company_code", sa.String(16), server_default="", nullable=False),
        sa.Column("dept_id", sa.BigInteger(), nullable=True),
        sa.Column("dept_name", sa.String(128), server_default="", nullable=False),
        sa.Column("site_code", sa.String(16), server_default="", nullable=False),
        sa.Column("location", sa.String(128), server_default="", nullable=False),
        sa.Column("custodian_id", sa.BigInteger(), nullable=True),
        sa.Column("custodian_name", sa.String(64), server_default="", nullable=False),
        sa.Column("status", sa.String(24), server_default="in_use", nullable=False, comment="生命周期 12 态"),
        sa.Column("metrology_required", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("metrology_status", sa.String(16), server_default="", nullable=False),
        sa.Column("last_calibration_date", sa.Date(), nullable=True),
        sa.Column("next_calibration_date", sa.Date(), nullable=True),
        sa.Column("original_value", sa.Numeric(14, 2), nullable=True),
        sa.Column("net_value", sa.Numeric(14, 2), nullable=True),
        sa.Column("purchase_date", sa.Date(), nullable=True),
        sa.Column("enable_date", sa.Date(), nullable=True),
        sa.Column("scrap_date", sa.Date(), nullable=True),
        sa.Column("remark", sa.String(500), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("legacy_type", "legacy_id", "deleted", name="uq_ast_resource_legacy"),
        sa.UniqueConstraint("legacy_type", "legacy_code", "deleted", name="uq_ast_resource_legacy_code"),
        sa.UniqueConstraint("code", "deleted", name="uq_ast_resource_code"),
    )

    op.create_table(
        "ast_resource_event",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=False),
        sa.Column("event_type", sa.String(24), nullable=False),
        sa.Column("ref_type", sa.String(24), server_default="", nullable=False),
        sa.Column("ref_id", sa.BigInteger(), nullable=True),
        sa.Column("ref_no", sa.String(64), server_default="", nullable=False),
        sa.Column("summary", sa.String(255), server_default="", nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("operator_id", sa.BigInteger(), nullable=True),
        sa.Column("operator_name", sa.String(64), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "ast_metrology_instrument",
        *_BASE_COLS,
        sa.Column("instrument_no", sa.String(32), nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("resource_code", sa.String(64), server_default="", nullable=False),
        sa.Column("instrument_name", sa.String(128), server_default="", nullable=False),
        sa.Column("model", sa.String(64), server_default="", nullable=False),
        sa.Column("spec", sa.String(255), server_default="", nullable=False),
        sa.Column("serial_no", sa.String(64), server_default="", nullable=False),
        sa.Column("manufacturer", sa.String(128), server_default="", nullable=False),
        sa.Column("measure_range", sa.String(128), server_default="", nullable=False),
        sa.Column("accuracy", sa.String(64), server_default="", nullable=False),
        sa.Column("category", sa.String(16), server_default="calibrate", nullable=False),
        sa.Column("mandatory", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("strong_category", sa.String(32), server_default="", nullable=False),
        sa.Column("legal_org", sa.String(128), server_default="", nullable=False),
        sa.Column("cycle_months", sa.Integer(), nullable=True),
        sa.Column("cycle_days", sa.Integer(), nullable=True),
        sa.Column("last_date", sa.Date(), nullable=True),
        sa.Column("next_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("agency_id", sa.BigInteger(), nullable=True),
        sa.Column("agency_name", sa.String(128), server_default="", nullable=False),
        sa.Column("site_code", sa.String(16), server_default="", nullable=False),
        sa.Column("dept_name", sa.String(128), server_default="", nullable=False),
        sa.Column("custodian_id", sa.BigInteger(), nullable=True),
        sa.Column("custodian_name", sa.String(64), server_default="", nullable=False),
        sa.Column("last_cert_no", sa.String(64), server_default="", nullable=False),
        sa.Column("stop_reason", sa.String(255), server_default="", nullable=False),
        sa.Column("applicable_standard", sa.String(255), server_default="", nullable=False),
        sa.Column("limit_params", sa.String(300), server_default="", nullable=False),
        sa.Column("trace_type", sa.String(16), server_default="external", nullable=False),
        sa.Column("exempt_reason", sa.String(300), server_default="", nullable=False),
        sa.Column("exempt_approver", sa.String(64), server_default="", nullable=False),
        sa.Column("remark", sa.String(500), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("instrument_no", "deleted", name="uq_ast_metrology_instrument_no"),
    )

    op.create_table(
        "ast_calibration_plan",
        *_BASE_COLS,
        sa.Column("plan_no", sa.String(32), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("instrument_no", sa.String(32), server_default="", nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("instrument_name", sa.String(128), server_default="", nullable=False),
        sa.Column("plan_type", sa.String(16), server_default="calibrate", nullable=False),
        sa.Column("plan_date", sa.Date(), nullable=False),
        sa.Column("freq_type", sa.String(16), server_default="month", nullable=False),
        sa.Column("freq_value", sa.Integer(), nullable=True),
        sa.Column("last_date", sa.Date(), nullable=True),
        sa.Column("owner_id", sa.BigInteger(), nullable=True),
        sa.Column("owner_name", sa.String(64), server_default="", nullable=False),
        sa.Column("remind_days", sa.Integer(), server_default="30", nullable=False),
        sa.Column("source", sa.String(16), server_default="manual", nullable=False),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("done_date", sa.Date(), nullable=True),
        sa.Column("done_by", sa.String(64), server_default="", nullable=False),
        sa.Column("cert_id", sa.BigInteger(), nullable=True),
        sa.Column("cert_no", sa.String(64), server_default="", nullable=False),
        sa.Column("agency_name", sa.String(128), server_default="", nullable=False),
        sa.Column("sent_date", sa.Date(), nullable=True),
        sa.Column("expect_back_at", sa.Date(), nullable=True),
        sa.Column("send_no", sa.String(32), server_default="", nullable=False),
        sa.Column("remark", sa.String(500), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_no", "deleted", name="uq_ast_calibration_plan_no"),
        sa.UniqueConstraint("instrument_id", "plan_date", "deleted", name="uq_ast_calibration_plan_slot"),
    )

    op.create_table(
        "ast_calibration_cert",
        *_BASE_COLS,
        sa.Column("cert_no", sa.String(64), nullable=False),
        sa.Column("cert_version", sa.Integer(), server_default="1", nullable=False, comment="证书版本号"),
        sa.Column("is_latest", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("version_count", sa.Integer(), server_default="1", nullable=False),
        sa.Column("prev_version_id", sa.BigInteger(), nullable=True),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("instrument_no", sa.String(32), server_default="", nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("instrument_name", sa.String(128), server_default="", nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=True),
        sa.Column("cert_type", sa.String(16), server_default="calibrate", nullable=False),
        sa.Column("agency_id", sa.BigInteger(), nullable=True),
        sa.Column("agency_name", sa.String(128), server_default="", nullable=False),
        sa.Column("conclusion", sa.String(16), server_default="qualified", nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("uncertainty", sa.String(128), server_default="", nullable=False),
        sa.Column("limit_scope", sa.String(300), server_default="", nullable=False),
        sa.Column("ocr_extracted", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("ocr_text", sa.Text(), nullable=True),
        sa.Column("uploaded_by", sa.String(64), server_default="", nullable=False),
        sa.Column("legacy_file_path", sa.String(500), server_default="", nullable=False),
        sa.Column("remark", sa.String(500), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cert_no", "cert_version", "deleted", name="uq_ast_calibration_cert_version"),
    )

    op.create_table(
        "ast_metrology_agency",
        *_BASE_COLS,
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("type", sa.String(16), server_default="calibration", nullable=False),
        sa.Column("credit_code", sa.String(32), server_default="", nullable=False),
        sa.Column("qual_type", sa.String(16), server_default="", nullable=False),
        sa.Column("qual_no", sa.String(80), server_default="", nullable=False),
        sa.Column("qual_valid_to", sa.Date(), nullable=True),
        sa.Column("scope", sa.String(500), server_default="", nullable=False),
        sa.Column("contact", sa.String(64), server_default="", nullable=False),
        sa.Column("phone", sa.String(40), server_default="", nullable=False),
        sa.Column("address", sa.String(200), server_default="", nullable=False),
        sa.Column("rating", sa.String(4), server_default="", nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("last_eval_at", sa.Date(), nullable=True),
        sa.Column("last_eval_conclusion", sa.String(300), server_default="", nullable=False),
        sa.Column("crm_customer_id", sa.BigInteger(), nullable=True),
        sa.Column("remark", sa.String(300), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", "deleted", name="uq_ast_metrology_agency_code"),
    )

    op.create_table(
        "ast_calibration_exemption",
        *_BASE_COLS,
        sa.Column("exemption_no", sa.String(32), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("resource_id", sa.BigInteger(), nullable=True),
        sa.Column("reason", sa.String(300), server_default="", nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("approved_by", sa.String(64), server_default="", nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("remark", sa.String(300), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("exemption_no", "deleted", name="uq_ast_calibration_exemption_no"),
    )

    op.create_table(
        "ast_strong_inspect_standard",
        *_BASE_COLS,
        sa.Column("category_code", sa.String(32), nullable=False),
        sa.Column("category_name", sa.String(64), nullable=False),
        sa.Column("examples", sa.String(256), server_default="", nullable=False),
        sa.Column("cycle_months", sa.Integer(), server_default="12", nullable=False),
        sa.Column("legal_org", sa.String(128), server_default="", nullable=False),
        sa.Column("legal_org_code", sa.String(64), server_default="", nullable=False),
        sa.Column("basis", sa.String(256), server_default="", nullable=False),
        sa.Column("status", sa.String(16), server_default="enabled", nullable=False),
        sa.Column("remark", sa.String(500), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("category_code", "deleted", name="uq_ast_strong_inspect_standard_code"),
    )

    for table, cols in _INDEXES.items():
        for col in cols:
            op.create_index(f"ix_{table}_{col}", table, [col])

    # ---------------- 既有表加资源锚点 ----------------
    op.add_column("ast_equipment", sa.Column("resource_id", sa.BigInteger(), nullable=True, comment="资源注册表 id"))
    op.add_column("ast_asset", sa.Column("resource_id", sa.BigInteger(), nullable=True, comment="资源注册表 id"))
    op.create_index("ix_ast_equipment_resource_id", "ast_equipment", ["resource_id"])
    op.create_index("ix_ast_asset_resource_id", "ast_asset", ["resource_id"])

    # ---------------- 回填 ----------------
    _backfill_resources()
    _backfill_agencies()
    _backfill_instruments()


def downgrade() -> None:
    op.drop_index("ix_ast_asset_resource_id", table_name="ast_asset")
    op.drop_index("ix_ast_equipment_resource_id", table_name="ast_equipment")
    op.drop_column("ast_asset", "resource_id")
    op.drop_column("ast_equipment", "resource_id")
    for table, cols in reversed(tuple(_INDEXES.items())):
        for col in reversed(cols):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    for table in _NEW_TABLES:
        op.drop_table(table)
