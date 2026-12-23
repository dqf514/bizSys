"""模型中心 BI / 看板（0.39.0）—— 跨域**只读**聚合，**不 commit**。

四个只读视图 + 一个幂等重算动作：

| 函数 | 端点 | 权限 |
| --- | --- | --- |
| `summary` | `GET /modelcenter/bi/summary` | `modelcenter:bi:view` |
| `cost` | `GET /modelcenter/bi/cost` | `modelcenter:bi:view` |
| `recalc_cost` | `POST /modelcenter/bi/cost/recalc` | `project:cost:recalc` |
| `project_lifecycle` | `GET /modelcenter/views/project-lifecycle` | `modelcenter:view:lifecycle` |
| `quality_view` | `GET /modelcenter/views/quality` | `modelcenter:view:quality` |
| `resource_cost` | `GET /modelcenter/views/resource-cost` | `modelcenter:view:resourceCost` |

口径（别改）：

- **成本只有一个算法** —— 逐项目汇总一律调 `project/service.py::cost_summary`
  （基线 = `source_type='quote'`，实际 = 其余来源）；本模块**不另写一套**。
  成本**永不**与 `fin_settlement` 合并。
- **重算不改人工结果** —— 工单完工行只补缺失（金额 0 是占位，人工核过价的行不许被覆盖回 0）；
  外协验收行的金额以单据 `price` 为权威，已存在但不一致时**就地更新**；
  报价基线只补缺失（基线是审批通过那一刻的快照）。
- **「当前风险」与扫描日志分开** —— `live_counts` 现算（与扫描采集器共用谓词），
  `mc_scan_log` 只回答「什么时候发现过」。
- 状态标签一律来自 `status_canon` / `project.flows` / 各域 service 的枚举表，
  **本模块不新增任何中文枚举值**（状态值永远是英文码）。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.asset.maint_models import MaintOrder, TurntableJob
from app.modules.ehs.models import EnergyRecord
from app.modules.mes.models import Outsourcing, WorkOrder
from app.modules.modelcenter import scan as scan_svc
from app.modules.modelcenter import status_canon, wiring
from app.modules.project import service as project_svc
from app.modules.project.flows import PROJECT_STATUS_LABELS
from app.modules.project.gates import evaluate_gates
from app.modules.project.models import (
    Project,
    ProjectClosure,
    ProjectCostLedger,
    ProjectQuote,
    ProjectReview,
    ProjectReviewItem,
    ProjectShipment,
    ProjectTask,
)
from app.modules.quality import service as quality_svc
from app.modules.quality.models import Capa, ControlledDoc, Inspection, InternalAudit, Nonconformity, QualityKpi

#: 重算 / 列表出参里最多带多少条明细
MAX_ITEMS = 200

#: 成本口径说明（服务端下发，**前端不写死口径文案**）
COST_CALIBER = (
    "基线 = 已批准项目报价折算的成本行（source_type=quote）；"
    "实际 = 其余来源（工单 / 外协 / 工时 / 人工）之和；"
    "工单完工行金额为 0 是占位（待核价），不参与「实际」的业务含义判断；"
    "成本归集与财务结算单是两本账，永不合并。"
)
COST_CALIBER_EN = (
    "Baseline = cost rows derived from approved project quotes (source_type=quote); "
    "actual = every other source (work order / outsourcing / timesheet / manual). "
    "A work-order row with amount 0 is a placeholder awaiting pricing. "
    "Cost ledger and finance settlements are separate books and are never merged."
)


# ---------------- 小工具 ----------------


def _count(db: Session, model: Any, *where: Any) -> int:
    return int(db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def _group(db: Session, model: Any, col: Any, *where: Any) -> dict[str, int]:
    rows = db.execute(select(col, func.count()).select_from(model).where(*where).group_by(col)).all()
    return {(k or ""): int(v) for k, v in rows}


def _rate(num: int | float, den: int | float) -> float:
    return round(float(num) * 100 / float(den), 2) if den else 0.0


def _status_rows(counts: dict[str, int], flow_code: str) -> list[dict[str, Any]]:
    return [
        {"status": k, "statusText": status_canon.label_of(flow_code, k), "count": v}
        for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def _cost_totals(db: Session, project_id: int | None = None) -> dict[str, Any]:
    """跨项目成本汇总（与 `project/service.py::cost_summary` 同一套分桶）。"""
    stmt = (
        select(
            ProjectCostLedger.cost_type,
            ProjectCostLedger.source_type,
            func.coalesce(func.sum(ProjectCostLedger.amount), 0),
        )
        .where(ProjectCostLedger.deleted == 0)
        .group_by(ProjectCostLedger.cost_type, ProjectCostLedger.source_type)
    )
    if project_id is not None:
        stmt = stmt.where(ProjectCostLedger.project_id == project_id)
    # 口径只有一份：`project/service.py::cost_buckets`（含 variance / baselineByType / actualByType）
    return project_svc.cost_buckets(db.execute(stmt).all())


def _cost_by_period(db: Session, project_id: int | None = None) -> list[dict[str, Any]]:
    """按期间：报价基线与实际成本**分列，绝不相加**（FB202612150009）。

    旧版直接 `sum(amount)` 把基线（预算）与实际成本加进同一个数
    （实测 376,000 + 301,300 = 677,300），管理层会误判成本翻倍。
    口径与 `project/service.py::cost_buckets` 一致：基线 = `source_type='quote'`，实际 = 其余来源。
    """
    stmt = (
        select(
            ProjectCostLedger.period,
            ProjectCostLedger.source_type,
            func.coalesce(func.sum(ProjectCostLedger.amount), 0),
        )
        .where(ProjectCostLedger.deleted == 0)
        .group_by(ProjectCostLedger.period, ProjectCostLedger.source_type)
        .order_by(ProjectCostLedger.period)
    )
    if project_id is not None:
        stmt = stmt.where(ProjectCostLedger.project_id == project_id)
    buckets: dict[str, dict[str, float]] = {}
    for period, source_type, amount in db.execute(stmt).all():
        b = buckets.setdefault(period or "", {"baseline": 0.0, "actual": 0.0})
        if source_type == "quote":
            b["baseline"] += float(amount or 0)
        else:
            b["actual"] += float(amount or 0)
    return [
        {"period": p, "baseline": round(v["baseline"], 2), "actual": round(v["actual"], 2)}
        for p, v in sorted(buckets.items())
    ]


def _require_project(db: Session, project_id: int) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.deleted != 0:
        raise BizException(R.GENERIC_NOT_FOUND, "项目不存在")
    return project


def _projects(db: Session, project_id: int | None = None, limit: int = MAX_ITEMS) -> list[Project]:
    if project_id is not None:
        return [_require_project(db, project_id)]
    return list(db.scalars(select(Project).where(Project.deleted == 0).order_by(Project.id.desc()).limit(limit)).all())


# ---------------- 1. 总览 ----------------


def summary(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """全站 KPI 总览：项目 / 工单 / 质量 / 资产 / 交付 / 成本 / 扫描。"""
    day = today or date.today()

    projects = _group(db, Project, Project.status, Project.deleted == 0)
    work_orders = _group(db, WorkOrder, WorkOrder.status, WorkOrder.deleted == 0)
    wo_total = sum(work_orders.values())
    wo_done = work_orders.get("done", 0)

    ins_total = _count(db, Inspection, Inspection.deleted == 0)
    ins_judged = _count(db, Inspection, Inspection.deleted == 0, Inspection.status == "judged")
    ins_pass = _count(
        db, Inspection, Inspection.deleted == 0, Inspection.status == "judged", Inspection.result == "pass"
    )
    ins_fail = _count(
        db, Inspection, Inspection.deleted == 0, Inspection.status == "judged", Inspection.result == "fail"
    )

    shipments = _group(db, ProjectShipment, ProjectShipment.status, ProjectShipment.deleted == 0)
    live = scan_svc.live_counts(db, day)
    last_scan = db.scalar(select(func.max(scan_svc.ScanLog.scan_date)))
    cost = _cost_totals(db)

    return {
        "asOf": day.isoformat(),
        "project": {
            "total": sum(projects.values()),
            "open": sum(v for k, v in projects.items() if k not in ("closed", "cancelled")),
            "byStatus": [
                {"status": k, "statusText": PROJECT_STATUS_LABELS.get(k, k), "count": v}
                for k, v in sorted(projects.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
        },
        "workOrder": {
            "total": wo_total,
            "done": wo_done,
            "doneRate": _rate(wo_done, wo_total),
            "byStatus": _status_rows(work_orders, "mes_work_order"),
        },
        "quality": {
            "inspections": ins_total,
            "judged": ins_judged,
            "pass": ins_pass,
            "fail": ins_fail,
            "passRate": _rate(ins_pass, ins_judged),
            "ncrOpen": _count(db, Nonconformity, Nonconformity.deleted == 0, Nonconformity.status != "closed"),
            "capaOpen": _count(db, Capa, Capa.deleted == 0, Capa.status != "closed"),
            "capaOverdue": _count(
                db,
                Capa,
                Capa.deleted == 0,
                Capa.status != "closed",
                Capa.due_date.is_not(None),
                Capa.due_date < day,
            ),
            "audits": _count(db, InternalAudit, InternalAudit.deleted == 0),
        },
        "asset": {
            "maintOrders": _count(db, MaintOrder, MaintOrder.deleted == 0),
            "turntableJobs": _count(db, TurntableJob, TurntableJob.deleted == 0),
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
        },
        "delivery": {
            "total": sum(shipments.values()),
            "signed": shipments.get("signed", 0),
            "awaitingSign": shipments.get("shipped", 0),
            "byStatus": _status_rows(shipments, "prj_shipment"),
        },
        "cost": cost,
        "scan": {
            "lastScanDate": last_scan.isoformat() if last_scan else "",
            "logTotal": _count(db, scan_svc.ScanLog),
        },
    }


# ---------------- 2. 成本 ----------------


def cost(db: Session, *, project_id: int | None = None) -> dict[str, Any]:
    """项目成本归集看板（逐项目调 `cost_summary`，不另写一套口径）。"""
    projects = _projects(db, project_id)
    items: list[dict[str, Any]] = []
    for project in projects:
        summary_row = project_svc.cost_summary(db, project.id)
        items.append(
            {
                "projectId": project.id,
                "projectNo": project.project_no,
                "projectName": project.name,
                "status": project.status,
                "statusText": PROJECT_STATUS_LABELS.get(project.status, project.status),
                **summary_row,
            }
        )
    return {
        "caliber": COST_CALIBER,
        "caliberEn": COST_CALIBER_EN,
        "items": items,
        "byPeriod": _cost_by_period(db, project_id),
        "total": _cost_totals(db, project_id),
        "costTypes": list(project_svc.COST_TYPES),
        "costSources": list(project_svc.COST_SOURCES),
    }


def recalc_cost(db: Session, *, project_id: int | None = None) -> dict[str, Any]:
    """幂等重算项目成本归集行。**不 commit**（router 提交 + 写审计）。

    三类来源，幂等键都是 `(project_id, source_type, source_no, cost_type)`：

    1. **工单完工** → `work_order` / `labor` / 金额 0（占位，待核价）。
       **只补缺失、不覆盖** —— 人工核过价的行不许被重算改回 0。
    2. **外协验收** → `outsourcing` / `outsourced` / 金额取单据 `price`。
       已存在但与当前 `price` 不一致时**就地更新**（单据价格是权威）。
    3. **已批准报价** → `quote` 基线（调 `project/service.py::write_quote_baseline`，只补缺失）。

    找不到项目的行（`project_no` 空 / 项目已删）静默跳过 —— 与事件联动同一口径。
    """
    projects = _projects(db, project_id)
    created = 0
    updated = 0
    skipped = 0
    items: list[dict[str, Any]] = []

    def _push(project: Project, source_type: str, source_no: str, cost_type: str, amount: float, action: str) -> None:
        if len(items) >= MAX_ITEMS:
            return
        items.append(
            {
                "projectId": project.id,
                "projectNo": project.project_no,
                "sourceType": source_type,
                "sourceNo": source_no,
                "costType": cost_type,
                "amount": round(float(amount or 0), 2),
                "action": action,
            }
        )

    for project in projects:
        # ① 工单完工 → 人工成本占位行（只补缺失）
        work_orders = db.scalars(
            select(WorkOrder).where(
                WorkOrder.deleted == 0,
                WorkOrder.project_no == project.project_no,
                WorkOrder.status == "done",
            )
        ).all()
        for wo in work_orders:
            row = wiring.write_cost(
                db,
                project_no=project.project_no,
                source_type="work_order",
                source_no=wo.work_order_no,
                cost_type="labor",
                amount=0,
                note="由工单完工自动生成（金额待核价）",
                update=False,
            )
            if row is None:
                skipped += 1
            else:
                created += 1
                _push(project, "work_order", wo.work_order_no, "labor", 0, "created")

        # ② 外协验收 → 外协成本行（金额以单据 price 为权威，不一致就更新）
        outsourcings = db.scalars(
            select(Outsourcing).where(
                Outsourcing.deleted == 0,
                Outsourcing.project_no == project.project_no,
                Outsourcing.status == "accepted",
            )
        ).all()
        for order in outsourcings:
            before = wiring.find_cost(
                db,
                project_id=project.id,
                source_type="outsourcing",
                source_no=order.order_no,
                cost_type="outsourced",
            )
            row = wiring.write_cost(
                db,
                project_no=project.project_no,
                source_type="outsourcing",
                source_no=order.order_no,
                cost_type="outsourced",
                amount=float(order.price or 0),
                note="由外协验收自动生成",
                update=True,
            )
            if row is None:
                skipped += 1
            elif before is None:
                created += 1
                _push(project, "outsourcing", order.order_no, "outsourced", float(order.price or 0), "created")
            else:
                updated += 1
                _push(project, "outsourcing", order.order_no, "outsourced", float(order.price or 0), "updated")

        # ③ 已批准报价 → 基线（只补缺失）
        quotes = db.scalars(
            select(ProjectQuote).where(
                ProjectQuote.deleted == 0,
                ProjectQuote.project_id == project.id,
                ProjectQuote.status == "approved",
            )
        ).all()
        for quote in quotes:
            rows = project_svc.write_quote_baseline(db, quote)
            if not rows:
                skipped += 1
                continue
            created += len(rows)
            for row in rows:
                _push(project, "quote", quote.version_no or "", row.cost_type, float(row.amount or 0), "created")

    return {
        "projectCount": len(projects),
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "items": items,
        "truncated": len(items) >= MAX_ITEMS,
    }


# ---------------- 3. 项目全生命周期视图 ----------------


def project_lifecycle(db: Session, *, project_id: int | None = None, limit: int = MAX_ITEMS) -> dict[str, Any]:
    """每项目一行：WBS 进度 / 评审闭环 / 成本基线 vs 实际 / 发运 / 结项 / 门禁。"""
    projects = _projects(db, project_id, limit)
    items: list[dict[str, Any]] = []
    pids = [p.id for p in projects]
    wbs_map: dict[int, tuple[int, int]] = {}
    rev_map: dict[int, tuple[int, int]] = {}
    open_item_map: dict[int, int] = {}
    ship_map: dict[int, tuple[int, int]] = {}
    closure_map: dict[int, Any] = {}
    if pids:
        for pid, tot, done in db.execute(
            select(
                ProjectTask.project_id,
                func.count(),
                func.coalesce(func.sum(case((ProjectTask.progress >= 100, 1), else_=0)), 0),
            )
            .where(ProjectTask.project_id.in_(pids), ProjectTask.deleted == 0)
            .group_by(ProjectTask.project_id)
        ).all():
            wbs_map[int(pid)] = (int(tot), int(done))
        for pid, tot, opened in db.execute(
            select(
                ProjectReview.project_id,
                func.count(),
                func.coalesce(func.sum(case((ProjectReview.status != "closed", 1), else_=0)), 0),
            )
            .where(ProjectReview.project_id.in_(pids), ProjectReview.deleted == 0)
            .group_by(ProjectReview.project_id)
        ).all():
            rev_map[int(pid)] = (int(tot), int(opened))
        for pid, cnt in db.execute(
            select(ProjectReviewItem.project_id, func.count())
            .where(
                ProjectReviewItem.project_id.in_(pids),
                ProjectReviewItem.deleted == 0,
                ProjectReviewItem.status != "closed",
            )
            .group_by(ProjectReviewItem.project_id)
        ).all():
            open_item_map[int(pid)] = int(cnt)
        for pid, tot, signed in db.execute(
            select(
                ProjectShipment.project_id,
                func.count(),
                func.coalesce(func.sum(case((ProjectShipment.status == "signed", 1), else_=0)), 0),
            )
            .where(ProjectShipment.project_id.in_(pids), ProjectShipment.deleted == 0)
            .group_by(ProjectShipment.project_id)
        ).all():
            ship_map[int(pid)] = (int(tot), int(signed))
        for cl in db.scalars(
            select(ProjectClosure).where(
                ProjectClosure.project_id.in_(pids), ProjectClosure.deleted == 0
            )
        ).all():
            closure_map.setdefault(int(cl.project_id), cl)
    for project in projects:
        wbs_total, wbs_done = wbs_map.get(project.id, (0, 0))
        rounds, open_rounds = rev_map.get(project.id, (0, 0))
        open_items = open_item_map.get(project.id, 0)
        ship_total, ship_signed = ship_map.get(project.id, (0, 0))
        closure = closure_map.get(project.id)
        gates = evaluate_gates(db, project)
        items.append(
            {
                "projectId": project.id,
                "projectNo": project.project_no,
                "projectName": project.name,
                "status": project.status,
                "statusText": PROJECT_STATUS_LABELS.get(project.status, project.status),
                "progress": int(project.progress or 0),
                "startDate": project.start_date.isoformat() if project.start_date else "",
                "endDate": project.end_date.isoformat() if project.end_date else "",
                "wbs": {"total": wbs_total, "done": wbs_done, "rate": _rate(wbs_done, wbs_total)},
                "review": {"rounds": rounds, "openRounds": open_rounds, "openItems": open_items},
                "cost": project_svc.cost_summary(db, project.id),
                "shipment": {"total": ship_total, "signed": ship_signed},
                "closure": {
                    "status": closure.status if closure else "",
                    "statusText": status_canon.label_of("prj_closure", closure.status) if closure else "",
                    "archivedAt": (
                        closure.archived_at.strftime("%Y-%m-%d %H:%M:%S")
                        if closure and closure.archived_at
                        else ""
                    ),
                },
                "gates": gates,
                "gatesPassed": all(g["passed"] for g in gates) if gates else False,
                "blockedGates": [g["code"] for g in gates if not g["passed"]],
            }
        )
    return {"items": items, "total": len(items)}


# ---------------- 4. 质量视图 ----------------


def quality_view(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """质量体系看板：检验合格率、NCR 分布、CAPA 逾期、内审发现、KPI、受控文件。"""
    day = today or date.today()

    ins_total = _count(db, Inspection, Inspection.deleted == 0)
    ins_judged = _count(db, Inspection, Inspection.deleted == 0, Inspection.status == "judged")
    ins_pass = _count(
        db, Inspection, Inspection.deleted == 0, Inspection.status == "judged", Inspection.result == "pass"
    )
    ins_fail = _count(
        db, Inspection, Inspection.deleted == 0, Inspection.status == "judged", Inspection.result == "fail"
    )
    by_type_rows = db.execute(
        select(Inspection.inspection_type, Inspection.result, func.count())
        .where(Inspection.deleted == 0, Inspection.status == "judged")
        .group_by(Inspection.inspection_type, Inspection.result)
    ).all()
    by_type: dict[str, dict[str, int]] = {}
    for itype, result, cnt in by_type_rows:
        bucket = by_type.setdefault(itype or "", {"total": 0, "pass": 0, "fail": 0})
        bucket["total"] += int(cnt)
        if result == "pass":
            bucket["pass"] += int(cnt)
        elif result == "fail":
            bucket["fail"] += int(cnt)

    ncr_by_severity = _group(db, Nonconformity, Nonconformity.severity, Nonconformity.deleted == 0)
    ncr_by_status = _group(db, Nonconformity, Nonconformity.status, Nonconformity.deleted == 0)
    ncr_by_disposition = _group(db, Nonconformity, Nonconformity.disposition, Nonconformity.deleted == 0)

    capa_by_status = _group(db, Capa, Capa.status, Capa.deleted == 0)
    capa_overdue = _count(
        db, Capa, Capa.deleted == 0, Capa.status != "closed", Capa.due_date.is_not(None), Capa.due_date < day
    )

    audits = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(InternalAudit.findings_count), 0),
            func.coalesce(func.sum(InternalAudit.nc_count), 0),
        ).where(InternalAudit.deleted == 0)
    ).one()
    audit_by_status = _group(db, InternalAudit, InternalAudit.status, InternalAudit.deleted == 0)

    kpis = db.scalars(
        select(QualityKpi).where(QualityKpi.deleted == 0).order_by(QualityKpi.period.desc(), QualityKpi.id.desc())
        .limit(MAX_ITEMS)
    ).all()

    docs = _group(db, ControlledDoc, ControlledDoc.status, ControlledDoc.deleted == 0)
    docs_due = _count(
        db,
        ControlledDoc,
        ControlledDoc.deleted == 0,
        ControlledDoc.status == "approved",
        ControlledDoc.expire_date.is_not(None),
        ControlledDoc.expire_date <= day,
    )

    return {
        "asOf": day.isoformat(),
        "inspection": {
            "total": ins_total,
            "judged": ins_judged,
            "pass": ins_pass,
            "fail": ins_fail,
            "passRate": _rate(ins_pass, ins_judged),
            "byType": [
                {
                    "type": k,
                    "typeText": quality_svc.INSPECTION_TYPES.get(k, k),
                    "total": v["total"],
                    "pass": v["pass"],
                    "fail": v["fail"],
                    "passRate": _rate(v["pass"], v["total"]),
                }
                for k, v in sorted(by_type.items(), key=lambda kv: (-kv[1]["total"], kv[0]))
            ],
        },
        "ncr": {
            "total": sum(ncr_by_status.values()),
            "open": sum(v for k, v in ncr_by_status.items() if k != "closed"),
            "byStatus": _status_rows(ncr_by_status, "qms_nonconformity"),
            "bySeverity": [
                {"severity": k, "severityText": quality_svc.SEVERITIES.get(k, k), "count": v}
                for k, v in sorted(ncr_by_severity.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
            "byDisposition": [
                {"disposition": k, "dispositionText": quality_svc.DISPOSITIONS.get(k, k), "count": v}
                for k, v in sorted(ncr_by_disposition.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
        },
        "capa": {
            "total": sum(capa_by_status.values()),
            "open": sum(v for k, v in capa_by_status.items() if k != "closed"),
            "overdue": capa_overdue,
            "byStatus": _status_rows(capa_by_status, "qms_capa"),
        },
        "audit": {
            "total": int(audits[0] or 0),
            "findings": int(audits[1] or 0),
            "nonconformities": int(audits[2] or 0),
            "byStatus": _status_rows(audit_by_status, "qms_internal_audit"),
        },
        "doc": {
            "total": sum(docs.values()),
            "approved": docs.get("approved", 0),
            "due": docs_due,
            "byStatus": _status_rows(docs, "qms_controlled_doc"),
        },
        "kpi": [
            {
                "id": row.id,
                "kpiCode": row.kpi_code,
                "kpiName": row.kpi_name,
                "period": row.period or "",
                "target": float(row.target) if row.target is not None else None,
                "actual": float(row.actual) if row.actual is not None else None,
                "unit": row.unit or "",
                "owner": row.owner or "",
                "status": row.status,
                "statusText": status_canon.label_of("qms_kpi", row.status),
            }
            for row in kpis
        ],
    }


# ---------------- 5. 资源与成本视图 ----------------


def resource_cost(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """资源与成本看板：成本按类型 / 来源 + 保养成本 + 转台工时 + 能耗。"""
    day = today or date.today()

    # 保养成本只聚**非负**费用（FB202612160002：写入侧已拦负数，存量 -200 类脏行
    # 不再污染看板；计数仍是全部工单）
    maint_row = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(case((MaintOrder.cost > 0, MaintOrder.cost), else_=0)), 0),
        ).where(MaintOrder.deleted == 0)
    ).one()
    maint_delayed = _count(
        db,
        MaintOrder,
        MaintOrder.deleted == 0,
        MaintOrder.status.in_(("pending", "in_progress", "delayed")),
        MaintOrder.plan_date.is_not(None),
        MaintOrder.plan_date < day,
    )

    # 转台工时只计**已开工/已完成**（FB202612160002：「待作业」的计划工时曾直接计入
    # 成本看板累计工时；作业单数仍是全部）
    turntable_done = TurntableJob.status.in_(("in_progress", "done"))
    turntable_row = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(case((turntable_done, TurntableJob.duration_hours), else_=0)), 0),
        ).where(TurntableJob.deleted == 0)
    ).one()

    energy_rows = db.execute(
        select(
            EnergyRecord.energy_scope,
            EnergyRecord.unit,
            func.count(),
            func.coalesce(func.sum(EnergyRecord.amount), 0),
        )
        .where(EnergyRecord.deleted == 0)
        .group_by(EnergyRecord.energy_scope, EnergyRecord.unit)
    ).all()

    # Top 项目：基线与实际**分列**（FB202612150009：旧版把预算与实际混加，单项目「成本」翻倍）；
    # 排序按实际发生（管理层关心真金白银），variance = actual − baseline。
    baseline_expr = func.coalesce(
        func.sum(case((ProjectCostLedger.source_type == "quote", ProjectCostLedger.amount), else_=0)), 0
    )
    actual_expr = func.coalesce(
        func.sum(case((ProjectCostLedger.source_type != "quote", ProjectCostLedger.amount), else_=0)), 0
    )
    top_rows = db.execute(
        select(ProjectCostLedger.project_id, baseline_expr.label("baseline"), actual_expr.label("actual"))
        .where(ProjectCostLedger.deleted == 0)
        .group_by(ProjectCostLedger.project_id)
        .order_by(actual_expr.desc())
        .limit(10)
    ).all()
    top_projects: list[dict[str, Any]] = []
    for pid, baseline, actual in top_rows:
        project = db.get(Project, int(pid))
        if project is None or project.deleted != 0:
            continue
        b, a = round(float(baseline or 0), 2), round(float(actual or 0), 2)
        top_projects.append(
            {
                "projectId": project.id,
                "projectNo": project.project_no,
                "projectName": project.name,
                "baseline": b,
                "actual": a,
                "variance": round(a - b, 2),
            }
        )

    return {
        "asOf": day.isoformat(),
        "caliber": COST_CALIBER,
        "caliberEn": COST_CALIBER_EN,
        "cost": _cost_totals(db),
        "byPeriod": _cost_by_period(db),
        "topProjects": top_projects,
        "maint": {
            "orders": int(maint_row[0] or 0),
            "cost": round(float(maint_row[1] or 0), 2),
            "overdue": maint_delayed,
        },
        "turntable": {
            "jobs": int(turntable_row[0] or 0),
            "hours": round(float(turntable_row[1] or 0), 2),
        },
        "energy": [
            {
                "scope": scope or "",
                "unit": unit or "",
                "records": int(cnt or 0),
                "amount": round(float(amount or 0), 2),
            }
            for scope, unit, cnt, amount in sorted(energy_rows, key=lambda r: (r[0] or "", r[1] or ""))
        ],
    }


__all__ = [
    "COST_CALIBER",
    "COST_CALIBER_EN",
    "summary",
    "cost",
    "recalc_cost",
    "project_lifecycle",
    "quality_view",
    "resource_cost",
]
