"""Activity grid and streak. Pure functions over a set of gym dates."""

from __future__ import annotations

import calendar
from collections import Counter
from datetime import date, timedelta


def week_start(d: date) -> date:
    """Monday of the week containing d."""
    return d - timedelta(days=d.weekday())


def week_streak(days: set[date], today: date, target: int) -> int:
    """Consecutive weeks (Mon-Sun) with at least `target` gym days.

    The current week counts once it reaches the target, and never breaks the
    streak while it is still in progress.
    """
    target = max(1, target)
    per_week = Counter(week_start(d) for d in days if d <= today)
    week = week_start(today)
    if per_week[week] < target:
        week -= timedelta(days=7)
    streak = 0
    while per_week[week] >= target:
        streak += 1
        week -= timedelta(days=7)
    return streak


def days_this_week(days: set[date], today: date) -> int:
    start = week_start(today)
    return sum(1 for d in days if start <= d <= today)


def month_grid(year: int, month: int, days: set[date], today: date) -> list[list[dict]]:
    """Weeks of the month, Monday first. Each cell is a dict with the date and
    whether it is in the month, a gym day, today, or still in the future."""
    weeks = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        weeks.append(
            [
                {
                    "date": d,
                    "in_month": d.month == month,
                    "went": d in days,
                    "today": d == today,
                    "future": d > today,
                }
                for d in week
            ]
        )
    return weeks


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1
