"""工艺模板排期算法（模型中心 0.35.0，`project/gantt.py` 纯逻辑层，不读库）。

覆盖：

- **固定工期优先** + 柔性工序按权重分摊剩余工期；
- 固定合计 ≥ 计划总工期 → 固定工序整体按比例压缩、柔性各 1 天；
- 前推口径 `ES = max(前置 EF) + 1 天`（前置缺失 / 顺序在后的一律忽略）；
- 压缩**最多 3 轮**（不无限循环）、跨度短于窗口时**拉伸一次且不越交期**；
- 窗口非法（缺日期 / 交期早于开始 / 没有工序）返回 `None` 而不是抛异常；
- `rows_from_items` 的鸭子类型（ORM 行 / 纯文本 `auto_docs` / weight 0 兜底）。
"""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

from app.modules.project import gantt as G


def _row(code: str, *, days: int = 0, weight: float = 1.0, dep: str = "", **kw) -> G.TemplateRow:
    return G.TemplateRow(code=code, name=f"工序{code}", days=days, weight=weight, depends_on=dep, **kw)


# ---------------- 工期分摊 ----------------


def test_fixed_days_win_and_flex_shares_remainder_by_weight():
    rows = [_row("A", days=3), _row("B", weight=1), _row("C", weight=3)]
    # 固定 3 天；剩余 5 天按 1:3 分给 B / C
    assert G.durations(rows, 8) == {"A": 3, "B": 1, "C": 4}


def test_fixed_overflow_compresses_proportionally_and_flex_gets_one_day():
    rows = [_row("A", days=10), _row("B", days=10), _row("C")]
    assert G.durations(rows, 8) == {"A": 4, "B": 4, "C": 1}


def test_flex_never_gets_zero_days():
    rows = [_row("A", days=9), _row("B", weight=1), _row("C", weight=1)]
    dur = G.durations(rows, 10)
    assert dur["B"] >= 1 and dur["C"] >= 1


# ---------------- 前推 ----------------


def test_forward_pushes_by_predecessor_end_plus_one_day():
    rows = [_row("A", days=2), _row("B", days=3, dep="A")]
    out = G.forward(rows, date(2026, 1, 1), {"A": 2, "B": 3})
    assert (out[0].start, out[0].end) == (date(2026, 1, 1), date(2026, 1, 2))
    # ES = 前置 EF + 1 天
    assert (out[1].start, out[1].end) == (date(2026, 1, 3), date(2026, 1, 5))


def test_forward_takes_latest_of_multiple_predecessors():
    rows = [_row("A", days=2), _row("B", days=5), _row("C", days=1, dep="A,B")]
    out = G.forward(rows, date(2026, 1, 1), {"A": 2, "B": 5, "C": 1})
    # A 结束于 01-02、B 结束于 01-05 → ES = max(EF) + 1 = 01-06
    assert out[2].start == date(2026, 1, 6)


def test_forward_ignores_unknown_and_later_predecessors():
    # A 的前置 B 在表里但**顺序在后**（还没前推出来）→ 忽略
    rows = [_row("A", days=2, dep="B"), _row("B", days=2)]
    out = G.forward(rows, date(2026, 1, 1), {"A": 2, "B": 2})
    assert out[0].start == date(2026, 1, 1)
    assert out[1].start == date(2026, 1, 1)

    # 前置根本不存在 → 同样从窗口起点开始
    orphan = G.forward([_row("A", days=2, dep="ZZ")], date(2026, 1, 1), {"A": 2})
    assert orphan[0].start == date(2026, 1, 1)


# ---------------- 排期整体 ----------------


def test_schedule_parallel_rows_stretch_to_window_without_crossing_due():
    rows = [_row("A", days=2), _row("B", days=2)]
    plan = G.schedule(rows, "2026-01-01", "2026-01-10")
    assert plan is not None
    assert plan.total_days == 10
    assert plan.stretched is True
    assert plan.compress_rounds == 0
    assert max(r.end for r in plan.rows) <= plan.due
    assert plan.span_days == 10


def test_schedule_compression_is_capped_at_three_rounds():
    # 三个串行柔性工序，权重均分 8 天 → 各 3 天 = 9 天 > 窗口 8 天；
    # 等比压缩后仍是 3 天，所以 3 轮封顶（**不无限循环**）。
    rows = [_row("A"), _row("B", dep="A"), _row("C", dep="B")]
    plan = G.schedule(rows, date(2026, 1, 1), date(2026, 1, 8))
    assert plan is not None
    assert plan.compress_rounds == 3
    assert plan.stretched is False


def test_schedule_serial_chain_fits_window():
    rows = [_row("A", days=2), _row("B", days=2, dep="A"), _row("C", days=2, dep="B")]
    plan = G.schedule(rows, "2026-03-02", "2026-03-07")
    assert plan is not None
    assert plan.span_days <= plan.total_days
    assert max(r.end for r in plan.rows) <= plan.due
    assert [r.code for r in plan.rows] == ["A", "B", "C"]


def test_schedule_returns_none_for_invalid_window():
    rows = [_row("A", days=1)]
    assert G.schedule(rows, None, "2026-01-10") is None
    assert G.schedule(rows, "2026-01-10", None) is None
    assert G.schedule(rows, "2026-01-10", "2026-01-01") is None  # 交期早于开始
    assert G.schedule([], "2026-01-01", "2026-01-10") is None


def test_schedule_keeps_template_attributes():
    rows = [
        _row("0100", days=3, gate=True, is_critical=True, phase=G.PHASE_DESIGN, auto_docs=("work_order",)),
        _row("1200", days=3, weight=5, dep="0100", phase=G.PHASE_SHIP, auto_docs=("shipment",)),
    ]
    plan = G.schedule(rows, "2026-01-01", "2026-01-06")
    assert plan is not None
    first, last = plan.rows
    assert (first.gate, first.is_critical, first.phase) == (True, True, G.PHASE_DESIGN)
    assert first.auto_docs == ("work_order",)
    assert last.phase == G.PHASE_SHIP and last.depends_on == "0100"
    # 权重必须**穿过排期**落到 WBS 行上（项目整体进度按它加权）
    assert first.weight == 1.0
    assert last.weight == 5.0


# ---------------- 入参与兜底 ----------------


def test_parse_date_accepts_date_datetime_and_text():
    assert G.parse_date(date(2026, 5, 1)) == date(2026, 5, 1)
    assert G.parse_date(datetime(2026, 5, 1, 13, 30)) == date(2026, 5, 1)
    assert G.parse_date("2026-05-01") == date(2026, 5, 1)
    assert G.parse_date("2026-05-01 13:30:00") == date(2026, 5, 1)
    assert G.parse_date("") is None
    assert G.parse_date(None) is None
    assert G.parse_date("不是日期") is None


def test_rows_from_items_is_duck_typed():
    items = [
        SimpleNamespace(
            code="0800",
            name="检验",
            days="2",
            weight=0,  # 0 权重兜底成 1.0（否则分摊会除零）
            depends_on="0600,0700",
            is_critical=1,
            gate=0,
            phase="review",
            auto_docs="inspection,shipment",
        )
    ]
    rows = G.rows_from_items(items)
    assert len(rows) == 1
    row = rows[0]
    assert row.days == 2
    assert row.weight == 1.0
    assert row.depends_on == "0600,0700"
    assert row.is_critical is True and row.gate is False
    assert row.phase == "review"
    assert row.auto_docs == ("inspection", "shipment")


def test_phase_and_docs_fall_back_by_code_range():
    rows = [_row("0800", phase=G.PHASE_REVIEW, auto_docs=("inspection",))]
    assert G.phase_of(rows, "0800") == G.PHASE_REVIEW
    assert G.docs_for(rows, "0800") == ("inspection",)
    # 模板里没有这一行 → 按编号区间兜底 / 单据为空
    assert G.phase_of(rows, "0100") == G.PHASE_DESIGN
    assert G.phase_of(rows, "0500") == G.PHASE_PROCESS
    assert G.phase_of(rows, "1000") == G.PHASE_REVIEW
    assert G.phase_of(rows, "1200") == G.PHASE_SHIP
    assert G.phase_of(rows, "乱码") == G.PHASE_PROCESS
    assert G.docs_for(rows, "1200") == ()
