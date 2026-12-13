"""数据质量诊断（模型中心 0.39.0）—— **只读、不 commit、绝不改数据**。

两个诊断面：

- **悬空软引用**（`orphans`）：跨域引用一律不建 DB 外键（见 CLAUDE.md「跨域资源引用不建外键」，
  加外键会把「一键清空」与回收站的删除顺序绑死），存在性只在**写入时**校验。于是存量数据
  可能留下指向已删 / 从未存在的主数据的行 —— 这里把这类行**找出来给管理员看**。
  **刻意不清洗**：把 `hr_authorization.scope_device_id` 置空等于把「限某设备」放宽成
  「不限设备」，那是**放宽权限**；其余的悬空引用要由业务侧人工判断后修正。
- **重复行**（`duplicates`）：`prj_cost_ledger` 没有唯一索引（幂等靠「先查后插」），
  `prj_quote` 的版本号唯一性也在 service 校验 —— 并发 / 历史数据可能留下同键多行。

外加 `summary()`：扫描日志累计 + **当前风险**（`scan.live_counts`，与扫描采集器共用同一套
谓词，不另写一套口径）+ 两个诊断面的计数。

诊断查询对**每一条**都包 SAVEPOINT：某张表在当前库不存在时只跳过那一条并在出参里标
`skipped` / `error`，整个接口不 500（与产能看板「无台账数据」降级同思路）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.modules.modelcenter import scan as scan_svc
from app.modules.modelcenter.models import ScanLog

logger = logging.getLogger("bizsys.modelcenter.qc")

#: 诊断结果里最多带多少行样本
DEFAULT_SAMPLE_LIMIT = 200


@dataclass(frozen=True)
class OrphanCheck:
    """一条悬空软引用检查：源表某列的值在目标表里找不到。

    `numeric=True` 表示该列是数字 id（`IS NOT NULL` 即可，不需要 `<> ''`）。
    """

    code: str
    label: str
    table: str
    column: str
    ref_table: str
    ref_column: str
    label_column: str = ""
    numeric: bool = False


def _to_project(code: str, label: str, table: str, no_col: str) -> OrphanCheck:
    """「某单据的 `project_no` → `prj_project.project_no`」这一类检查（占了一半以上）。"""
    return OrphanCheck(code, label, table, "project_no", "prj_project", "project_no", no_col)


def _to_equipment(code: str, label: str, table: str, no_col: str) -> OrphanCheck:
    """「某单据的 `equipment_no` → `ast_equipment.equipment_no`」这一类检查。"""
    return OrphanCheck(code, label, table, "equipment_no", "ast_equipment", "equipment_no", no_col)


def _assignment(dimension: str, label: str, ref_table: str) -> OrphanCheck:
    """七维分配的类型化引用列（0.32.0：`person_id` / `equipment_id` / `material_id` / `vehicle_id`）。"""
    return OrphanCheck(
        f"assignment_{dimension}",
        label,
        "task_assignment",
        f"{dimension}_id",
        ref_table,
        "id",
        "task_id",
        numeric=True,
    )


#: 悬空软引用清单（**表名 / 列名全是代码常量，无用户输入**，可以安全拼进 SQL）
ORPHAN_CHECKS: tuple[OrphanCheck, ...] = (
    _to_project("clay_batch_project", "油泥批次 → 项目", "mes_clay_batch", "clay_batch_no"),
    _to_project("work_order_project", "工单 → 项目", "mes_work_order", "work_order_no"),
    _to_project("change_request_project", "变更单 → 项目", "mes_change_request", "change_no"),
    _to_project("am_job_project", "增材作业 → 项目", "mes_am_job", "am_job_no"),
    _to_project("coat_job_project", "涂装作业 → 项目", "mes_coat_job", "coat_job_no"),
    _to_project("kitting_project", "齐套单 → 项目", "mes_kitting", "kitting_no"),
    _to_project("outsourcing_project", "外协单 → 项目", "mes_outsourcing", "order_no"),
    _to_project("inspection_project", "检验单 → 项目", "qms_inspection", "inspection_no"),
    _to_project("ncr_project", "不合格单 → 项目", "qms_nonconformity", "ncr_no"),
    _to_project("capa_project", "CAPA → 项目", "qms_capa", "capa_no"),
    _to_project("turntable_project", "转台作业 → 项目", "ast_turntable_job", "job_no"),
    OrphanCheck("capa_ncr", "CAPA → 不合格单", "qms_capa", "ncr_no", "qms_nonconformity", "ncr_no", "capa_no"),
    _to_equipment("maint_equipment", "保养工单 → 设备台账", "ast_maint_order", "order_no"),
    _to_equipment("license_equipment", "软件许可 → 设备台账", "ast_software_license", "license_no"),
    OrphanCheck(
        "turntable_work_order",
        "转台作业 → 工单",
        "ast_turntable_job",
        "work_order_no",
        "mes_work_order",
        "work_order_no",
        "job_no",
    ),
    OrphanCheck(
        "turntable_plate", "转台作业 → 平台", "ast_turntable_job", "plate_no", "ast_plate_log", "plate_no", "job_no"
    ),
    _assignment("person", "任务分配（人）→ 账号", "sys_user"),
    _assignment("equipment", "任务分配（机）→ 设备", "ast_equipment"),
    _assignment("material", "任务分配（料）→ 物料", "ast_item"),
    _assignment("vehicle", "任务分配（样车）→ 样件", "ast_prototype"),
    OrphanCheck(
        "authorization_device",
        "人员授权 → 设备",
        "hr_authorization",
        "scope_device_id",
        "ast_equipment",
        "id",
        "user_id",
        numeric=True,
    ),
)

ORPHAN_CHECK_BY_CODE: dict[str, OrphanCheck] = {c.code: c for c in ORPHAN_CHECKS}


@dataclass(frozen=True)
class DuplicateCheck:
    """一条重复行检查：同 `columns` 组合出现多行。"""

    code: str
    label: str
    table: str
    columns: tuple[str, ...]
    label_column: str
    extra_where: str = ""


#: 重复行清单。成本台账刻意**只看非人工来源**：人工行（`source_type='manual'`）没有来源单号，
#: 同一项目同类型多行是合法的。
DUPLICATE_CHECKS: tuple[DuplicateCheck, ...] = (
    DuplicateCheck(
        "cost_ledger_source",
        "成本归集同来源多行",
        "prj_cost_ledger",
        ("project_id", "source_type", "source_no", "cost_type"),
        "source_no",
        "t.source_type <> 'manual' AND t.source_no <> ''",
    ),
    DuplicateCheck(
        "quote_version",
        "项目报价同版本多行",
        "prj_quote",
        ("project_id", "version_no"),
        "version_no",
        "t.version_no <> ''",
    ),
)

DUPLICATE_CHECK_BY_CODE: dict[str, DuplicateCheck] = {c.code: c for c in DUPLICATE_CHECKS}


# ---------------- 悬空软引用 ----------------


def _orphan_sql(check: OrphanCheck) -> str:
    not_blank = "t.{col} IS NOT NULL" if check.numeric else "t.{col} IS NOT NULL AND t.{col} <> ''"
    return (
        f"SELECT t.id AS row_id, t.{check.column} AS ref_value, "
        f"{'t.' + check.label_column if check.label_column else 't.id'} AS row_label "
        f"FROM {check.table} t "
        f"LEFT JOIN {check.ref_table} r ON r.{check.ref_column} = t.{check.column} AND r.deleted = 0 "
        f"WHERE t.deleted = 0 AND {not_blank.format(col=check.column)} AND r.id IS NULL "
        f"ORDER BY t.id LIMIT :limit"
    )


def _orphan_count_sql(check: OrphanCheck) -> str:
    not_blank = "t.{col} IS NOT NULL" if check.numeric else "t.{col} IS NOT NULL AND t.{col} <> ''"
    return (
        f"SELECT COUNT(*) FROM {check.table} t "
        f"LEFT JOIN {check.ref_table} r ON r.{check.ref_column} = t.{check.column} AND r.deleted = 0 "
        f"WHERE t.deleted = 0 AND {not_blank.format(col=check.column)} AND r.id IS NULL"
    )


def orphan_counts(db: Session) -> list[dict[str, Any]]:
    """每条检查的悬空行数（单条失败只影响它自己，标 `skipped`）。"""
    out: list[dict[str, Any]] = []
    for check in ORPHAN_CHECKS:
        item: dict[str, Any] = {
            "code": check.code,
            "label": check.label,
            "table": check.table,
            "column": check.column,
            "refTable": check.ref_table,
            "refColumn": check.ref_column,
            "count": 0,
            "skipped": False,
            "error": "",
        }
        try:
            with db.begin_nested():
                item["count"] = int(db.scalar(text(_orphan_count_sql(check))) or 0)
        except Exception as exc:  # noqa: BLE001 单条诊断失败不拖垮整个接口
            logger.warning("悬空引用诊断跳过：%s（%s）", check.code, exc)
            item["skipped"] = True
            item["error"] = str(exc)[:200]
        out.append(item)
    return out


def orphans(db: Session, *, code: str = "", limit: int = DEFAULT_SAMPLE_LIMIT) -> dict[str, Any]:
    """悬空软引用样本（只读诊断，**不改数据**）。

    Args:
        code: 只看某一条检查（空 = 全部）。
        limit: 样本行上限（每条检查各自截断）。
    """
    checks = [ORPHAN_CHECK_BY_CODE[code]] if code in ORPHAN_CHECK_BY_CODE else list(ORPHAN_CHECKS)
    counts = {c["code"]: c for c in orphan_counts(db)}
    items: list[dict[str, Any]] = []
    for check in checks:
        meta = counts.get(check.code, {})
        if meta.get("skipped"):
            continue
        try:
            with db.begin_nested():
                rows = db.execute(text(_orphan_sql(check)).bindparams(limit=int(limit))).mappings().all()
        except Exception as exc:  # noqa: BLE001
            logger.warning("悬空引用样本读取失败：%s（%s）", check.code, exc)
            continue
        for row in rows:
            items.append(
                {
                    "code": check.code,
                    "label": check.label,
                    "table": check.table,
                    "column": check.column,
                    "refTable": check.ref_table,
                    "refColumn": check.ref_column,
                    "rowId": int(row["row_id"]),
                    "rowLabel": "" if row["row_label"] is None else str(row["row_label"]),
                    "refValue": "" if row["ref_value"] is None else str(row["ref_value"]),
                }
            )
    return {
        "total": sum(int(c.get("count") or 0) for c in counts.values()),
        "checks": list(counts.values()),
        "items": items,
    }


# ---------------- 重复行 ----------------


def duplicates(db: Session, *, code: str = "", limit: int = DEFAULT_SAMPLE_LIMIT) -> dict[str, Any]:
    """同键多行的分组（只读诊断，**不合并、不删除**）。"""
    checks = [DUPLICATE_CHECK_BY_CODE[code]] if code in DUPLICATE_CHECK_BY_CODE else list(DUPLICATE_CHECKS)
    groups: list[dict[str, Any]] = []
    total = 0
    for check in checks:
        cols = ", ".join(f"t.{c}" for c in check.columns)
        where = "t.deleted = 0" + (f" AND {check.extra_where}" if check.extra_where else "")
        sql = (
            f"SELECT {cols}, COUNT(*) AS cnt, GROUP_CONCAT(t.id ORDER BY t.id) AS ids "
            f"FROM {check.table} t WHERE {where} "
            f"GROUP BY {cols} HAVING COUNT(*) > 1 ORDER BY cnt DESC, {cols} "
            f"LIMIT :limit"
        )
        try:
            with db.begin_nested():
                rows = db.execute(text(sql).bindparams(limit=int(limit))).mappings().all()
        except Exception as exc:  # noqa: BLE001
            logger.warning("重复行诊断跳过：%s（%s）", check.code, exc)
            continue
        for row in rows:
            cnt = int(row["cnt"])
            total += cnt
            ids = [int(x) for x in str(row["ids"] or "").split(",") if x]
            groups.append(
                {
                    "code": check.code,
                    "label": check.label,
                    "table": check.table,
                    "columns": list(check.columns),
                    "key": {c: ("" if row[c] is None else str(row[c])) for c in check.columns},
                    "count": cnt,
                    "ids": ids,
                }
            )
    return {"total": total, "groups": groups}


# ---------------- 汇总 ----------------


def summary(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """数据质量总览：扫描留痕累计 + 当前风险 + 两个诊断面计数。"""
    by_kind: dict[str, int] = {}
    for kind, cnt in db.execute(select(ScanLog.kind, func.count()).group_by(ScanLog.kind)).all():
        by_kind[kind] = int(cnt)
    by_severity: dict[str, int] = {}
    for sev, cnt in db.execute(select(ScanLog.severity, func.count()).group_by(ScanLog.severity)).all():
        by_severity[sev or "warn"] = int(cnt)
    last_scan = db.scalar(select(func.max(ScanLog.scan_date)))

    live = scan_svc.live_counts(db, today)
    orphan = orphan_counts(db)
    dup = duplicates(db, limit=1)

    return {
        "scanLog": {
            "total": sum(by_kind.values()),
            "byKind": [
                {"kind": k, "kindText": scan_svc.KIND_LABELS.get(k, k), "count": v}
                for k, v in sorted(by_kind.items())
            ],
            "bySeverity": [{"severity": k, "count": v} for k, v in sorted(by_severity.items())],
            "lastScanDate": last_scan.isoformat() if last_scan else "",
        },
        "live": [
            {
                "kind": k,
                "kindText": scan_svc.KIND_LABELS.get(k, k),
                "count": int(v),
                "link": scan_svc.KIND_LINKS.get(k, ""),
            }
            for k, v in live.items()
        ],
        "liveTotal": sum(int(v) for v in live.values()),
        "orphans": {
            "total": sum(int(c["count"]) for c in orphan),
            "checks": orphan,
        },
        "duplicates": {"total": int(dup["total"])},
    }


__all__ = [
    "ORPHAN_CHECKS",
    "DUPLICATE_CHECKS",
    "orphans",
    "orphan_counts",
    "duplicates",
    "summary",
]
