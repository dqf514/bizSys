"""样品流转统一时间线（样品三台账收敛，0.27.0）。

样品在系统里原本有三条互不相干的「账」：

- `task_sample` + `task_sample_flow` —— 任务样品的在库/出库（出入库单确认时回写）；
- `ast_prototype` + `ast_prototype_loan` —— 样件台账与借出归还；
- `vis_sample_handover` —— 访客带入样品/样车的交接。

0.27.0 起三者**单向**收敛到样件台账：`task_sample.prototype_id` 与
`vis_sample_handover.prototype_id` 指向 `ast_prototype.id`（**不反向写、不双写**，
样件台账不感知任务样品与访客交接）。三条流水**不物理合并** —— 它们是三种形态的单据
（任务样品流水只是状态翻转、借出单有单号与应还日期、交接单有送/收双方），
合并只发生在**读取时**：按样件把三类流水拼成一条时间线，本模块即该只读视图。

跨域服务（不属于任何模块）：只读，不 commit，不写库。
"""

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException

SOURCES = ("task_sample", "prototype_loan", "visitor_handover")


def _unique(db: Session, col, value: str):
    """按列精确匹配样件台账，**只有唯一命中**才返回（重名视为未匹配）。"""
    from app.modules.asset.models import Prototype

    value = (value or "").strip()
    if not value:
        return None
    rows = db.scalars(select(Prototype).where(col == value, Prototype.deleted == 0)).all()
    return rows[0] if len(rows) == 1 else None


def resolve_prototype(
    db: Session,
    *,
    prototype_id: int | None = None,
    sample_no: str = "",
    vin: str = "",
    barcode: str = "",
) -> tuple[int | None, str]:
    """把样品/交接单解析到样件台账 `ast_prototype`，返回 `(id, code)`。

    口径：显式 `prototype_id` 优先（不存在/已删 → 10002）→ VIN 唯一匹配 →
    编号唯一匹配（`sample_no` / `barcode` 依次对 `code`、`vin`）。**匹配不到就返回
    `(None, "")`** —— 不猜、不新建样件，让数据保持「未关联」而不是错关联。
    """
    from app.modules.asset.models import Prototype

    if prototype_id:
        p = db.get(Prototype, prototype_id)
        if not p or p.deleted:
            raise BizException(R.GENERIC_NOT_FOUND, "关联样件不存在")
        return p.id, p.code or ""

    for col, value in (
        (Prototype.vin, vin),
        (Prototype.code, sample_no),
        (Prototype.vin, sample_no),
        (Prototype.code, barcode),
        (Prototype.vin, barcode),
    ):
        p = _unique(db, col, value)
        if p:
            return p.id, p.code or ""
    return None, ""


def _dt(value) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    return None


def _fmt(value) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return ""


def timeline(
    db: Session,
    *,
    prototype_id: int | None = None,
    sample_id: int | None = None,
    limit: int = 200,
) -> list[dict]:
    """样品流转轨迹（时间倒序）。

    - 传 `prototype_id`：该样件的全部流水 —— 任务样品出入库 + 借出/归还 + 访客交接；
    - 只传 `sample_id`：先取该样品的 `prototype_id`，有则同上（口径与样件一致），
      没有则只返回它自己的任务样品流水；
    - 两者都为空 → 空列表（不做全表扫描）。
    """
    from app.modules.asset.models import PrototypeLoan
    from app.modules.task.models import Task, TaskSample, TaskSampleFlow
    from app.modules.visitor.models import VisitorSampleHandover

    if not prototype_id and not sample_id:
        return []

    if sample_id and not prototype_id:
        sample = db.get(TaskSample, sample_id)
        if sample is not None and not sample.deleted:
            prototype_id = sample.prototype_id

    rows: list[tuple[datetime, dict]] = []

    # ① 任务样品出入库流水
    if prototype_id or sample_id:
        stmt = (
            select(TaskSampleFlow, TaskSample, Task)
            .join(TaskSample, TaskSample.id == TaskSampleFlow.sample_id)
            .outerjoin(Task, Task.id == TaskSampleFlow.task_id)
            .where(TaskSampleFlow.deleted == 0)
        )
        if prototype_id:
            stmt = stmt.where(TaskSample.prototype_id == prototype_id)
        else:
            stmt = stmt.where(TaskSampleFlow.sample_id == sample_id)
        for flow, sample, task in db.execute(stmt).all():
            rows.append((
                _dt(flow.at) or datetime.min,
                {
                    "source": "task_sample",
                    "action": flow.action,
                    "at": _fmt(flow.at),
                    "refNo": (task.task_no or "") if task else "",
                    "sampleNo": sample.sample_no or "",
                    "sampleName": sample.name or "",
                    "operatorName": flow.operator_name or "",
                    "counterparty": "",
                    "remark": flow.remark or "",
                },
            ))

    if prototype_id:
        # ② 样件借出 / 归还（一单两事件）
        loans = db.scalars(
            select(PrototypeLoan)
            .where(PrototypeLoan.prototype_id == prototype_id, PrototypeLoan.deleted == 0)
            .order_by(PrototypeLoan.id.desc())
        ).all()
        for loan in loans:
            borrowed_at = loan.loan_date or loan.create_time
            rows.append((
                _dt(borrowed_at) or datetime.min,
                {
                    "source": "prototype_loan",
                    "action": "borrow",
                    "at": _fmt(borrowed_at),
                    "refNo": loan.loan_no or "",
                    "sampleNo": loan.prototype_code or "",
                    "sampleName": loan.prototype_name or "",
                    "operatorName": loan.borrower_name or "",
                    "counterparty": loan.handler_name or "",
                    "remark": loan.purpose or loan.remark or "",
                },
            ))
            if loan.status == "returned" and loan.return_date:
                rows.append((
                    _dt(loan.return_date) or datetime.min,
                    {
                        "source": "prototype_loan",
                        "action": "return",
                        "at": _fmt(loan.return_date),
                        "refNo": loan.loan_no or "",
                        "sampleNo": loan.prototype_code or "",
                        "sampleName": loan.prototype_name or "",
                        "operatorName": loan.handler_name or "",
                        "counterparty": loan.borrower_name or "",
                        "remark": loan.remark or "",
                    },
                ))

        # ③ 访客样品 / 样车交接
        handovers = db.scalars(
            select(VisitorSampleHandover)
            .where(VisitorSampleHandover.prototype_id == prototype_id, VisitorSampleHandover.deleted == 0)
            .order_by(VisitorSampleHandover.id.desc())
        ).all()
        for h in handovers:
            rows.append((
                _dt(h.handover_at) or datetime.min,
                {
                    "source": "visitor_handover",
                    "action": "handover",
                    "at": _fmt(h.handover_at),
                    "refNo": h.handover_no or "",
                    "sampleNo": h.sample_no or "",
                    "sampleName": h.sample_name or "",
                    "operatorName": h.handover_user_name or "",
                    "counterparty": h.receive_user_name or "",
                    "remark": h.remark or "",
                },
            ))

    rows.sort(key=lambda r: r[0], reverse=True)
    return [item for _, item in rows[:limit]]
