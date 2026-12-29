"""全站统一回收站（软删除 → 回收站 → 保留期内禁止彻底删除）。

设计要点（与 CLAUDE.md「已知坑」对应）：

- **业务表仍用 `deleted` 标记逻辑删除**。全仓 116 张 `BaseModel` 表都有该列，
  **不给它们新增列**（否则要写 116 张表的迁移，且 `AppendOnlyModel` 表根本没有 `deleted`）。
- **删除人 / 删除时间 / 保留期到期时间**记在新增的登记表 `sys_recycle_bin`（一张表管全站）。
- **保留期**走 `sys_config` 的 `recycle.retention_days`（默认 180 天，可在系统管理调整）：
  保留期内「彻底删除」一律拒绝（错误码 30006），到期后管理员才能手工清除。
- **判定软删一律用 `deleted != 0`** —— 有 3 处历史写法把 `deleted` 赋成自身 id
  （`hr/service.py` 工时、`oa/service.py` 表单、`sales/service.py` 报价模板），
  因为那些表的唯一键里含 `deleted`，写 1 会撞键。别按 `deleted == 1` 判断。
- **恢复是通用的**：按登记表里的表名 + 主键把 `deleted` 置回 0，并回填
  `restore_fields`（用于「改名让位」的场景，如用户/角色/字典项改名成 `#del{id}`）。
- **级联软删的子行**（排程方案 → 排程行、项目 → 项目任务）会一并登记，
  恢复时一起回滚；**物理删除的子行**（任务条目、BOM 子件、流程节点）不可回退 —— 见下方已知边界。

已知边界（诚实标注，不假装闭环）：

1. 「整体替换」语义下的子行是物理删除（`db.delete` / `delete-orphan`），
   恢复父记录时这些子行**不会**回来（任务条目 / 样品、BOM 子件行、流程定义节点）。
2. 统一附件（0.30.0 `sys_attachment`）软删**不删磁盘文件**，彻底删除时由
   `PURGE_HOOKS["sys_attachment"]` 删盘 —— 回收站恢复后文件还在。头像等**未纳入统一附件**
   的历史上传仍沿用「软删即删盘」，恢复后拿不回文件。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.db import Base
from app.core.exceptions import BizException

RETENTION_KEY = "recycle.retention_days"
DEFAULT_RETENTION_DAYS = 180
#: 保留期可选档位（0.53.0：数据保护只给 30 / 90 / 180 三档，不接受任意值）
RETENTION_OPTIONS: tuple[int, ...] = (30, 90, 180)

STATUS_RECYCLED = "recycled"
STATUS_RESTORED = "restored"
STATUS_PURGED = "purged"

# 原表名 → 彻底删除前的额外清理钩子（如删除磁盘文件）
# 按**表名**而不是模块注册：同一模块下不同表的彻底删除动作不一样
# （文档要删磁盘文件，分类/文件夹不用）。
# 钩子签名 `(db, row_id, domain="")` —— `domain` 仅对复合主键表有意义（见 COMPOSITE_KEY_TABLES）。
PURGE_HOOKS: dict[str, Callable[..., None]] = {}

#: **复合主键**表：单靠 `resource_id` 定位不到唯一行，必须带上 `meta.domain`。
#: 值 = 域列名（目前只有统一附件 `sys_attachment(domain, id)`）。
COMPOSITE_KEY_TABLES: frozenset[str] = frozenset({"sys_attachment"})


# P1-32①：唯一键里**含 `deleted` 列**的表 —— 软删时不能写 `deleted = 1`。
# 这类表的唯一键形如 (业务键..., deleted)，写 1 会让同一业务键的**第二条**软删行
# 直接撞唯一键（IntegrityError → 500）。约定：软删写 `deleted = obj.id`（行 id 唯一，
# 永不撞键），恢复时统一置回 0。新增这类唯一键时必须同步登记到本集合。
DELETED_AS_ID_TABLES: frozenset[str] = frozenset(
    {
        "sys_number_rule",  # (biz_type, category_key, deleted)
        "approval_definition",  # (code, flow_version, deleted)
        "sales_quote_template",  # (key, tpl_version, deleted)
        "oa_form",  # (key, form_version, deleted)
        "oa_record_set",  # (key, deleted)
        "hr_timesheet",  # (user_id, work_date, task_id, kind, deleted)
        "prj_rate_card",  # (category, name, deleted) —— 模型中心费率卡，同名可重建
        "prj_review",  # (project_id, round_no, deleted) —— 同项目同轮次可重建
        "prj_closure",  # (project_id, deleted) —— 一个项目同时只有一张生效结项单
        "hr_employee_control",  # (employee_id, control_type, deleted)
        "hr_training_course",  # (course_no, deleted)
        "hr_training_record",  # (record_no, deleted)
        "ctr_deliverable",  # (contract_id, deliverable_no, deleted)
        "crm_supplier_scorecard",  # (customer_id, period, deleted)
        # 模型中心 0.36.0：数模资产与 CAM + MES 执行（11 张，唯一键均含 deleted）
        "das_asset_file",  # (asset_id, revision_no, deleted) —— 资产码跨版本共用，软删后可重建同版本
        "das_cam_toolpath",  # (toolpath_no, deleted)
        "das_scan_check",  # (scan_no, deleted)
        "mes_clay_batch",  # (clay_batch_no, deleted)
        "mes_clay_material",  # (material_grade, deleted)
        "mes_work_order",  # (work_order_no, deleted)
        "mes_change_request",  # (change_no, deleted)
        "mes_am_job",  # (am_job_no, deleted)
        "mes_coat_job",  # (coat_job_no, deleted)
        "mes_kitting",  # (kitting_no, deleted)
        "mes_outsourcing_handover",  # (handover_no, deleted)
        "mes_outsourcing_node",  # (outsourcing_id, node_code, deleted)
        "mes_outsourcing",  # (order_no, deleted)
        # 模型中心 0.37.0：质量体系 + 资产运维（12 张，唯一键均含 deleted）
        "qms_inspection",  # (inspection_no, deleted)
        "qms_controlled_doc",  # (doc_no, deleted)
        "qms_nonconformity",  # (ncr_no, deleted)
        "qms_capa",  # (capa_no, deleted)
        "qms_internal_audit",  # (audit_no, deleted)
        "qms_kpi",  # (kpi_code, period, deleted)
        "ast_maint_order",  # (order_no, deleted)
        "ast_calibration",  # (calib_no, deleted)
        "ast_fixture",  # (fixture_no, deleted)
        "ast_software_license",  # (license_no, deleted)
        "ast_plate_log",  # (plate_no, deleted)
        "ast_turntable_job",  # (job_no, deleted)
        # 0.45.0 资产计量与校准（7 张 BaseModel，唯一键均含 deleted）
        "ast_resource",  # (legacy_type, legacy_id / legacy_code, code) + deleted
        "ast_metrology_instrument",  # (instrument_no, deleted)
        "ast_calibration_plan",  # (plan_no, deleted) + (instrument_id, plan_date, deleted)
        "ast_calibration_cert",  # (cert_no, version, deleted)
        "ast_metrology_agency",  # (code, deleted)
        "ast_calibration_exemption",  # (exemption_no, deleted)
        "ast_strong_inspect_standard",  # (category_code, deleted)
        "ast_check_template",  # (template_no, deleted)
        "ast_check_record",  # (check_no, deleted)
        "ast_uncertainty_record",  # (record_no, deleted)
        "ast_crm_batch",  # (batch_no, deleted)
        "ast_crm_issue",  # (issue_no, deleted)
        "ast_resource_code_seq",  # (segment_key, year, deleted)
        "ast_resource_alias",  # (alias_code, deleted)
        "ast_asset_category",  # (full_code, deleted)
        "ast_detection_task",  # (task_no, deleted)
        "ast_impact_trace",  # (trace_no, deleted)
        "ast_install_record",  # (install_no, deleted)
        "ast_modification_order",  # (mod_no, deleted)
        # 0.48.0 资源扫码盘点
        "ast_resource_check",  # (check_no, deleted)
        "ast_resource_check_item",  # (check_id, resource_id, deleted)
        # 模型中心 0.38.0：EHS + 交付 + 集成（8 张，唯一键均含 deleted；
        # `intg_job` 无业务唯一键，**刻意不登记**）
        "ehs_env_record",  # (point_code, record_date, shift, deleted)
        "ehs_oven_record",  # (oven_record_no, deleted)
        "ehs_chemical",  # (chemical_code, deleted)
        "ehs_waste_record",  # (waste_no, deleted)
        "ehs_energy_record",  # (energy_no, deleted)
        "ehs_destroy_record",  # (destroy_no, deleted)
        "prj_shipment_leg",  # (leg_no, deleted)
        "prj_shipment",  # (shipment_no, deleted)
        "intg_link",  # (link_key, deleted)
    }
)

# 彻底删除时**禁止级联清理**的子表（只追加的合规留痕 / 审计表，删了就是毁灭证据）
PURGE_PROTECTED_TABLES: frozenset[str] = frozenset(
    {
        "prj_shipment_event",  # 只追加在途/异常轨迹留痕，不进一键清空

        "crm_supplier_list_snapshot",  # 合格名录签名快照：证据防篡改保留

        "sys_audit_log",
        "sys_audit_failure",
        "hr_authorization_event",
        "vis_access_log",
        "vis_nda",
        "kb_link_log",
        # 模型中心 0.37.0：受控文件台账是体系文件（手册/程序/作业指导书）的发放与批准记录，
        # 客户审厂要看 —— 登记在这里是为了**日后有人给它加子表外键时**，
        # 回收站级联清理不会顺手把证据清掉（今天本表没有子表，这一条是前瞻闸门）
        "qms_controlled_doc",
        # 模型中心 0.38.0：销毁单是「谁在什么时候销毁了什么、谁见证的」—— 合规证据，
        # 与受控文件同口径（同时进 maintenance.RETAINED_AUDIT_TABLES，一键清空也不碰）
        "ehs_destroy_record",
        # 集成执行任务是对外推送的留痕（失败原因本身就是要留的东西），且**没有删除端点**
        "intg_job",
        # 模型中心 0.39.0：调度扫描发现记录（只追加，没有「已处理」列、更没有删除端点）——
        # 「什么时候发现过什么风险」本身就是证据，与审计日志同口径
        # （同时进 maintenance.RETAINED_AUDIT_TABLES，一键清空也不碰）
        "mc_scan_log",
        # 0.54.0：API Key 调用历史（只追加的接口调用证据，无改删端点）
        "sys_api_key_call_log",
    }
)


def _soft_delete_value(obj: Any, model: Any) -> int:
    """软删标记值：唯一键含 deleted 的表写行 id，其余写 1。"""
    table = getattr(model, "__tablename__", "") or ""
    if table in DELETED_AS_ID_TABLES:
        return int(getattr(obj, "id", 0) or 0) or 1
    return 1


def register_purge_hook(table_name: str, hook: Callable[..., None]) -> None:
    """注册某张表的彻底删除钩子（如删磁盘文件）。

    钩子签名统一为 `(db, row_id, domain="")` —— 复合主键表需要域才能定位到行。
    """
    PURGE_HOOKS[table_name] = hook


def _domain_of(entry: Any) -> str:
    """回收站条目的域（复合主键表的第二主键，登记时写在 `meta.domain`）。"""
    if entry.table_name not in COMPOSITE_KEY_TABLES:
        return ""
    meta = _json_load(entry.meta)
    return str(meta.get("domain", "") or "")


def retention_days(db: Session) -> int:
    """保留期天数（sys_config `recycle.retention_days`，默认 180）。"""
    from app.modules.settings.service import get_value

    raw = (get_value(db, RETENTION_KEY, "") or "").strip()
    try:
        days = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_RETENTION_DAYS
    return days if days > 0 else DEFAULT_RETENTION_DAYS


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _json_load(raw: str | None) -> Any:
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return {}


def _title_of(obj: Any, fallback: str = "") -> str:
    # FB202612170001 §四.10：DictItem 等模型的展示文本在 `label` 字段 —— 不进回落清单
    # 会让回收站条目显示成「#127」裸 id。放最后：只在 title/name/code/no/subject 全缺时启用。
    for attr in ("title", "name", "code", "no", "subject", "label"):
        val = getattr(obj, attr, None)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return fallback or f"#{getattr(obj, 'id', '')}"


def track(
    db: Session,
    model: Any,
    obj: Any,
    *,
    user: Any = None,
    title: str = "",
    module: str = "",
    resource: str = "",
    restore_fields: dict[str, Any] | None = None,
    cascade: Sequence[tuple[Any, Sequence[int]]] | None = None,
    meta: dict[str, Any] | None = None,
) -> Any:
    """把一条已软删的记录登记进回收站（**不改动 deleted 标记**）。

    用于两种场景：
    1. `soft_delete()` 内部调用；
    2. 调用方自己设了特殊 `deleted` 值（如 `deleted = obj.id` 让唯一键不撞）时，
       先自己改标记，再调本函数登记。
    """

    # 删除预演（0.53.0）：请求带 `?dry_run=1` → 只评估关联影响、**一个字节都不写**。
    # 放在 `track`（而不是 `soft_delete`）是为了覆盖「直接调 track 登记回收站」的删除端点；
    # 事务不会 commit，异常处理器把影响清单包成正常信封返回。
    from app.common import impact as impact_mod

    if impact_mod.DRY_RUN.get():
        raise impact_mod.ImpactPreview(impact_mod.impact_of(db, model, obj), title=title or _title_of(obj))

    from app.modules.recycle.models import RecycleBin

    now = datetime.now()
    days = retention_days(db)
    cascade_meta: list[dict[str, Any]] = []
    for child_model, ids in cascade or []:
        ids = [int(i) for i in ids]
        if not ids:
            continue
        cascade_meta.append({"table": child_model.__tablename__, "ids": ids})
    payload = dict(meta or {})
    payload["cascade"] = cascade_meta

    entry = RecycleBin(
        module=module or (model.__module__.rsplit(".", 1)[-1] if model else ""),
        table_name=getattr(model, "__tablename__", ""),
        resource=resource or getattr(model, "__name__", ""),
        resource_id=int(getattr(obj, "id", 0) or 0),
        title=title or _title_of(obj),
        deleted_by=getattr(user, "id", None),
        deleted_by_name=getattr(user, "name", "") or "",
        deleted_at=now,
        purge_after=now + timedelta(days=days),
        status=STATUS_RECYCLED,
        restore_fields=_json_dump(restore_fields or {}),
        meta=_json_dump(payload),
    )
    db.add(entry)
    db.flush()
    return entry


def soft_delete(
    db: Session,
    model: Any,
    obj: Any,
    *,
    user: Any = None,
    title: str = "",
    module: str = "",
    resource: str = "",
    restore_fields: dict[str, Any] | None = None,
    cascade: Sequence[tuple[Any, Sequence[int]]] | None = None,
    meta: dict[str, Any] | None = None,
) -> Any:
    """软删除一条记录并登记进回收站（返回回收站条目）。

    P1-32①：唯一键含 `deleted` 的表写 `deleted = obj.id`（见 DELETED_AS_ID_TABLES），
    其余表写 1。判定软删一律 `deleted != 0`，两种写法都能被正确识别。

    删除预演（0.53.0）挂在 `track()` 上（见该函数），这里只做软删 + 登记。
    """
    if hasattr(obj, "deleted"):
        obj.deleted = _soft_delete_value(obj, model)
    for child_model, ids in cascade or []:
        if not ids:
            continue
        for cid in ids:
            child = db.get(child_model, cid)
            if child is not None and hasattr(child, "deleted"):
                child.deleted = _soft_delete_value(child, child_model)
    return track(
        db,
        model,
        obj,
        user=user,
        title=title,
        module=module,
        resource=resource,
        restore_fields=restore_fields,
        cascade=cascade,
        meta=meta,
    )


def _model_for_table(table_name: str):
    """表名 → ORM 模型类（找不到返回 None）。"""
    for mapper in Base.registry.mappers:
        tbl = getattr(mapper, "local_table", None)
        if tbl is not None and tbl.name == table_name:
            return mapper.class_
    return None


def _restore_row(db: Session, table_name: str, row_id: int, restore_fields: dict[str, Any], domain: str = "") -> None:
    """按 ORM 恢复一行：置 deleted=0、回填让位字段、**递增 version**。

    P1-32②：旧实现用 `tbl.update()` 绕过 ORM —— 不递增 `version`（乐观锁失效，
    并发恢复/编辑会互相覆盖）且不校验行是否存在（恢复一条已被物理删掉的行会
    静默成功，条目状态却变成 restored）。

    复合主键表（`sys_attachment`）按 `(domain, id)` 定位 —— `db.get` 传元组即可。
    """
    from sqlalchemy.exc import IntegrityError

    model = _model_for_table(table_name)
    if model is None:
        raise BizException(R.RECYCLE_RESTORE_FAILED, f"数据表 {table_name} 未登记 ORM 模型，无法恢复")
    ident: Any = (domain, row_id) if domain else row_id
    row = db.get(model, ident)
    if row is None:
        raise BizException(R.RECYCLE_RESTORE_FAILED, f"{table_name}#{row_id} 已不存在，无法恢复")
    if hasattr(row, "deleted"):
        row.deleted = 0
    for key, val in restore_fields.items():
        if hasattr(row, key):
            setattr(row, key, val)
    if hasattr(row, "version"):
        row.version = (row.version or 0) + 1
    if hasattr(row, "update_time"):
        row.update_time = datetime.now()
    try:
        with db.begin_nested():  # 唯一键撞车只回滚本行，不毒化外层事务
            db.flush()
    except IntegrityError as exc:
        raise BizException(
            R.RECYCLE_RESTORE_FAILED,
            f"恢复 {table_name}#{row_id} 失败：唯一键已被占用（原记录可能已被重建）",
        ) from exc


def restore_entry(db: Session, entry: Any) -> None:
    """恢复一条回收站记录（含级联软删的子行）。"""
    if entry.status != STATUS_RECYCLED:
        raise BizException(R.RECYCLE_NOT_RECYLED, "该记录不在回收站中，无法恢复")
    tbl = Base.metadata.tables.get(entry.table_name)
    if tbl is None:
        raise BizException(R.RECYCLE_RESTORE_FAILED, f"数据表 {entry.table_name} 不存在，无法恢复")
    _restore_row(db, entry.table_name, entry.resource_id, _json_load(entry.restore_fields), _domain_of(entry))
    for child in _json_load(entry.meta).get("cascade", []):
        child_table = child.get("table", "")
        ctbl = Base.metadata.tables.get(child_table)
        if ctbl is None or "deleted" not in ctbl.c:
            continue
        for cid in [int(i) for i in child.get("ids", [])]:
            _restore_row(db, child_table, cid, {})
    entry.status = STATUS_RESTORED
    entry.update_time = datetime.now()


def _purge_children(db: Session, table_name: str, row_id: int, depth: int = 0) -> list[str]:
    """P1-32③：彻底删除前先清掉**未登记在 cascade 里**的子表行，否则要么留下孤儿行，
    要么外键直接报错（500）。

    按 `Base.metadata` 的外键反射找出所有指向该表的子表，逐个按外键列删行（递归一层
    深度，覆盖「子表还有孙表」）。命中 `PURGE_PROTECTED_TABLES`（只追加的审计/合规留痕）
    的子表**不删**，改为抛错让管理员先人工处理 —— 证据不能被回收站顺手清掉。
    """
    if depth > 2:
        return []
    parent = Base.metadata.tables.get(table_name)
    if parent is None:
        return []
    cleaned: list[str] = []
    for tbl in Base.metadata.tables.values():
        if tbl.name == table_name or "id" not in tbl.c:
            continue
        for col in tbl.c:
            fks = [fk for fk in col.foreign_keys if fk.column.table is parent and fk.column.name == "id"]
            if not fks:
                continue
            if tbl.name in PURGE_PROTECTED_TABLES:
                raise BizException(
                    R.RECYCLE_PURGE_BLOCKED,
                    f"{table_name}#{row_id} 仍被合规留痕表 {tbl.name} 引用，禁止彻底删除",
                )
            child_ids = [int(i) for i in db.scalars(select(tbl.c.id).where(col == row_id)).all()]
            if not child_ids:
                break
            db.execute(tbl.delete().where(col == row_id))
            cleaned.append(tbl.name)
            # 孙表按**子行自己的 id** 递归（不是父行 id）
            for cid in child_ids:
                cleaned.extend(_purge_children(db, tbl.name, cid, depth + 1))
            break
    return cleaned


def purge_entry(db: Session, entry: Any, user: Any = None) -> None:
    """彻底删除一条回收站记录 —— **保留期内一律拒绝**。"""
    if entry.status != STATUS_RECYCLED:
        raise BizException(R.RECYCLE_NOT_RECYLED, "该记录不在回收站中")
    now = datetime.now()
    if entry.purge_after and now < entry.purge_after:
        days = (entry.purge_after - now).days + 1
        raise BizException(
            R.RECYCLE_RETENTION_ACTIVE,
            f"该记录处于保留期内，还需 {days} 天才能彻底删除（到期日 {entry.purge_after:%Y-%m-%d}）",
        )
    domain = _domain_of(entry)
    tbl = Base.metadata.tables.get(entry.table_name)
    if tbl is not None:
        _purge_children(db, entry.table_name, entry.resource_id)
    hook = PURGE_HOOKS.get(entry.table_name)
    if hook is not None:
        hook(db, entry.resource_id, domain)
    if tbl is not None:
        conds = [tbl.c.id == entry.resource_id]
        if domain and "domain" in tbl.c:
            conds.append(tbl.c.domain == domain)
        db.execute(tbl.delete().where(*conds))
    entry.status = STATUS_PURGED
    entry.purged_at = now
    entry.purged_by = getattr(user, "id", None)
    entry.update_time = now


def recycled_rows(db: Session, module: str = "") -> list[Any]:
    """回收站条目列表（按删除时间倒序）。"""
    from app.modules.recycle.models import RecycleBin

    stmt = select(RecycleBin).where(RecycleBin.status == STATUS_RECYCLED)
    if module:
        stmt = stmt.where(RecycleBin.module == module)
    return list(db.scalars(stmt.order_by(RecycleBin.deleted_at.desc())).all())
