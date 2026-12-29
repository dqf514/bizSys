"""新表登记闸门（模型中心 S1–S6 共 42 张）—— 漏登记一处就是线上事故。

三条机械口径，全部从 SQLAlchemy 元数据**推导**，不是抄一份清单（抄清单只能守住「今天没漏」，
推导能守住「以后加表别漏」）：

1. **一键清空必须覆盖每一张新表** —— 落 `_PURGE_TABLES`（子表在前）或
   `RETAINED_AUDIT_TABLES`（合规证据，一行都不能少）。
   **漏登记的直接后果**：清空工具会重置 `sys_number_seq`，残留表下次取号从 1 重来，
   直接撞唯一键（`Duplicate entry 'LJ202611210001'`）。
2. **唯一键含 `deleted` 的表必须在 `recycle.DELLETED_AS_ID_TABLES`** ——
   否则软删写 `deleted = 1` 会让同一业务键的第二条软删行撞唯一键（500）。
3. **四张合规表必须在 `recycle.PURGE_PROTECTED_TABLES`** ——
   回收站级联清理不许顺手把证据清掉。

另外守住 `mc_scan_log` 的特殊口径：它是 `AppendOnlyModel`（无 `deleted` 列），
**只追加、不发号、无改删端点** → 进保留集、**不进**清空集。
"""

from __future__ import annotations

from sqlalchemy import UniqueConstraint

# 显式导入全部新域模型（元数据里没有的表推导不出来）
import app.modules.digitalasset.models  # noqa: F401
import app.modules.ehs.models  # noqa: F401
import app.modules.integration.models  # noqa: F401
import app.modules.mes.models  # noqa: F401
import app.modules.modelcenter.models  # noqa: F401
import app.modules.quality.models  # noqa: F401
from app.common.models import Base
from app.common.recycle import DELETED_AS_ID_TABLES, PURGE_PROTECTED_TABLES
from app.modules.maintenance.service import _PURGE_TABLES, RETAINED_AUDIT_TABLES

#: 新表前缀（五个新域 + 平台层）
NEW_PREFIXES = ("das_", "mes_", "qms_", "ehs_", "mc_", "intg_")

#: 落在既有域里的新表（没有统一前缀，只能显式列）
NEW_EXTRA = {
    "prj_quote",
    "prj_review",
    "prj_review_item",
    "prj_task_progress_log",
    "prj_rate_card",
    "prj_cost_ledger",
    "prj_shipment",
    "prj_closure",
    "prj_process_template",
    "prj_process_template_item",
    "ast_maint_order",
    "ast_calibration",
    "ast_fixture",
    "ast_software_license",
    "ast_plate_log",
    "ast_turntable_job",
    # 0.45.0 计量与校准（8 张）
    "ast_resource",
    "ast_resource_event",
    "ast_metrology_instrument",
    "ast_calibration_plan",
    "ast_calibration_cert",
    "ast_metrology_agency",
    "ast_calibration_exemption",
    "ast_strong_inspect_standard",
    "ast_check_template",
    "ast_check_record",
    "ast_uncertainty_record",
    "ast_uncertainty_component",
    "ast_crm_batch",
    "ast_crm_issue",
    "ast_trace_node",
    "ast_trace_edge",
    "ast_resource_code_seq",
    "ast_resource_alias",
    "ast_asset_category",
    "ast_detection_task",
    "ast_impact_trace",
    "ast_impact_trace_item",
    "ast_install_record",
    "ast_modification_order",
    # 0.48.0 资源扫码盘点
    "ast_resource_check",
    "ast_resource_check_item",
    "ctr_deliverable",
    "ops_action_item",
    "ast_stock_reservation",
    "ast_material_req",
    "ast_material_req_item",
    "prd_plan_revision",
    "crm_supplier_cert",
    "crm_supplier_list_snapshot",
    "crm_supplier_audit",
    "crm_supplier_audit_item",
    "crm_supplier_scorecard",
    "prj_shipment_leg",
    "prj_shipment_event",
    "hr_training_course",
    "hr_training_record",
    "hr_learning_record",
}

#: 四张合规证据表（回收站级联清理不许碰）
COMPLIANCE_TABLES = ("mc_scan_log", "intg_job", "ehs_destroy_record", "qms_controlled_doc")

NEW_TABLES = sorted(t for t in Base.metadata.tables if t.startswith(NEW_PREFIXES) or t in NEW_EXTRA)
PURGE = [m.__tablename__ for m in _PURGE_TABLES]
PURGE_SET = set(PURGE)
RETAINED_SET = {m.__tablename__ for m in RETAINED_AUDIT_TABLES}


def _unique_with_deleted(table_name: str) -> bool:
    table = Base.metadata.tables[table_name]
    if "deleted" not in table.c:
        return False
    return any(
        isinstance(c, UniqueConstraint) and "deleted" in {col.name for col in c.columns} for c in table.constraints
    )


def test_new_table_count_is_stable():
    """68 张（0.45.0 B1a/B1b 各 +8；0.47.0 资源总控 +3、合规 +5；0.48.0 扫码盘点 +2）
    —— 数量变了口径该跟着改。"""
    assert len(NEW_TABLES) == 87, NEW_TABLES


def test_every_new_table_is_purge_or_retained():
    missing = [t for t in NEW_TABLES if t not in PURGE_SET and t not in RETAINED_SET]
    assert not missing, (
        f"新表没登记进「一键清空」清单：{missing} —— "
        "漏登记会让该表在清空后残留旧单号，下次取号从 1 重来直接撞唯一键"
    )


def test_scan_log_is_retained_not_purged():
    """`mc_scan_log` 只追加、不发号、无改删端点 → 进保留集、不进清空集。"""
    assert "mc_scan_log" in RETAINED_SET
    assert "mc_scan_log" not in PURGE_SET
    # 它是 AppendOnlyModel：没有 deleted / version / update_time
    cols = set(Base.metadata.tables["mc_scan_log"].c.keys())
    assert "deleted" not in cols
    assert "version" not in cols
    assert "update_time" not in cols


def test_retained_tables_are_never_purged():
    """保留集与清空集不许有交集 —— 交集等于「既是证据又会被清空」。"""
    overlap = PURGE_SET & RETAINED_SET
    assert not overlap, overlap


def test_compliance_tables_are_purge_protected():
    missing = [t for t in COMPLIANCE_TABLES if t not in PURGE_PROTECTED_TABLES]
    assert not missing, f"合规证据表没进 recycle.PURGE_PROTECTED_TABLES：{missing}"


def test_unique_with_deleted_tables_are_registered():
    """唯一键含 `deleted` 的新表必须登记 `DELETED_AS_ID_TABLES`（软删写行 id，不写 1）。"""
    need = sorted(t for t in NEW_TABLES if _unique_with_deleted(t))
    assert need, "推导不出任何「唯一键含 deleted」的表 —— 元数据导入可能没到位"
    missing = [t for t in need if t not in DELETED_AS_ID_TABLES]
    assert not missing, f"唯一键含 deleted 却没登记：{missing}（软删会撞唯一键 → 500）"


def test_purge_order_child_before_parent():
    """子表在前 —— 反过来会被外键 / 引用完整性拦住。"""
    pairs = [
        ("prj_review_item", "prj_review"),
        ("prj_process_template_item", "prj_process_template"),
        # 跨域：设备台账排在引用它的两张表之前（0.32.0 明令不加外键，但删除顺序仍要对）
        ("ast_equipment", "task_assignment"),
        ("ast_equipment", "hr_authorization"),
    ]
    wrong = [(child, parent) for child, parent in pairs if PURGE.index(child) > PURGE.index(parent)]
    assert not wrong, f"清空顺序错了（子表必须在父表前）：{wrong}"
