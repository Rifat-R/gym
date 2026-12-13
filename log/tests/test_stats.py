from datetime import date

from log import stats

def test_month_grid_shape():
    grid = stats.month_grid(2026, 12, {date(2026, 12, 6): ["Push day", "Arm day"]}, date(2026, 12, 6))
    assert all(len(w) == 7 for w in grid)
    assert grid[0][0]["date"] == date(2026, 11, 30) and not grid[0][0]["in_month"]
    cells = {c["date"]: c for w in grid for c in w}
    assert cells[date(2026, 12, 6)]["went"] and cells[date(2026, 12, 6)]["today"]
    assert cells[date(2026, 12, 6)]["routines"] == ["Push day", "Arm day"]
    assert cells[date(2026, 12, 7)]["future"] and not cells[date(2026, 12, 7)]["went"]
    assert cells[date(2026, 12, 7)]["routines"] == []


def test_shift_month():
    assert stats.shift_month(2026, 12, 1) == (2027, 1)
    assert stats.shift_month(2026, 1, -1) == (2025, 12)
