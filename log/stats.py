"""Month grid of gym days. Pure functions over a set of gym dates."""

from __future__ import annotations

import calendar
from datetime import date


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
