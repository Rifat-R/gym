"""Month grid of gym days. Pure functions over the gym days and what was
trained on each."""

from __future__ import annotations

import calendar
from datetime import date


def month_grid(year: int, month: int, days: dict[date, list[str]], today: date) -> list[list[dict]]:
    """Weeks of the month, Monday first. `days` maps each gym day to the names
    of the routines trained that day. Each cell is a dict with the date, those
    names, and whether it is in the month, a gym day, today, or still in the
    future."""
    weeks = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        weeks.append(
            [
                {
                    "date": d,
                    "in_month": d.month == month,
                    "went": d in days,
                    "routines": days.get(d, []),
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
