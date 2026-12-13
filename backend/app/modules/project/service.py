"""项目管理服务（B5 CSV 31）。

职责：
- 项目与项目任务的生命周期维护；
- **甘特数据推导**：按项目任务的起止日期 + 进度生成甘特行，里程碑单独标注；
- **自动生成甘特**：从任务输入（task_task）与已发布排程（prd_schedule）推导项目任务的
  起止日期与分组，形成"任务输入 → 排期 → 项目甘特"的闭环；
- 进度回写：项目整体进度 = 各项目任务按权重加权平均。

模型中心（0.34.0 起）追加**项目报价**的纯逻辑：合计口径（服务端唯一算法）、同项目版本号
唯一性校验、流转后的字段副作用（审批人 / 审批时间）。费率卡目录在 `project/work_catalog.py`。
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.transitions import Edge
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.project.models import Project, ProjectQuote, ProjectTask
from app.modules.task.models import Task

# 任务类型 → 项目任务分组（CSV 18：仿真 / 模型 / 试验 / 委外）—— **单一来源**
# `app/services/task_groups.py`（0.33.0 起不再在这里抄一份，避免与任务域的分组漂移）
from app.services.task_groups import GROUP_CN, TYPE_TO_GROUP  # noqa: F401


def group_of(task_type: str, fallback: str = "") -> str:
    key = (task_type or "").strip().lower()
    if key in TYPE_TO_GROUP:
        return TYPE_TO_GROUP[key]
    if fallback:
        return fallback
    return key


def recompute_progress(db: Session, project: Project) -> int:
    """项目整体进度 = 项目任务按权重加权平均（无权重时按任务数平均）。"""
    rows = db.scalars(
        select(ProjectTask).where(ProjectTask.project_id == project.id, ProjectTask.deleted == 0)
    ).all()
    if not rows:
        project.progress = 0
        return 0
    total_weight = sum(float(r.weight or 0) for r in rows)
    if total_weight > 0:
        acc = sum(float(r.weight or 0) * float(r.progress or 0) for r in rows)
        project.progress = int(round(acc / total_weight))
    else:
        project.progress = int(round(sum(float(r.progress or 0) for r in rows) / len(rows)))
    return project.progress


def task_dates(db: Session, task: Task) -> tuple[date | None, date | None]:
    """任务的计划起止日期；优先取已发布排程，其次取任务自身字段。"""
    from app.modules.production.models import ProdSchedule

    rows = db.execute(
        select(ProdSchedule.plan_start, ProdSchedule.plan_end)
        .where(
            ProdSchedule.task_id == task.id,
            ProdSchedule.deleted == 0,
            ProdSchedule.status.in_(("published", "confirmed")),
        )
        .order_by(ProdSchedule.plan_start)
    ).all()
    if rows:
        start = rows[0][0]
        end = rows[-1][1]
        return (start.date() if start else None), (end.date() if end else None)
    return task.plan_start_date, task.plan_finish_date


def sync_task_progress(db: Session, project_task: ProjectTask) -> None:
    """把业务任务的进度同步到项目任务（口径一致）。"""
    if not project_task.task_id:
        return
    task = db.get(Task, project_task.task_id)
    if not task or task.deleted:
        return
    project_task.progress = int(task.progress or 0)
    project_task.task_no = task.task_no or project_task.task_no
    project_task.task_name = task.task_name or project_task.task_name
    if not project_task.owner_id and task.owner_id:
        project_task.owner_id = task.owner_id
        project_task.owner_name = task.owner_name


def generate_tasks(
    db: Session,
    project: Project,
    tasks: list[Task],
    group_code: str = "",
    overwrite: bool = False,
) -> list[ProjectTask]:
    """按任务与排期自动生成项目任务（甘特行）。"""
    existing = {
        r.task_id: r
        for r in db.scalars(
            select(ProjectTask).where(
                ProjectTask.project_id == project.id,
                ProjectTask.deleted == 0,
                ProjectTask.task_id.is_not(None),
            )
        ).all()
    }
    created: list[ProjectTask] = []
    seq = len(existing)
    for task in tasks:
        row = existing.get(task.id)
        if row is None:
            row = ProjectTask(
                project_id=project.id,
                task_id=task.id,
                task_no=task.task_no or "",
                task_name=task.task_name,
                seq=seq,
                group_code=group_code or group_of(task.task_type),
                owner_id=task.owner_id,
                owner_name=task.owner_name,
                progress=int(task.progress or 0),
                weight=1,
                status="pending",
                source="auto",
            )
            db.add(row)
            created.append(row)
            seq += 1
        elif overwrite:
            row.group_code = group_code or row.group_code or group_of(task.task_type)
            row.source = "auto"
        start, end = task_dates(db, task)
        if start:
            row.start_date = start
        if end:
            row.end_date = end
        sync_task_progress(db, row)
        if row.progress >= 100:
            row.status = "done"
        elif row.progress > 0:
            row.status = "doing"
    db.flush()
    recompute_progress(db, project)
    db.flush()
    return created


def gantt_data(db: Session, project: Project) -> dict:
    """项目甘特数据：行（项目任务）+ 里程碑 + 汇总。"""
    rows = list(
        db.scalars(
            select(ProjectTask)
            .where(ProjectTask.project_id == project.id, ProjectTask.deleted == 0)
            .order_by(ProjectTask.seq, ProjectTask.id)
        ).all()
    )
    items = []
    for r in rows:
        items.append(
            {
                "id": r.id,
                "taskId": r.task_id,
                "taskNo": r.task_no,
                "taskName": r.task_name,
                "seq": r.seq,
                "groupCode": r.group_code,
                "groupText": GROUP_CN.get(r.group_code, r.group_code),
                "ownerId": r.owner_id,
                "ownerName": r.owner_name,
                "startDate": r.start_date.strftime("%Y-%m-%d") if r.start_date else "",
                "endDate": r.end_date.strftime("%Y-%m-%d") if r.end_date else "",
                "progress": r.progress,
                "milestone": bool(r.milestone),
                "weight": float(r.weight or 0),
                "status": r.status,
                "dependsOn": r.depends_on,
                "source": r.source,
                "remark": r.remark,
            }
        )
    milestones = [i for i in items if i["milestone"]]
    starts = [i["startDate"] for i in items if i["startDate"]]
    ends = [i["endDate"] for i in items if i["endDate"]]
    return {
        "projectId": project.id,
        "projectNo": project.project_no,
        "projectName": project.name,
        "status": project.status,
        "progress": project.progress,
        "startDate": project.start_date.strftime("%Y-%m-%d") if project.start_date else (min(starts) if starts else ""),
        "endDate": project.end_date.strftime("%Y-%m-%d") if project.end_date else (max(ends) if ends else ""),
        "items": items,
        "milestones": milestones,
        "total": len(items),
    }


def now() -> datetime:
    return datetime.now()


# ---------------- 模型中心（0.34.0）：项目报价 ----------------

#: 允许编辑 / 删除的报价状态（其余状态由状态机或审批引擎驱动，改内容等于绕过流程）
QUOTE_EDITABLE_STATUSES: tuple[str, ...] = ("draft", "rejected")
QUOTE_DELETABLE_STATUSES: tuple[str, ...] = ("draft", "rejected", "void")


def quote_total(
    *,
    labor_hours: float = 0,
    cnc_hours: float = 0,
    fixture_hours: float = 0,
    part_hours: float = 0,
    rate_labor: float = 0,
    rate_cnc: float = 0,
    material_cost: float = 0,
    outsourced_cost: float = 0,
    other_cost: float = 0,
) -> float:
    """报价合计（**服务端唯一口径**，前端不另算）。

    ``total = (labor + fixture + part) × rate_labor + cnc × rate_cnc + material + outsourced + other``

    手工工时 / 改制工位工时 / 样件工序工时共用**人时费率**，CNC 工时用**机时费率** ——
    与规格一致；这也是 `prj_quote` 不建明细行的原因（规格本身就没有明细行）。
    """
    labor = (float(labor_hours or 0) + float(fixture_hours or 0) + float(part_hours or 0)) * float(rate_labor or 0)
    total = (
        labor
        + float(cnc_hours or 0) * float(rate_cnc or 0)
        + float(material_cost or 0)
        + float(outsourced_cost or 0)
        + float(other_cost or 0)
    )
    return round(total, 2)


def quote_total_of(quote: ProjectQuote) -> float:
    """按报价单当前字段重算合计（写回 `total_amount`）。"""
    return quote_total(
        labor_hours=quote.labor_hours,
        cnc_hours=quote.cnc_hours,
        fixture_hours=quote.fixture_hours,
        part_hours=quote.part_hours,
        rate_labor=quote.rate_labor,
        rate_cnc=quote.rate_cnc,
        material_cost=quote.material_cost,
        outsourced_cost=quote.outsourced_cost,
        other_cost=quote.other_cost,
    )


def assert_quote_version(db: Session, project_id: int, version_no: str, exclude_id: int = 0) -> str:
    """同项目内版本号唯一（**service 校验，不建 DB 唯一键** —— 软删后同版本可重建）。

    Raises:
        BizException: 版本号为空 → `GENERIC_PARAM`；重复 → 99107。
    """
    version_no = (version_no or "").strip()
    if not version_no:
        raise BizException(R.GENERIC_PARAM, "报价版本号不能为空")
    stmt = select(ProjectQuote.id).where(
        ProjectQuote.project_id == project_id,
        ProjectQuote.version_no == version_no,
        ProjectQuote.deleted == 0,
    )
    if exclude_id:
        stmt = stmt.where(ProjectQuote.id != exclude_id)
    if db.scalar(stmt):
        raise BizException(R.PROJECT_QUOTE_VERSION_DUPLICATE, f"该项目已存在版本号 {version_no} 的报价")
    return version_no


def after_quote_transition(db: Session, quote: ProjectQuote, edge: Edge, user: Any) -> None:
    """流转后的字段副作用（**不 commit**）。

    状态本身由 `transitions.apply_transition` 写；这里只补「边带不出来」的列：
    批准时记审批人与审批时间。驳回意见由边的 `need` 直接写回 `reject_reason`。
    """
    if edge.action == "approve":
        quote.approved_by = getattr(user, "id", None)
        quote.approved_by_name = getattr(user, "name", "") or ""
        quote.approved_at = now()
        db.flush()
