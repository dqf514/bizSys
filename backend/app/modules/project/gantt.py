"""工艺模板排期（纯逻辑层，模型中心 0.35.0）。

只做「模板工序行 → 带起止日期的 WBS 行」这一件事，**不依赖 ORM、不读库、不 commit**
（与 `task/extension.py` 同规格），因此可以脱离数据库单测排期规则。

排期规则（固定工期 + 权重分摊 + 前推 + 压缩/拉伸）：

1. **固定工期优先**：模板行带 `days > 0` 的按固定天数；`days <= 0` 的是柔性工序，
   把「计划总工期 − 固定天数合计」按 `weight` 分摊给它们。
2. **固定天数超工期**（固定合计 ≥ 计划总工期）：柔性工序各给 1 天，固定工序**整体按比例压缩**。
3. **按前置关系前推**：`ES = max(前置 EF) + 1 天`（前置不在表里 / 顺序在后的一律忽略）。
4. **压缩**：前推后跨度超过计划窗口就整体等比压缩，**最多 3 轮**。
5. **拉伸**：并行分支让跨度明显短于计划窗口时，按比例拉伸一次，且**不得越过交期**。

阶段（`phase`）与自动单据（`auto_docs`）在模板里没有时按编号区间兜底，兜底值同样是英文码
（中文只做标签，由字典 `mc_phase` 提供）。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

#: 阶段英文码（字典 `mc_phase` 的取值）
PHASE_DESIGN = "design"
PHASE_PROCESS = "process"
PHASE_REVIEW = "review"
PHASE_SHIP = "ship"

#: 自动单据类型（由各域在落地时登记构造器，见 `project/autodocs.py`）
DOC_WORK_ORDER = "work_order"
DOC_INSPECTION = "inspection"
DOC_SHIPMENT = "shipment"


@dataclass(frozen=True, slots=True)
class TemplateRow:
    """一行模板工序（字段与 `prj_process_template_item` 一一对应）。"""

    code: str
    name: str
    days: int = 0
    weight: float = 1.0
    depends_on: str = ""
    is_critical: bool = False
    gate: bool = False
    phase: str = PHASE_PROCESS
    auto_docs: tuple[str, ...] = ()


#: 压缩轮数（既有口径：最多 3 轮；3 轮后仍超窗口时用取整兜底收敛，不再计入轮数）
MAX_COMPRESS_ROUNDS = 3


@dataclass(frozen=True, slots=True)
class ScheduledRow:
    """排期结果的一行。"""

    code: str
    name: str
    start: date
    end: date
    depends_on: str
    is_critical: bool
    gate: bool
    phase: str
    auto_docs: tuple[str, ...]
    #: 模板行权重 —— 落 WBS 行时要写回 `prj_project_task.weight`（项目整体进度按它加权）
    weight: float = 1.0


@dataclass(frozen=True, slots=True)
class Schedule:
    """一次排期的完整结果。"""

    rows: tuple[ScheduledRow, ...]
    start: date
    due: date
    total_days: int
    compress_rounds: int
    stretched: bool
    #: 压到下限（每行至少 1 天）仍超出计划窗口 —— 调用方应提示「交期太紧」
    overdue: bool = False

    @property
    def span_days(self) -> int:
        """排出的实际跨度（含首尾）。"""
        if not self.rows:
            return 0
        return (max(r.end for r in self.rows) - self.start).days + 1


def parse_date(value: object) -> date | None:
    """把 `date` / `datetime` / `YYYY-MM-DD` 文本解析成 `date`，解析不了返回 None。"""
    if isinstance(value, datetime):  # datetime 是 date 的子类，必须先判
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def rows_from_items(items: Iterable[object]) -> list[TemplateRow]:
    """把 `prj_process_template_item` 行（或任何同形对象）转成 `TemplateRow`。

    鸭子类型：只要有 `code` / `name` / `days` / `weight` / `depends_on` / `is_critical` /
    `gate` / `phase` / `auto_docs` 即可，不 import 模型 —— 保持本模块可脱离 ORM 单测。
    """

    def _int(value: object) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    def _float(value: object) -> float:
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0

    def _docs(value: object) -> tuple[str, ...]:
        if isinstance(value, str):
            return tuple(x.strip() for x in value.split(",") if x.strip())
        if isinstance(value, (list, tuple)):
            return tuple(str(x).strip() for x in value if str(x).strip())
        return ()

    out: list[TemplateRow] = []
    for it in items:
        out.append(
            TemplateRow(
                code=str(getattr(it, "code", "") or ""),
                name=str(getattr(it, "name", "") or ""),
                days=_int(getattr(it, "days", 0)),
                weight=_float(getattr(it, "weight", 1)) or 1.0,
                depends_on=str(getattr(it, "depends_on", "") or ""),
                is_critical=bool(_int(getattr(it, "is_critical", 0))),
                gate=bool(_int(getattr(it, "gate", 0))),
                phase=str(getattr(it, "phase", "") or PHASE_PROCESS),
                auto_docs=_docs(getattr(it, "auto_docs", ())),
            )
        )
    return out


def phase_of(rows: Iterable[TemplateRow], code: str) -> str:
    """该工序的阶段；模板里没有这一行时按编号区间兜底。"""
    for row in rows:
        if row.code == (code or ""):
            return row.phase or PHASE_PROCESS
    try:
        n = int(str(code or "")[:4])
    except ValueError:
        return PHASE_PROCESS
    if n <= 300:
        return PHASE_DESIGN
    if n <= 900:
        return PHASE_PROCESS
    if n <= 1100:
        return PHASE_REVIEW
    return PHASE_SHIP


def docs_for(rows: Iterable[TemplateRow], code: str) -> tuple[str, ...]:
    """该工序完成后要自动生成的业务单据类型（模板里没有这一行则为空）。"""
    for row in rows:
        if row.code == (code or ""):
            return tuple(row.auto_docs)
    return ()


def durations(rows: Iterable[TemplateRow], total_days: int) -> dict[str, int]:
    """每行工期：固定天数优先，剩余工期按权重分给柔性工序；固定天数超工期则整体压缩。"""
    rows = list(rows)
    fixed = [r for r in rows if r.days > 0]
    flex = [r for r in rows if r.days <= 0]
    fixed_sum = sum(r.days for r in fixed)
    out: dict[str, int] = {}
    if fixed and fixed_sum >= total_days:
        for r in fixed:
            out[r.code] = max(1, round(r.days * total_days / fixed_sum))
        for r in flex:
            out[r.code] = 1
        return out
    for r in fixed:
        out[r.code] = r.days
    if flex:
        remain = max(total_days - fixed_sum, len(flex))
        weight_sum = sum(r.weight for r in flex) or len(flex)
        for r in flex:
            out[r.code] = max(1, round(remain * r.weight / weight_sum))
    return out


def forward(rows: Iterable[TemplateRow], start: date, dur: dict[str, int]) -> list[ScheduledRow]:
    """按前置关系前推：`ES = max(前置 EF) + 1 天`；前置缺失或顺序在后的一律忽略。"""
    out: list[ScheduledRow] = []
    end_of: dict[str, date] = {}
    for row in rows:
        deps = [d.strip() for d in (row.depends_on or "").split(",") if d.strip()]
        begin = start
        for dep in deps:
            dep_end = end_of.get(dep)
            if dep_end is not None and dep_end + timedelta(days=1) > begin:
                begin = dep_end + timedelta(days=1)
        finish = begin + timedelta(days=max(1, dur.get(row.code, 1)) - 1)
        end_of[row.code] = finish
        out.append(
            ScheduledRow(
                code=row.code,
                name=row.name,
                start=begin,
                end=finish,
                depends_on=row.depends_on,
                is_critical=row.is_critical,
                gate=row.gate,
                phase=row.phase or PHASE_PROCESS,
                auto_docs=tuple(row.auto_docs),
                weight=float(row.weight or 1.0),
            )
        )
    return out


def schedule(rows: Iterable[TemplateRow], start: date | str | None, due: date | str | None) -> Schedule | None:
    """把模板工序排进「计划开始 ~ 计划交期」窗口。

    窗口不合法（缺日期 / 交期早于开始 / 没有工序）返回 `None` —— 调用方负责报错，
    本模块不抛业务异常。
    """
    rows = list(rows)
    begin, end = parse_date(start), parse_date(due)
    if not rows or begin is None or end is None or end < begin:
        return None
    total = (end - begin).days + 1
    dur = durations(rows, total)
    rounds = 0
    scheduled = forward(rows, begin, dur)
    # 常规压缩最多 3 轮（保留既有口径）
    for _ in range(MAX_COMPRESS_ROUNDS):
        span = (max(r.end for r in scheduled) - begin).days + 1
        if span <= total:
            break
        rounds += 1
        scale = total / span
        dur = {k: max(1, round(v * scale)) for k, v in dur.items()}
        scheduled = forward(rows, begin, dur)
    # P1-4：3 轮后仍未收敛（取整导致不动/回弹，柔性工序会被撑出几十天）→
    # 用向下取整兜底（不增加 compress_rounds），直到不超窗或已到每行 1 天下限。
    span = (max(r.end for r in scheduled) - begin).days + 1
    if span > total:
        for _ in range(12):
            scale = total / span
            next_dur = {k: max(1, int(v * scale)) for k, v in dur.items()}
            if next_dur == dur:
                break
            dur = next_dur
            scheduled = forward(rows, begin, dur)
            span = (max(r.end for r in scheduled) - begin).days + 1
            if span <= total:
                break
    overdue = (max(r.end for r in scheduled) - begin).days + 1 > total
    stretched = False
    span = (max(r.end for r in scheduled) - begin).days + 1
    if span < total:
        scale = total / span
        stretched_dur = {k: max(1, round(v * scale)) for k, v in dur.items()}
        stretched_rows = forward(rows, begin, stretched_dur)
        if max(r.end for r in stretched_rows) <= end:
            scheduled = stretched_rows
            stretched = True
    return Schedule(
        rows=tuple(scheduled),
        start=begin,
        due=end,
        total_days=total,
        compress_rounds=rounds,
        stretched=stretched,
        overdue=overdue,
    )


__all__ = [
    "DOC_INSPECTION",
    "DOC_SHIPMENT",
    "DOC_WORK_ORDER",
    "PHASE_DESIGN",
    "PHASE_PROCESS",
    "PHASE_REVIEW",
    "PHASE_SHIP",
    "Schedule",
    "ScheduledRow",
    "TemplateRow",
    "docs_for",
    "durations",
    "forward",
    "parse_date",
    "phase_of",
    "rows_from_items",
    "schedule",
]
