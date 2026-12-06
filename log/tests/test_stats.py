from datetime import date, timedelta

from log import stats

MON = date(2026, 11, 30)  # a Monday


def week(start, *offsets):
    return {start + timedelta(days=o) for o in offsets}


def test_no_days_no_streak():
    assert stats.week_streak(set(), MON, 3) == 0


def test_full_weeks_in_a_row():
    days = week(MON, 0, 2, 4) | week(MON - timedelta(days=7), 0, 1, 3) | week(MON - timedelta(days=14), 1, 2, 6)
    assert stats.week_streak(days, MON + timedelta(days=6), 3) == 3


def test_week_in_progress_does_not_break_the_streak():
    last_week = week(MON - timedelta(days=7), 0, 2, 4)
    # Tuesday, one session so far this week
    assert stats.week_streak(last_week | week(MON, 0), MON + timedelta(days=1), 3) == 1
    # and it counts as soon as the target is reached
    assert stats.week_streak(last_week | week(MON, 0, 1, 2), MON + timedelta(days=2), 3) == 2


def test_a_missed_week_ends_the_streak():
    days = week(MON, 0, 1, 2) | week(MON - timedelta(days=14), 0, 1, 2)
    assert stats.week_streak(days, MON + timedelta(days=3), 3) == 1


def test_week_below_target_does_not_count():
    days = week(MON - timedelta(days=7), 0, 3)
    assert stats.week_streak(days, MON, 3) == 0
    assert stats.week_streak(days, MON, 2) == 1


def test_streak_crosses_new_year():
    # Mon 28 Dec 2026 .. Sun 3 Jan 2027 is one week
    days = {date(2026, 12, 29), date(2026, 12, 31), date(2027, 1, 2), date(2027, 1, 4), date(2027, 1, 5), date(2027, 1, 7)}
    assert stats.week_streak(days, date(2027, 1, 8), 3) == 2


def test_days_this_week():
    days = week(MON, 0, 2) | {MON - timedelta(days=1)}
    assert stats.days_this_week(days, MON + timedelta(days=3)) == 2


def test_month_grid_shape():
    grid = stats.month_grid(2026, 12, {date(2026, 12, 6)}, date(2026, 12, 6))
    assert all(len(w) == 7 for w in grid)
    assert grid[0][0]["date"] == date(2026, 11, 30) and not grid[0][0]["in_month"]
    cells = {c["date"]: c for w in grid for c in w}
    assert cells[date(2026, 12, 6)]["went"] and cells[date(2026, 12, 6)]["today"]
    assert cells[date(2026, 12, 7)]["future"] and not cells[date(2026, 12, 7)]["went"]


def test_shift_month():
    assert stats.shift_month(2026, 12, 1) == (2027, 1)
    assert stats.shift_month(2026, 1, -1) == (2025, 12)
