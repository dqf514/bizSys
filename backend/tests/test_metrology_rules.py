"""计量纯规则（B1a，0.45.0）：月加法 / 到期计算 / 到期分档。"""

from __future__ import annotations

from datetime import date, timedelta

from app.modules.asset.metrology_service import add_months, calc_next_date, expire_state


def test_add_months_clamps_month_end():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months(date(2026, 12, 31), 2) == date(2027, 2, 28)
    assert add_months(date(2026, 3, 15), 12) == date(2027, 3, 15)


def test_calc_next_date_prefers_months_then_days():
    last = date(2026, 1, 15)
    assert calc_next_date(last, 12, None) == date(2027, 1, 15)
    assert calc_next_date(last, None, 90) == date(2026, 4, 15)
    assert calc_next_date(last, 6, 90) == date(2026, 7, 15)  # 月优先
    assert calc_next_date(None, None, None) is None
    assert calc_next_date(None, None, None, fallback=last) == date(2027, 1, 15)  # 默认 12 个月


def test_expire_state_buckets():
    today = date(2026, 12, 14)
    assert expire_state(None, today) == (None, "none")
    assert expire_state(today - timedelta(days=1), today) == (-1, "overdue")
    assert expire_state(today, today) == (0, "near")
    assert expire_state(today + timedelta(days=30), today) == (30, "near")
    assert expire_state(today + timedelta(days=31), today) == (31, "normal")
