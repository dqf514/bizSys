"""模型中心·项目中心的聚合口径（0.51.0）—— 只读、不 commit。

两个聚合，对应用户在新模型中心里要「一眼看到」的两块：

- `workspace()`：项目工作台六页签的**概览**（合同信息 / 闭环状态 / 今日进度 / 当前工序）；
- `board()`：运营看板（**工序视角** —— 在管项目、待接收工序、逾期工序、负责人负荷）。

口径（**别改**）：

1. **不新建表、不双写**：合同信息从 `ctr_contract` 读（项目只存 `contract_id`），
   模型中心可以有自己的 UI 与链接，但**底层数据只有一份**；
2. **里程碑暂用 `prj_project_task.milestone = 1` 的行**呈现 —— 真台账（`prj_milestone`）
   属 B 档；工时日报（`prj_worklog`）同理，负责人负荷的「本期工时」在 B 档前恒为 0；
3. 「我的待处理事项」复用 `app/services/my_work.py`（待办口径的单一来源，**不另写谓词**）；
4. 逾期 / 今日未更新 / 当前工序一律**读时算**，不落库（与校准、许可、工装同一口径）。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.project.models import (
    Project,
    ProjectQuote,
    ProjectReview,
    ProjectReviewItem,
    ProjectTask,
    ProjectTaskChangeLog,
    ProjectTaskProgressLog,
)

#: 视为「已完工」的 WBS 行状态
DONE_STATUSES = ("done",)


def _d(value: Any) -> str:
    return value.strftime("%Y-%m-%d") if value else ""


def _t(value: Any) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


def _wbs_rows(db: Session, project_id: int) -> list[ProjectTask]:
    return list(
        db.scalars(
            select(ProjectTask)
            .where(ProjectTask.project_id == project_id, ProjectTask.deleted == 0)
            .order_by(ProjectTask.seq, ProjectTask.id)
        ).all()
    )


def _row_brief(row: ProjectTask) -> dict:
    return {
        "id": row.id,
        "taskId": row.task_id,
        "wbsCode": row.wbs_code or "",
        "name": row.task_name or "",
        "ownerId": row.owner_id,
        "ownerName": row.owner_name or "",
        "startDate": _d(row.start_date),
        "endDate": _d(row.end_date),
        "progress": int(row.progress or 0),
        "status": row.status or "",
        "isCritical": bool(row.is_critical),
        "milestone": bool(row.milestone),
    }


def _completion_status(row: ProjectTask, today: date) -> str:
    """里程碑完成状态（0.55.0）：ahead 超前 / on_time 按期 / delayed 延期。"""
    done = (row.status or "") in DONE_STATUSES
    end = row.end_date
    if done:
        actual = row.actual_date
        if actual is None and row.last_progress_at:
            actual = row.last_progress_at.date()
        if end and actual:
            if actual < end:
                return "ahead"
            if actual > end:
                return "delayed"
        return "on_time"
    if end and today > end:
        return "delayed"
    return "on_time"


def _milestone_brief(row: ProjectTask, today: date) -> dict:
    out = _row_brief(row)
    out.update(
        {
            "actualDate": _d(row.actual_date),
            "completionStatus": _completion_status(row, today),
            "daysToDue": (row.end_date - today).days if row.end_date else None,
        }
    )
    return out


def _worklogs(db: Session, project: Project, rows: list[ProjectTask]) -> list[dict]:
    """工时日报（0.55.0）：按 WBS 工序汇总流转起止时间、实际工时、提交人与建议工时。"""
    logs = list(
        db.scalars(
            select(ProjectTaskChangeLog)
            .where(ProjectTaskChangeLog.project_id == project.id, ProjectTaskChangeLog.deleted == 0)
            .order_by(ProjectTaskChangeLog.id.asc())
        ).all()
    )
    by_task: dict[int, list[ProjectTaskChangeLog]] = {}
    for lg in logs:
        by_task.setdefault(int(lg.project_task_id), []).append(lg)

    out: list[dict] = []
    for row in rows:
        task_logs = by_task.get(int(row.id), [])
        start_at: datetime | None = None
        for lg in task_logs:
            if lg.action in ("accept", "progress", "submit") and lg.create_time:
                start_at = lg.create_time
                break
        end_at: datetime | None = None
        submitter = ""
        if (row.status or "") in DONE_STATUSES:
            for lg in reversed(task_logs):
                if lg.action == "submit" and lg.create_time:
                    end_at = lg.create_time
                    submitter = lg.operator_name or submitter
                    break
            if end_at is None and row.last_progress_at:
                end_at = row.last_progress_at
        if not submitter:
            for lg in reversed(task_logs):
                if lg.action in ("submit", "progress", "accept") and lg.operator_name:
                    submitter = lg.operator_name
                    break
        if not submitter:
            submitter = row.last_progress_by or ""
        if start_at is None and row.last_progress_at:
            start_at = row.last_progress_at
        man = float(row.actual_man_hours or 0)
        cnc = float(row.actual_cnc_hours or 0)
        out.append(
            {
                "id": row.id,
                "wbsCode": row.wbs_code or "",
                "name": row.task_name or "",
                "ownerId": row.owner_id,
                "ownerName": row.owner_name or "",
                "status": row.status or "",
                "source": row.source or "manual",
                "inserted": (row.source or "") == "manual",
                "plannedStart": _d(row.start_date),
                "plannedEnd": _d(row.end_date),
                "actualStart": _t(start_at),
                "actualEnd": _t(end_at),
                "manHours": man,
                "cncHours": cnc,
                "totalHours": round(man + cnc, 2),
                "submitterName": submitter,
                "suggestedManHours": float(row.suggested_man_hours or 0),
                "suggestedCncHours": float(row.suggested_cnc_hours or 0),
                "rollbackCount": sum(1 for lg in task_logs if lg.action == "rollback"),
                "changeCount": len(task_logs),
            }
        )
    return out


def _current_wbs(rows: list[ProjectTask]) -> dict | None:
    """当前工序：按序号第一条**未完工**的 WBS 行。"""
    for row in rows:
        if (row.status or "") not in DONE_STATUSES:
            return _row_brief(row)
    return None


def _overdue_days(row: ProjectTask, today: date) -> int:
    if not row.end_date or (row.status or "") in DONE_STATUSES:
        return 0
    return max((today - row.end_date).days, 0)


def _contract(db: Session, project: Project) -> dict | None:
    """合同信息（**只读引用**，不双写到项目表）。"""
    from app.modules.contract.models import Contract

    row = None
    if project.contract_id:
        row = db.get(Contract, project.contract_id)
        if row is not None and row.deleted:
            row = None
    if row is None and (project.contract_no or "").strip():
        row = db.scalar(
            select(Contract).where(Contract.contract_no == project.contract_no.strip(), Contract.deleted == 0)
        )
    if row is None:
        return None
    return {
        "id": row.id,
        "contractNo": row.contract_no or "",
        "name": row.name or "",
        "customerName": row.customer_name or "",
        "amount": float(row.amount) if row.amount is not None else None,
        "startDate": _d(row.start_date),
        "endDate": _d(row.end_date),
        "status": row.status or "",
        "link": f"/contract/contracts/{row.id}",
    }


def _progress_today(db: Session, project_id: int, rows: list[ProjectTask], today: date) -> dict:
    """今日进度更新：哪些工序今天报过进度、最近一次是谁在什么时候报的。"""
    logs = list(
        db.scalars(
            select(ProjectTaskProgressLog)
            .where(ProjectTaskProgressLog.project_id == project_id)
            .order_by(ProjectTaskProgressLog.id.desc())
            .limit(200)
        ).all()
    )
    updated_today: set[int] = set()
    last_at: datetime | None = None
    last_by = ""
    for log in logs:
        if last_at is None:
            last_at = log.create_time
            last_by = log.operator_name or ""
        if log.create_time and log.create_time.date() == today:
            updated_today.add(int(log.project_task_id))
    open_rows = [r for r in rows if (r.status or "") not in DONE_STATUSES]
    not_updated = [r for r in open_rows if r.id not in updated_today]
    return {
        "total": len(open_rows),
        "updatedToday": len([r for r in open_rows if r.id in updated_today]),
        "notUpdatedToday": len(not_updated),
        "notUpdatedRows": [_row_brief(r) for r in not_updated],
        "lastUpdatedAt": _t(last_at),
        "lastUpdatedBy": last_by,
    }


def workspace(db: Session, project: Project, user: Any) -> dict:
    """项目工作台概览（六个页签的公共头部 + 概览页签内容）。"""
    today = date.today()
    rows = _wbs_rows(db, project.id)

    quote_count = int(
        db.scalar(
            select(func.count()).select_from(ProjectQuote).where(
                ProjectQuote.project_id == project.id, ProjectQuote.deleted == 0
            )
        )
        or 0
    )
    review_rounds = int(
        db.scalar(
            select(func.count()).select_from(ProjectReview).where(
                ProjectReview.project_id == project.id, ProjectReview.deleted == 0
            )
        )
        or 0
    )
    open_items = int(
        db.scalar(
            select(func.count())
            .select_from(ProjectReviewItem)
            .where(ProjectReviewItem.project_id == project.id, ProjectReviewItem.deleted == 0)
            .where(ProjectReviewItem.status == "open")
        )
        or 0
    )
    milestone_out = [_milestone_brief(r, today) for r in rows if r.milestone]
    delayed = [m for m in milestone_out if m["completionStatus"] == "delayed"]

    return {
        "projectId": project.id,
        "projectNo": project.project_no,
        "name": project.name,
        "contract": _contract(db, project),
        "summary": {
            "status": project.status or "",
            "quoteCount": quote_count,
            "wbsCount": len(rows),
            "milestoneCount": len(milestone_out),
            "milestoneDelayed": len(delayed),
            "reviewRounds": review_rounds,
            "openReviewItems": open_items,
            "criticalCount": len([r for r in rows if r.is_critical]),
        },
        "progress": _progress_today(db, project.id, rows, today),
        "currentWbs": _current_wbs(rows),
        "milestones": milestone_out,
        "worklogs": _worklogs(db, project, rows),
    }


def board(db: Session, user: Any) -> dict:
    """运营看板（工序视角）。"""
    from app.services import my_work

    today = date.today()
    projects = list(db.scalars(select(Project).where(Project.deleted == 0).order_by(Project.id.desc())).all())
    pids = [p.id for p in projects]

    rows_by_project: dict[int, list[ProjectTask]] = {pid: [] for pid in pids}
    if pids:
        for row in db.scalars(
            select(ProjectTask)
            .where(ProjectTask.project_id.in_(pids), ProjectTask.deleted == 0)
            .order_by(ProjectTask.seq, ProjectTask.id)
        ).all():
            rows_by_project.setdefault(row.project_id, []).append(row)

    open_review_items = int(
        db.scalar(
            select(func.count())
            .select_from(ProjectReviewItem)
            .where(ProjectReviewItem.deleted == 0, ProjectReviewItem.status == "open")
        )
        or 0
    )
    pending_quotes = int(
        db.scalar(
            select(func.count())
            .select_from(ProjectQuote)
            .where(ProjectQuote.deleted == 0, ProjectQuote.status == "approving")
        )
        or 0
    )

    my_todos = 0
    for fn, arg in ((my_work.approval_todos, user), (my_work.in_progress_tasks, user)):
        try:
            my_todos += int(fn(db, arg).get("count", 0))
        except Exception:  # noqa: BLE001 —— 无权限的段不返回，计数降级为 0
            continue

    active = [p for p in projects if (p.status or "") not in ("closed", "cancelled")]
    overdue_projects = [p for p in active if p.end_date and p.end_date < today]

    project_rows: list[dict] = []
    pending_accept: list[dict] = []
    overdue_rows: list[dict] = []
    owner_stats: dict[str, dict] = {}
    milestone_delayed = 0

    for p in projects:
        rows = rows_by_project.get(p.id, [])
        current = _current_wbs(rows)
        overdue = [r for r in rows if _overdue_days(r, today) > 0]
        critical_open = [r for r in rows if r.is_critical and (r.status or "") not in DONE_STATUSES]
        mine_pending = [r for r in rows if (r.status or "") == "pending" and r.owner_id == getattr(user, "id", None)]
        milestone_delayed += len([r for r in rows if r.milestone and _overdue_days(r, today) > 0])

        project_rows.append(
            {
                "id": p.id,
                "projectNo": p.project_no,
                "name": p.name,
                "customerName": p.customer_name or "",
                "status": p.status or "",
                "managerName": p.manager_name or "",
                "progress": int(p.progress or 0),
                "endDate": _d(p.end_date),
                "currentWbs": current,
                "alerts": {
                    "overdueWbs": len(overdue),
                    "criticalWbs": len(critical_open),
                    "pendingAccept": len(mine_pending),
                },
            }
        )

        for r in mine_pending:
            pending_accept.append(
                {"projectId": p.id, "projectNo": p.project_no, "projectName": p.name, **_row_brief(r)}
            )
        for r in overdue:
            overdue_rows.append(
                {
                    "projectId": p.id,
                    "projectNo": p.project_no,
                    "projectName": p.name,
                    "overdueDays": _overdue_days(r, today),
                    **_row_brief(r),
                }
            )

        for r in rows:
            owner = (r.owner_name or "").strip()
            if not owner:
                continue
            stat = owner_stats.setdefault(
                owner,
                {
                    "ownerName": owner,
                    "projects": set(),
                    "openWbs": 0,
                    "pendingAccept": 0,
                    "overdueWbs": 0,
                    "hours": 0.0,
                },
            )
            stat["projects"].add(p.id)
            if (r.status or "") not in DONE_STATUSES:
                stat["openWbs"] += 1
            if (r.status or "") == "pending" and r.owner_id == getattr(user, "id", None):
                stat["pendingAccept"] += 1
            if _overdue_days(r, today) > 0:
                stat["overdueWbs"] += 1

    owners = [
        {
            "ownerName": s["ownerName"],
            "projects": len(s["projects"]),
            "openWbs": s["openWbs"],
            "pendingAccept": s["pendingAccept"],
            "overdueWbs": s["overdueWbs"],
            # 本期工时待 B 档（`prj_worklog`）落地后才有值
            "hours": s["hours"],
        }
        for s in sorted(owner_stats.values(), key=lambda x: (-x["overdueWbs"], -x["openWbs"], x["ownerName"]))
    ]

    return {
        "kpi": {
            "total": len(active),
            "running": len([p for p in active if (p.status or "") == "executing"]),
            "overdue": len(overdue_projects),
            "milestoneDelayed": milestone_delayed,
            "openReviewItems": open_review_items,
            "pendingQuotes": pending_quotes,
            "myTodos": my_todos,
        },
        "projects": project_rows,
        "pendingAccept": pending_accept,
        "overdueWbs": sorted(overdue_rows, key=lambda x: -x["overdueDays"]),
        "owners": owners,
        "generatedAt": _t(datetime.now()),
    }


def recent_range(days: int) -> tuple[date, date]:
    """看板时间范围（保留给前端切换用，当前口径不按时间过滤项目）。"""
    today = date.today()
    return today - timedelta(days=days), today
