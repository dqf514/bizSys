"""排程工作日历与班次（纯函数优先 + sys_config 读写，不依赖 DB 即可单测）。

配置存 `sys_config` 键 `production.calendar`（JSON）：
`{"workdays":[1,2,3,4,5], "dayStart":"08:00", "dayEnd":"17:00",
  "breakStart":"12:00", "breakEnd":"13:00", "holidays":["2027-01-01"]}`

约定：`workdays` 使用 ISO 星期（周一=1 … 周日=7）；未配置或配置非法时回落
「周一至周五 08:00–17:00、午休 12:00–13:00」8 小时工作制，不猜午夜连续工作。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

DEFAULT_CALENDAR: dict[str, Any] = {
    "workdays": [1, 2, 3, 4, 5],
    "dayStart": "08:00",
    "dayEnd": "17:00",
    "breakStart": "12:00",
    "breakEnd": "13:00",
    "holidays": [],
}


@dataclass
class WorkCalendar:
    workdays: set[int] = field(default_factory=lambda: {1, 2, 3, 4, 5})
    day_start: time = time(8, 0)
    day_end: time = time(17, 0)
    break_start: time | None = time(12, 0)
    break_end: time | None = time(13, 0)
    holidays: set[date] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workdays": sorted(self.workdays),
            "dayStart": self.day_start.strftime("%H:%M"),
            "dayEnd": self.day_end.strftime("%H:%M"),
            "breakStart": self.break_start.strftime("%H:%M") if self.break_start else "",
            "breakEnd": self.break_end.strftime("%H:%M") if self.break_end else "",
            "holidays": sorted(d.isoformat() for d in self.holidays),
        }


def _parse_hm(s: str | None, fallback: time) -> time:
    if not s or not isinstance(s, str):
        return fallback
    try:
        parts = s.strip().split(":")
        h, m = int(parts[0]), int(parts[1])
        if 0 <= h <= 23 and 0 <= m <= 59:
            return time(h, m)
    except Exception:  # noqa: BLE001
        pass
    return fallback


def parse_calendar(raw: dict[str, Any] | None) -> WorkCalendar:
    cfg = dict(DEFAULT_CALENDAR)
    if isinstance(raw, dict):
        for k in ("workdays", "dayStart", "dayEnd", "breakStart", "breakEnd", "holidays"):
            if k in raw and raw[k] is not None:
                cfg[k] = raw[k]
    wd_raw = cfg["workdays"]
    workdays = (
        {int(x) for x in wd_raw if str(x).strip().isdigit() and 1 <= int(x) <= 7}
        if isinstance(wd_raw, list) else set()
    )
    if not workdays:
        workdays = {1, 2, 3, 4, 5}
    day_start = _parse_hm(cfg["dayStart"], time(8, 0))
    day_end = _parse_hm(cfg["dayEnd"], time(17, 0))
    if day_end <= day_start:
        day_start, day_end = time(8, 0), time(17, 0)
    bs = _parse_hm(cfg["breakStart"], time(12, 0)) if cfg.get("breakStart") else None
    be = _parse_hm(cfg["breakEnd"], time(13, 0)) if cfg.get("breakEnd") else None
    if bs is not None and be is not None and (be <= bs or be <= day_start or bs >= day_end):
        bs, be = None, None
    holidays: set[date] = set()
    if isinstance(cfg["holidays"], list):
        for h in cfg["holidays"]:
            try:
                holidays.add(date.fromisoformat(str(h)[:10]))
            except ValueError:
                continue
    return WorkCalendar(
        workdays=workdays,
        day_start=day_start,
        day_end=day_end,
        break_start=bs,
        break_end=be,
        holidays=holidays,
    )


def load_calendar(db) -> WorkCalendar:
    from app.modules.settings import service as settings_svc

    raw = settings_svc.get_value(db, "production.calendar") or ""
    if not raw:
        return parse_calendar(None)
    try:
        return parse_calendar(json.loads(raw))
    except Exception:  # noqa: BLE001
        return parse_calendar(None)


def windows_on(day: date, cal: WorkCalendar) -> list[tuple[datetime, datetime]]:
    """某日工作时段（已扣除午休、跳过非工作日与节假日）。"""
    if day.isoweekday() not in cal.workdays or day in cal.holidays:
        return []
    d0 = datetime.combine(day, cal.day_start)
    d1 = datetime.combine(day, cal.day_end)
    segs = [(d0, d1)]
    if cal.break_start and cal.break_end:
        b0 = datetime.combine(day, cal.break_start)
        b1 = datetime.combine(day, cal.break_end)
        out: list[tuple[datetime, datetime]] = []
        for s, e in segs:
            if b1 <= s or b0 >= e:
                out.append((s, e))
            else:
                if b0 > s:
                    out.append((s, min(b0, e)))
                if b1 < e:
                    out.append((max(b1, s), e))
        segs = out
    return [(s, e) for s, e in segs if e > s]


def next_work_start(dt: datetime, cal: WorkCalendar, max_days: int = 400) -> datetime:
    """把任意时间点推到最近一个可开工的工作时段起点。"""
    cur = dt.replace(microsecond=0)
    for offset in range(max_days):
        day = (cur + timedelta(days=offset)).date() if offset else cur.date()
        for s, e in windows_on(day, cal):
            if cur <= s:
                return s
            if s <= cur < e:
                return cur
    return cur


def add_work_hours(start: datetime, hours: float, cal: WorkCalendar) -> datetime:
    """从 start 起在工作时段内累计指定工时后对应的结束时间点。"""
    remaining = max(float(hours or 0), 0.0)
    if remaining <= 0:
        return next_work_start(start, cal)
    cur = next_work_start(start, cal)
    day = cur.date()
    for _ in range(800):
        for s, e in windows_on(day, cal):
            seg_s = s if cur <= s else cur
            if seg_s >= e:
                continue
            avail_h = (e - seg_s).total_seconds() / 3600.0
            if remaining <= avail_h + 1e-9:
                return seg_s + timedelta(hours=remaining)
            remaining -= avail_h
        day = day + timedelta(days=1)
        cur = datetime.combine(day, cal.day_start)
    return cur


def find_slot_cal(
    earliest: datetime,
    duration_hours: float,
    resources: list[Any],
    occupied: dict[tuple[str, int], list[tuple[datetime, datetime]]],
    cal: WorkCalendar,
    max_shift_iter: int = 2000,
) -> tuple[datetime, datetime, list[str]]:
    """日历版贪心求最早可行时段（能顺延到空档算正常排期，超过顺延上限才 conflict）。"""
    start = next_work_start(earliest, cal)
    notes: list[str] = []
    last_conflict = ""
    for _ in range(max_shift_iter):
        end = add_work_hours(start, duration_hours, cal)
        blocked_until: datetime | None = None
        blocker_name = ""
        for a in resources:
            ref_id = a.get("ref_id") if isinstance(a, dict) else getattr(a, "ref_id", None)
            dim = a.get("dimension") if isinstance(a, dict) else getattr(a, "dimension", "")
            rname = a.get("resource_name") if isinstance(a, dict) else getattr(a, "resource_name", "")
            rcode = a.get("resource_code") if isinstance(a, dict) else getattr(a, "resource_code", "")
            if ref_id is None:
                continue
            for s, e in occupied.get((dim, int(ref_id)), []):
                if s < end and start < e:
                    if blocked_until is None or e > blocked_until:
                        blocked_until = e
                        blocker_name = rname or rcode or str(ref_id)
                    last_conflict = f"{rname or rcode or ref_id} 时段冲突（占用至 {e:%Y-%m-%d %H:%M}）"
        if blocked_until is None:
            return start, end, []
        start = next_work_start(blocked_until, cal)
        notes.append(f"避让 {blocker_name} 已占用时段")
    return start, add_work_hours(start, duration_hours, cal), [last_conflict or "超过顺延上限，未能避开资源冲突"]
