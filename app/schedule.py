"""예약 스케줄 계산: 수동 / 매일 / 매주 / 매월."""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]

SCHEDULE_TYPES = ("manual", "daily", "weekly", "monthly")


def parse_hhmm(value: str | None, fallback: tuple[int, int] = (9, 0)) -> tuple[int, int]:
    if not value or not isinstance(value, str) or ":" not in value:
        return fallback
    try:
        hour, minute = value.split(":", 1)
        h, m = int(hour), int(minute)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except (TypeError, ValueError):
        pass
    return fallback


def normalize(schedule: dict | None) -> dict:
    schedule = dict(schedule or {})
    stype = schedule.get("type") or "manual"
    if stype not in SCHEDULE_TYPES:
        stype = "manual"
    hour, minute = parse_hhmm(schedule.get("time"), (9, 0))
    out: dict = {"type": stype, "time": f"{hour:02d}:{minute:02d}"}
    if stype == "weekly":
        days = schedule.get("days") or [0, 1, 2, 3, 4]
        clean: list[int] = []
        for d in days:
            try:
                di = int(d)
            except (TypeError, ValueError):
                continue
            if 0 <= di <= 6 and di not in clean:
                clean.append(di)
        out["days"] = sorted(clean) or [0, 1, 2, 3, 4]
    if stype == "monthly":
        try:
            day = int(schedule.get("day") or 1)
        except (TypeError, ValueError):
            day = 1
        out["day"] = min(31, max(1, day))
    return out


def describe(schedule: dict | None) -> str:
    s = normalize(schedule)
    if s["type"] == "manual":
        return "수동 실행만"
    if s["type"] == "daily":
        return f"매일 {s['time']}"
    if s["type"] == "weekly":
        days = "·".join(WEEKDAYS[d] for d in s.get("days", []))
        return f"매주 {days} {s['time']}"
    if s["type"] == "monthly":
        return f"매월 {s.get('day', 1)}일 {s['time']}"
    return "수동 실행만"


def _month_day(year: int, month: int, day: int) -> int:
    last = calendar.monthrange(year, month)[1]
    return min(day, last)


def _at(base: datetime, hour: int, minute: int) -> datetime:
    return base.replace(hour=hour, minute=minute, second=0, microsecond=0)


def next_run(schedule: dict | None, now: datetime | None = None) -> datetime | None:
    """다음 예정 시각. 수동이면 None."""
    s = normalize(schedule)
    now = now or datetime.now()
    if s["type"] == "manual":
        return None
    hour, minute = parse_hhmm(s["time"])

    if s["type"] == "daily":
        candidate = _at(now, hour, minute)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate

    if s["type"] == "weekly":
        days = s.get("days") or [0, 1, 2, 3, 4]
        for offset in range(0, 8):
            day = now + timedelta(days=offset)
            if day.weekday() in days:
                candidate = _at(day, hour, minute)
                if candidate > now:
                    return candidate
        return None

    if s["type"] == "monthly":
        day_num = _month_day(now.year, now.month, s.get("day", 1))
        candidate = now.replace(day=day_num, hour=hour, minute=minute, second=0, microsecond=0)
        if candidate > now:
            return candidate
        year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
        day_num = _month_day(year, month, s.get("day", 1))
        return datetime(year, month, day_num, hour, minute)
    return None


def occurrence_at_or_before(schedule: dict | None, now: datetime | None = None) -> datetime | None:
    """지금 시각 기준으로 가장 최근에 지나간 예정 시각(오늘 이미 지난 슬롯 포함)."""
    s = normalize(schedule)
    now = now or datetime.now()
    if s["type"] == "manual":
        return None
    hour, minute = parse_hhmm(s["time"])

    if s["type"] == "daily":
        candidate = _at(now, hour, minute)
        return candidate if candidate <= now else candidate - timedelta(days=1)

    if s["type"] == "weekly":
        days = s.get("days") or [0, 1, 2, 3, 4]
        for offset in range(0, 8):
            day = now - timedelta(days=offset)
            if day.weekday() in days:
                candidate = _at(day, hour, minute)
                if candidate <= now:
                    return candidate
        return None

    if s["type"] == "monthly":
        day_num = _month_day(now.year, now.month, s.get("day", 1))
        candidate = now.replace(day=day_num, hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= now:
            return candidate
        year, month = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
        day_num = _month_day(year, month, s.get("day", 1))
        return datetime(year, month, day_num, hour, minute)
    return None


def slot_key(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M")


def is_due(
    schedule: dict | None,
    now: datetime | None = None,
    last_slot: str | None = None,
    grace_minutes: int = 15,
) -> tuple[bool, str | None]:
    """(실행해야 하는가, 해당 슬롯 키).

    예정 시각이 지난 뒤 grace_minutes 안에만 실행한다. PC가 꺼져 있어 놓친
    예약을 몇 시간 뒤에 뒤늦게 실행하는 일을 막기 위함이다.
    """
    now = now or datetime.now()
    occurrence = occurrence_at_or_before(schedule, now)
    if occurrence is None:
        return False, None
    key = slot_key(occurrence)
    if last_slot == key:
        return False, key
    if (now - occurrence).total_seconds() > max(0, int(grace_minutes)) * 60:
        return False, key
    return True, key


def upcoming(schedule: dict | None, now: datetime | None = None) -> list[datetime]:
    """대시보드 안내용: 앞으로 3회 예정 시각."""
    out: list[datetime] = []
    cursor = now or datetime.now()
    for _ in range(3):
        nxt = next_run(schedule, cursor)
        if nxt is None:
            break
        out.append(nxt)
        cursor = nxt
    return out
