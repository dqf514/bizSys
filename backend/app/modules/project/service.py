"""项目管理服务（B5 CSV 31）。

职责：
- 项目与项目任务的生命周期维护；
- **甘特数据推导**：按项目任务的起止日期 + 进度生成甘特行，里程碑单独标注；
- **自动生成甘特**：从任务输入（task_task）与已发布排程（prd_schedule）推导项目任务的
  起止日期与分组，形成"任务输入 → 排期 → 项目甘特"的闭环；
- 进度回写：项目整体进度 = 各项目任务按权重加权平均。

模型中心（0.34.0 起）追加**项目报价**的纯逻辑：合计口径（服务端唯一算法）、同项目版本号
唯一性校验、流转后的字段副作用（审批人 / 审批时间）。费率卡目录在 `project/work_catalog.py`。

模型中心（0.35.0）追加：套用工艺模板（`apply_template`，排期算法在 `project/gantt.py`）、
WBS 进度日志（`record_progress`）、成本归集（`write_quote_baseline` / `cost_summary`）、
结项门禁校验（`assert_closure_gates`，门禁注册表在 `project/gates.py`）。
"""

import json
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.transitions import Edge
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.project import change_log as task_change_log
from app.modules.project import gantt as gantt_sched
from app.modules.project import gates as closure_gates
from app.modules.project.models import (
    ProcessTemplate,
    Project,
    ProjectCostLedger,
    ProjectQuote,
    ProjectTask,
    ProjectTaskChangeLog,
    ProjectTaskProgressLog,
)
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


def assert_project_writable(project: Project | None, action: str = "修改") -> None:
    """已结项项目只读（H2）：结项是审计证据点，之后不允许再增删改 WBS / 推进工序。"""
    if project is not None and (project.status or "") == "closed":
        raise BizException(R.PROJECT_INVALID_STATE, f"项目已结项，只读；不能{action}")


def resolve_task_owner(db: Session, owner_id: Any, owner_name: str = "") -> tuple[int | None, str]:
    """WBS 工序负责人必须关联系统账号（0.55.0）。

    优先按 ownerId；只给 ownerName 时按「姓名或登录名精确匹配启用账号」唯一解析；
    找不到 / 重名 / 无匹配账号一律 99126（不再允许手工自由填写姓名）。
    """
    from sqlalchemy import or_

    from app.modules.auth.models import User

    if owner_id is not None:
        u = db.get(User, int(owner_id))
        if u is None or u.deleted or u.status != "enabled":
            raise BizException(R.PROJECT_TASK_OWNER_INVALID, "负责人账号不存在或未启用")
        return int(u.id), (u.name or u.username or "")[:64]
    name = (owner_name or "").strip()
    if not name:
        return None, ""
    rows = list(
        db.scalars(
            select(User).where(
                User.deleted == 0,
                User.status == "enabled",
                or_(User.name == name, User.username == name),
            )
        ).all()
    )
    if len(rows) != 1:
        raise BizException(R.PROJECT_TASK_OWNER_INVALID, "负责人必须关联系统账号，请从人员列表选择")
    u = rows[0]
    return int(u.id), (u.name or u.username or "")[:64]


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
    # 最近更新（0.55.0）：任何字段变更 / 流转 / 进度都记在 change_log，按 task 取最新一条
    latest_logs = db.scalars(
        select(ProjectTaskChangeLog)
        .where(ProjectTaskChangeLog.project_id == project.id, ProjectTaskChangeLog.deleted == 0)
        .order_by(ProjectTaskChangeLog.id.desc())
    ).all()
    latest_by: dict[int, ProjectTaskChangeLog] = {}
    for lg in latest_logs:
        latest_by.setdefault(int(lg.project_task_id), lg)
    items = []
    for r in rows:
        latest = latest_by.get(int(r.id))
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
                # —— 模型中心（0.35.0）：WBS 语义（模板行才有值，手工行为空）——
                "wbsCode": r.wbs_code or "",
                "phase": r.phase or "",
                "isCritical": bool(r.is_critical),
                "gate": bool(r.gate),
                "autoDocs": [x for x in (r.auto_docs or "").split(",") if x],
                "templateCode": r.template_code or "",
                "actualDate": r.actual_date.strftime("%Y-%m-%d") if r.actual_date else "",
                # —— 工序流转（0.51.0）：实际工时与最近更新 ——
                "actualManHours": float(r.actual_man_hours or 0),
                "actualCncHours": float(r.actual_cnc_hours or 0),
                "suggestedManHours": float(r.suggested_man_hours or 0),
                "suggestedCncHours": float(r.suggested_cnc_hours or 0),
                "lastProgressAt": r.last_progress_at.strftime("%Y-%m-%d %H:%M:%S") if r.last_progress_at else "",
                "lastProgressBy": r.last_progress_by or "",
                "lastUpdateAt": (
                    latest.create_time.strftime("%Y-%m-%d %H:%M:%S")
                    if latest and latest.create_time
                    else (r.last_progress_at.strftime("%Y-%m-%d %H:%M:%S") if r.last_progress_at else "")
                ),
                "lastUpdateBy": (
                    latest.operator_name if latest and latest.operator_name else (r.last_progress_by or "")
                ),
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
    """人工流转后的字段副作用（**不 commit**）。

    0.35.0 起提交 / 批准 / 驳回三条边由审批引擎驱动，审批人与审批时间改在
    `project/flow_handlers.py::on_quote_approved` 里写；这里只服务仍然人工的
    `revise` / `void`（当前没有额外列要补，留作后续边副作用的落点）。
    """
    return None


# ---------------- 模型中心（0.35.0）：套用模板 / 进度 / 成本 / 结项 ----------------

#: 成本类型全集（字典 `mc_cost_type` 的取值）
COST_TYPES: tuple[str, ...] = ("labor", "machine", "material", "outsourced", "other")
#: 成本来源全集（字典 `mc_cost_source` 的取值）
COST_SOURCES: tuple[str, ...] = ("quote", "timesheet", "work_order", "outsourcing", "manual")


def wbs_task_no(project_no: str, wbs_code: str) -> str:
    """模板行的展示单号 =「项目编号-WBS 编码」（`prj_project_task.task_no`，**非唯一列**）。

    只做展示与检索，真正的身份是 `wbs_code`；列宽 32，拼接后超长则截断
    （截断只影响展示，不影响唯一性 —— 唯一性由 `(project_id, wbs_code)` 保证）。
    """
    no = f"{project_no}-{wbs_code}" if project_no else (wbs_code or "")
    return no[:32]


def apply_template(
    db: Session,
    project: Project,
    template: ProcessTemplate,
    user: Any,
    *,
    replace: bool = False,
    create_tasks: bool = True,
    owner_id: int | None = None,
    owner_name: str = "",
) -> dict:
    """把工艺模板排进项目窗口，生成 / 更新 WBS 行（甘特行）。

    排期算法在 `project/gantt.py`（纯逻辑，不读库）。本函数只负责落库：

    - 每个 WBS 行建一条 `prj_project_task`（`source='template'`、门禁行同时是里程碑）；
    - `create_tasks=True` 时为**新建**的行各建一条 `task_task`（草稿态、**不占任务单号** ——
      任务域的口径是「提交审批时发放，草稿不占号」，且 `task_no` 唯一索引不含软删列，
      重排时撞已软删的号会让整批失败），让排程域能看见这些工序；
    - `replace=True` 只重排**日期与模板属性**，不动已有行的进度 / 状态 / 负责人 / 关联任务
      （否则重排一次就把现场进度抹了）；模板里已不存在的 WBS 行**不删除**。

    Raises:
        BizException: 模板没有工序行 → 99111；项目缺计划开始 / 交期 → 99121；
            已套用过模板且未传 `replace` → 99121。
    """
    items = list(template.items)
    if not items:
        raise BizException(R.PROJECT_TEMPLATE_INVALID, f"工艺模板 {template.code} 没有工序行")
    plan = gantt_sched.schedule(gantt_sched.rows_from_items(items), project.start_date, project.end_date)
    if plan is None:
        raise BizException(R.PROJECT_TEMPLATE_APPLY_INVALID, "项目缺少计划开始 / 计划完成日期，无法排期")

    existing = {
        r.wbs_code: r
        for r in db.scalars(
            select(ProjectTask).where(
                ProjectTask.project_id == project.id,
                ProjectTask.deleted == 0,
                ProjectTask.wbs_code != "",
            )
        ).all()
    }
    if existing and not replace:
        raise BizException(
            R.PROJECT_TEMPLATE_APPLY_INVALID,
            f"项目已有 {len(existing)} 行 WBS，如需按模板重排请传 replace",
        )

    owner_id = owner_id if owner_id is not None else project.manager_id
    owner_name = (owner_name or project.manager_name or "").strip()
    created: list[ProjectTask] = []
    updated: list[ProjectTask] = []
    for seq, row in enumerate(plan.rows, start=1):
        pt = existing.get(row.code)
        if pt is None:
            pt = ProjectTask(
                project_id=project.id,
                task_no=wbs_task_no(project.project_no, row.code),
                task_name=row.name,
                seq=seq,
                owner_id=owner_id,
                owner_name=owner_name,
                progress=0,
                status="pending",
                source="template",
            )
            db.add(pt)
            created.append(pt)
        else:
            pt.seq = seq
            pt.task_name = row.name
            updated.append(pt)
        pt.start_date = row.start
        pt.end_date = row.end
        pt.depends_on = row.depends_on
        pt.weight = row.weight
        pt.milestone = 1 if row.gate else 0
        pt.wbs_code = row.code
        pt.phase = row.phase
        pt.is_critical = 1 if row.is_critical else 0
        pt.gate = 1 if row.gate else 0
        pt.auto_docs = ",".join(row.auto_docs)
        pt.template_code = template.code

    db.flush()

    tasks_created = 0
    if create_tasks:
        from app.services.biz_routing import center_map
        from app.services.task_groups import role_group_of

        item_by_code = {it.code: it for it in items}
        cmap = center_map(db)
        tpl_default_type = getattr(template, "default_task_type", "") or ""
        for pt in created:
            if pt.task_id:
                continue
            item = item_by_code.get(pt.wbs_code or "")
            center_code = (getattr(item, "center", "") or "") if item else ""
            c_info = cmap.get(center_code, {})
            task_type = (getattr(item, "task_type", "") or "") or tpl_default_type or "model"
            biz_block = (
                (getattr(item, "biz_block", "") or "")
                or c_info.get("bizBlock")
                or ("model_center" if center_code == "mc" else "")
                or (project.biz_block if hasattr(project, "biz_block") else "")
            )
            dept_id = project.dept_id
            dept_name = project.dept_name or ""
            if c_info.get("deptIds"):
                from app.modules.admin.models import Dept

                first_dept = db.get(Dept, c_info["deptIds"][0])
                if first_dept and not first_dept.deleted:
                    dept_id, dept_name = first_dept.id, first_dept.name
            task_owner_id, task_owner_name = owner_id, owner_name
            if c_info.get("defaultOwnerId"):
                from app.modules.auth.models import User as _U

                ou = db.get(_U, c_info["defaultOwnerId"])
                if ou and not ou.deleted and ou.status == "enabled":
                    task_owner_id = ou.id
                    task_owner_name = ou.name or ou.username
            task = Task(
                task_name=pt.task_name,
                task_type=task_type,
                biz_block=biz_block,
                role_group=role_group_of(task_type),
                dept_id=dept_id,
                dept_name=dept_name,
                owner_id=task_owner_id,
                owner_name=task_owner_name,
                executor_id=task_owner_id,
                executor_name=task_owner_name,
                contract_id=project.contract_id,
                contract_no=project.contract_no or "",
                customer_id=project.customer_id,
                customer_name=project.customer_name or "",
                project_id=project.id,
                route_source="template",
                plan_start_date=pt.start_date,
                plan_finish_date=pt.end_date,
                status="draft",
                progress=0,
                content=f"{project.project_no} {project.name} · WBS {pt.wbs_code}",
                create_by=getattr(user, "id", None),
            )
            db.add(task)
            db.flush()
            pt.task_id = task.id
            tasks_created += 1
        db.flush()

    recompute_progress(db, project)
    db.flush()
    return {
        "created": len(created),
        "updated": len(updated),
        "tasksCreated": tasks_created,
        "totalDays": plan.total_days,
        "compressRounds": plan.compress_rounds,
        "stretched": plan.stretched,
        "spanDays": plan.span_days,
    }


def record_progress(
    db: Session,
    project_task: ProjectTask,
    *,
    progress: Any,
    note: str = "",
    actual_date: date | None = None,
    user: Any = None,
) -> ProjectTaskProgressLog:
    """记一条 WBS 进度日志并更新甘特行（**不 commit**）。

    进度本身仍是 `prj_project_task.progress`（单一真相），本表只是审计轨迹；
    项目整体进度仍走 `recompute_progress` 的加权实现。

    Raises:
        BizException: 进度不是 0 ~ 100 的整数 → 99115。
    """
    try:
        value = int(progress)
    except (TypeError, ValueError):
        raise BizException(R.PROJECT_PROGRESS_INVALID, "进度必须是 0 ~ 100 的整数") from None
    if value < 0 or value > 100:
        raise BizException(R.PROJECT_PROGRESS_INVALID, "进度必须是 0 ~ 100 的整数")

    before = int(project_task.progress or 0)
    project_task.progress = value
    project_task.status = "done" if value >= 100 else ("doing" if value > 0 else "pending")
    if actual_date:
        project_task.actual_date = actual_date
    elif value >= 100 and not project_task.actual_date:
        project_task.actual_date = date.today()
    if getattr(user, "id", None):
        project_task.update_by = user.id
    # 表格「最近更新」列直接读这两列（读时不再反查日志表）
    project_task.last_progress_at = datetime.now()
    project_task.last_progress_by = (getattr(user, "name", "") or getattr(user, "username", "") or "")[:64]

    log = ProjectTaskProgressLog(
        project_task_id=project_task.id,
        project_id=project_task.project_id,
        wbs_code=project_task.wbs_code or "",
        progress_before=before,
        progress_after=value,
        actual_date=project_task.actual_date,
        note=(note or "")[:500],
        operator_id=getattr(user, "id", None),
        operator_name=getattr(user, "name", "") or "",
    )
    db.add(log)
    db.flush()
    note_text = (note or "").strip()
    task_change_log.write_change(
        db,
        project_task,
        "progress",
        user,
        summary=f"进度 {before}% → {value}%" + (f"：{note_text}" if note_text else ""),
        field_name="progress",
        old_value=before,
        new_value=value,
    )

    project = db.get(Project, project_task.project_id)
    if project and not project.deleted:
        recompute_progress(db, project)
        db.flush()
    return log


def write_quote_baseline(db: Session, quote: ProjectQuote) -> list[ProjectCostLedger]:
    """报价审批通过 → 幂等写「报价基线」成本行（`source_type='quote'`）。

    幂等口径：`(project_id, source_no=版本号, cost_type)` 已存在就跳过 —— 同一版本号
    重复触发（审批回滚后重跑、事件重放）不会把基线写两遍。
    """
    labor_hours = float(quote.labor_hours or 0) + float(quote.fixture_hours or 0) + float(quote.part_hours or 0)
    amounts = {
        "labor": labor_hours * float(quote.rate_labor or 0),
        "machine": float(quote.cnc_hours or 0) * float(quote.rate_cnc or 0),
        "material": float(quote.material_cost or 0),
        "outsourced": float(quote.outsourced_cost or 0),
        "other": float(quote.other_cost or 0),
    }
    period = (quote.approved_at or now()).strftime("%Y-%m")
    created: list[ProjectCostLedger] = []
    for cost_type in COST_TYPES:
        amount = round(float(amounts.get(cost_type) or 0), 2)
        if amount == 0:
            continue
        exists = db.scalar(
            select(ProjectCostLedger.id).where(
                ProjectCostLedger.project_id == quote.project_id,
                ProjectCostLedger.source_type == "quote",
                ProjectCostLedger.source_no == (quote.version_no or ""),
                ProjectCostLedger.cost_type == cost_type,
                ProjectCostLedger.deleted == 0,
            )
        )
        if exists:
            continue
        row = ProjectCostLedger(
            project_id=quote.project_id,
            project_no=quote.project_no or "",
            wbs_code="",
            cost_type=cost_type,
            amount=amount,
            period=period,
            source_type="quote",
            source_no=quote.version_no or "",
            note=f"报价基线 {quote.version_no}",
        )
        db.add(row)
        created.append(row)
    if created:
        db.flush()
    return created


def cost_buckets(rows: Iterable[tuple[str, str, Any]]) -> dict:
    """成本分桶（**唯一口径**，`cost_summary` 与 BI 跨项目汇总都调它）。

    P1-6：旧实现 `total = baseline + actual` 把「报价基线」与「实际发生」两个**互斥口径**相加，
    页面显示的「总成本」比预算还高，纯属误导；`byType` 也把两类混在一起。
    现在：`total` = **实际发生合计**，`variance = actual - baseline`（偏差），
    并按类型拆成 `baselineByType` / `actualByType` 两套。
    """
    by_type: dict[str, float] = dict.fromkeys(COST_TYPES, 0.0)
    by_source: dict[str, float] = dict.fromkeys(COST_SOURCES, 0.0)
    baseline_by_type: dict[str, float] = dict.fromkeys(COST_TYPES, 0.0)
    actual_by_type: dict[str, float] = dict.fromkeys(COST_TYPES, 0.0)
    baseline = 0.0
    actual = 0.0
    for cost_type, source_type, amount in rows:
        value = float(amount or 0)
        by_type[cost_type] = round(by_type.get(cost_type, 0.0) + value, 2)
        by_source[source_type] = round(by_source.get(source_type, 0.0) + value, 2)
        if source_type == "quote":
            baseline += value
            baseline_by_type[cost_type] = round(baseline_by_type.get(cost_type, 0.0) + value, 2)
        else:
            actual += value
            actual_by_type[cost_type] = round(actual_by_type.get(cost_type, 0.0) + value, 2)
    return {
        "byType": by_type,
        "bySource": by_source,
        "baselineByType": baseline_by_type,
        "actualByType": actual_by_type,
        "baseline": round(baseline, 2),
        "actual": round(actual, 2),
        "variance": round(actual - baseline, 2),
        # `total` 语义 = 实际发生合计（不再是 baseline + actual）
        "total": round(actual, 2),
    }


def cost_summary(db: Session, project_id: int) -> dict:
    """项目成本汇总（按成本类型 / 按来源；基线 = 报价，实际 = 其它来源）。"""
    rows = db.execute(
        select(
            ProjectCostLedger.cost_type,
            ProjectCostLedger.source_type,
            func.coalesce(func.sum(ProjectCostLedger.amount), 0),
        )
        .where(ProjectCostLedger.project_id == project_id, ProjectCostLedger.deleted == 0)
        .group_by(ProjectCostLedger.cost_type, ProjectCostLedger.source_type)
    ).all()
    return cost_buckets(rows)


def closure_cost_snapshot(db: Session, project: Project) -> str:
    """结项时的成本汇总快照（JSON 文本；台账后续再变也不影响已归档的单据）。"""
    return json.dumps(cost_summary(db, project.id), ensure_ascii=False)


def assert_closure_gates(db: Session, project: Project) -> list[dict]:
    """结项门禁全通过才放行（**只读**，不写库）。

    Returns:
        全部门禁的评估结果（`passed=True`）。

    Raises:
        BizException: 任一门禁未通过 → 99119（消息里列出卡在哪一道）。
    """
    blocked = closure_gates.blocked_gates(db, project)
    if blocked:
        detail = "；".join(f"{g['label']}：{g['detail']}" for g in blocked)
        raise BizException(R.PROJECT_CLOSURE_GATE_BLOCKED, f"结项门禁未通过 —— {detail}")
    return closure_gates.evaluate_gates(db, project)
