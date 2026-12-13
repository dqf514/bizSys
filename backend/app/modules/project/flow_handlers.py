"""项目域的**事件联动**（F5）。

系统不是"记录工具"：任务一旦进入执行，项目就该自动从"策划中"推进到"执行中"，
而不是让人再去项目页面手工改一次状态。这类跨域联动统一走事件总线，
并且**每个联动都有独立开关**（管理员可在「流程与事件开关」面板逐项停用）。

模型中心（0.35.0）在本文件追加**审批引擎的回调**（`registry.FlowBinding.on_approved` /
`on_rejected`，签名 `(db, row, event)`，由 `registry.apply_result` 在同事务里裸调用）：

- `on_quote_approved` —— SoD「编制人不得自批」+ 记审批人 + 幂等写报价成本基线；
- `on_quote_rejected` —— 把审批意见写回 `reject_reason`；
- `on_closure_approved` —— 落结项日期 / 归档人 / 成本快照，并把项目推进到 `closed`；
- `on_closure_rejected` —— 驳回意见写回结项单。

**钩子抛异常 = 整笔审批回滚**（`apply_result` 不吞异常，审批 router 也不会 commit），
所以 SoD 用 `raise BizException(99105)` 实现是 fail-closed 的：编制人自批时，
状态仍停在 `approving`、待办仍 pending，可以换人重新审批。
"""

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.events import DocumentStatusChanged, TaskAssigned, publish, subscribe, switch_key
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.project import service as svc
from app.modules.project.models import Project, ProjectClosure, ProjectQuote, ProjectTask

# 开关：任务进入执行时自动推进项目状态
SWITCH_TASK_START = switch_key("TaskAssigned", "project.start")

#: 结项归档时允许把项目推进到 `closed` 的来源状态（已取消 / 已结项的项目不动）
CLOSABLE_PROJECT_STATUSES = ("planning", "executing", "accepting")


def _on_task_assigned(event: TaskAssigned) -> None:
    """任务进入执行 → 关联项目由 planning 推进到 executing。"""
    db: Session = event.db
    rows = db.scalars(
        select(ProjectTask).where(
            ProjectTask.task_id == event.task_id,
            ProjectTask.deleted == 0,
        )
    ).all()
    for pt in rows:
        project = db.get(Project, pt.project_id)
        if not project or project.deleted:
            continue
        if project.status != "planning":
            continue
        project.status = "executing"
        project.version = (project.version or 0) + 1
        project.update_time = datetime.now()
        publish(
            DocumentStatusChanged(
                biz_type="project",
                biz_id=project.id,
                doc_label=f"{project.project_no} {project.name}",
                from_status="planning",
                to_status="executing",
                operator_id=event.operator_id,
                db=db,
            )
        )


def register_flow_handlers() -> None:
    """由 ``app.modules.approval.wiring.install()`` 显式装配。"""
    subscribe(TaskAssigned, _on_task_assigned, key=SWITCH_TASK_START, name="project.start_on_task")


# ---------------- 模型中心（0.35.0）：审批引擎回调 ----------------


def _operator_name(db: Session, user_id: int) -> str:
    if not user_id:
        return ""
    user = db.get(User, user_id)
    if not user:
        return ""
    return user.name or user.username or ""


def on_quote_approved(db: Session, quote: ProjectQuote, event) -> None:
    """报价审批通过：SoD 校验 → 记审批人 → 幂等写成本基线。

    Raises:
        BizException: 编制人自批 → 99105（**整笔审批回滚**，fail-closed）。
    """
    operator_id = int(getattr(event, "operator_id", 0) or 0)
    creator = int(getattr(quote, "create_by", 0) or 0)
    if creator and operator_id and creator == operator_id:
        raise BizException(R.PROJECT_QUOTE_SOD, "报价编制人不得审批自己的报价")

    quote.approved_by = operator_id or None
    quote.approved_by_name = _operator_name(db, operator_id)
    quote.approved_at = datetime.now()
    db.flush()
    svc.write_quote_baseline(db, quote)


def on_quote_rejected(db: Session, quote: ProjectQuote, event) -> None:
    """报价被驳回：把审批意见写回 `reject_reason`（审批引擎要求驳回必填意见）。"""
    comment = str(getattr(event, "comment", "") or "").strip()
    if comment:
        quote.reject_reason = comment[:500]
        db.flush()


def on_closure_approved(db: Session, closure: ProjectClosure, event) -> None:
    """结项审批通过：落归档信息 + 成本快照，并把项目推进到 `closed`。"""
    operator_id = int(getattr(event, "operator_id", 0) or 0)
    closure.close_date = closure.close_date or date.today()
    closure.archived_at = datetime.now()
    closure.archived_by = operator_id or None
    closure.archived_by_name = _operator_name(db, operator_id)

    project = db.get(Project, closure.project_id)
    if project and not project.deleted:
        closure.cost_summary = svc.closure_cost_snapshot(db, project)
        closure.final_revision = closure.final_revision or (project.current_revision or "")
        prev = project.status
        if prev in CLOSABLE_PROJECT_STATUSES:
            project.status = "closed"
            project.version = (project.version or 0) + 1
            project.update_time = datetime.now()
            project.update_by = operator_id or project.update_by
            db.flush()
            publish(
                DocumentStatusChanged(
                    biz_type="project",
                    biz_id=project.id,
                    doc_label=f"{project.project_no} {project.name}",
                    from_status=prev,
                    to_status="closed",
                    operator_id=operator_id,
                    db=db,
                )
            )
    db.flush()


def on_closure_rejected(db: Session, closure: ProjectClosure, event) -> None:
    """结项被驳回：驳回意见写回结项单（状态由 `apply_result` 退回 `docs_ready`）。"""
    comment = str(getattr(event, "comment", "") or "").strip()
    if comment:
        closure.reject_reason = comment[:500]
        db.flush()
