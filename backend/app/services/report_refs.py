"""报告引用解析（跨域只读服务，0.33.0）。

任务全过程追溯的「报告输出」节点（`task_trace.node_code='output_report'`）此前只存一段
自由文本 `ref_no`：既不校验它是不是真实存在的报告号，也不校验它是不是**这个任务**的报告。
于是 `task_trace` 与 `rpt_report` 成了两份可以各说各话的记录 —— 追溯里写着
「报告已输出 BG2026xxxx」，而那份报告其实不存在、已删除，或根本属于别的任务。

本模块只做只读解析，与 `app/services/sample_movements.py` / `resource_refs.py` 同规格：
**只读、不 commit、不写库**。任务域据此在写入时校验、出参时回显报告的权威状态。
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class ReportRef:
    """一条报告引用（id / 报告号 / 状态 / 所属任务）。"""

    id: int
    report_no: str
    status: str
    task_id: int


def _model():
    from app.modules.report.models import Report

    return Report


def resolve(db: Session, report_no: str) -> ReportRef | None:
    """按报告号解析；不存在 / 已软删 → None（调用方决定报什么错）。"""
    no = (report_no or "").strip()
    if not no:
        return None
    report = _model()
    row = db.scalars(select(report).where(report.report_no == no, report.deleted == 0)).first()
    if row is None:
        return None
    return ReportRef(id=row.id, report_no=row.report_no, status=row.status or "", task_id=row.task_id)


def resolve_many(db: Session, report_nos: list[str]) -> dict[str, ReportRef]:
    """批量解析（列表 / 流程图用，避免 N+1）：`{报告号: ReportRef}`。"""
    nos = [n for n in dict.fromkeys((x or "").strip() for x in report_nos) if n]
    if not nos:
        return {}
    report = _model()
    rows = db.scalars(select(report).where(report.report_no.in_(nos), report.deleted == 0)).all()
    return {
        r.report_no: ReportRef(id=r.id, report_no=r.report_no, status=r.status or "", task_id=r.task_id) for r in rows
    }


def task_report_numbers(db: Session, task_id: int, limit: int = 20) -> list[str]:
    """该任务下的报告号（报错信息里提示用户「可以选哪些」，避免只回一句「不存在」）。"""
    report = _model()
    rows = db.scalars(
        select(report.report_no)
        .where(report.task_id == task_id, report.deleted == 0)
        .order_by(report.id)
        .limit(limit)
    ).all()
    return list(rows)
