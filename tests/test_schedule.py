from datetime import datetime

from app import schedule as sched


def dt(text: str) -> datetime:
    return datetime.fromisoformat(text)


def test_daily_next_run_rolls_to_tomorrow():
    schedule = {"type": "daily", "time": "09:00"}
    assert sched.next_run(schedule, dt("2026-12-10T08:00:00")) == dt("2026-12-10T09:00:00")
    assert sched.next_run(schedule, dt("2026-12-10T10:00:00")) == dt("2026-12-11T09:00:00")


def test_weekly_picks_selected_day():
    # 2026-12-10 은 목요일
    schedule = {"type": "weekly", "time": "07:30", "days": [0]}  # 월요일
    assert sched.next_run(schedule, dt("2026-12-10T08:00:00")) == dt("2026-12-14T07:30:00")


def test_monthly_clamps_last_day():
    schedule = {"type": "monthly", "time": "09:00", "day": 31}
    assert sched.next_run(schedule, dt("2026-02-01T08:00:00")) == dt("2026-02-28T09:00:00")


def test_manual_has_no_next_run():
    assert sched.next_run({"type": "manual"}, dt("2026-12-10T08:00:00")) is None
    assert sched.describe({"type": "manual"}) == "수동 실행만"


def test_is_due_within_grace_and_once_per_slot():
    schedule = {"type": "daily", "time": "09:00"}
    due, key = sched.is_due(schedule, dt("2026-12-10T09:05:00"), None, 15)
    assert due is True
    assert key == "2026-12-10T09:00"
    due_again, _ = sched.is_due(schedule, dt("2026-12-10T09:06:00"), key, 15)
    assert due_again is False


def test_is_due_skips_late_slot_outside_grace():
    due, key = sched.is_due({"type": "daily", "time": "09:00"}, dt("2026-12-10T10:00:00"), None, 15)
    assert due is False
    assert key == "2026-12-10T09:00"


def test_describe_reads_korean():
    assert sched.describe({"type": "daily", "time": "08:30"}) == "매일 08:30"
    assert "월" in sched.describe({"type": "weekly", "time": "09:00", "days": [0, 2]})
    assert sched.describe({"type": "monthly", "time": "09:00", "day": 5}) == "매월 5일 09:00"


def test_normalize_rejects_unknown_type():
    out = sched.normalize({"type": "hourly", "time": "99:99"})
    assert out["type"] == "manual"
    assert out["time"] == "09:00"
