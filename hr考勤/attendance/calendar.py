from __future__ import annotations

from datetime import date, timedelta


def _date_range(start: date, end: date) -> frozenset[date]:
    values: set[date] = set()
    current = start
    while current <= end:
        values.add(current)
        current += timedelta(days=1)
    return frozenset(values)


# 国务院办公厅国办发明电〔2025〕7号。
HOLIDAYS_2026 = frozenset().union(
    _date_range(date(2026, 1, 1), date(2026, 1, 3)),
    _date_range(date(2026, 2, 15), date(2026, 2, 23)),
    _date_range(date(2026, 4, 4), date(2026, 4, 6)),
    _date_range(date(2026, 5, 1), date(2026, 5, 5)),
    _date_range(date(2026, 6, 19), date(2026, 6, 21)),
    _date_range(date(2026, 9, 25), date(2026, 9, 27)),
    _date_range(date(2026, 10, 1), date(2026, 10, 7)),
)

MAKEUP_WORKDAYS_2026 = frozenset(
    {
        date(2026, 1, 4),
        date(2026, 2, 14),
        date(2026, 2, 28),
        date(2026, 5, 9),
        date(2026, 9, 20),
        date(2026, 10, 10),
    }
)


def is_workday(value: date) -> bool:
    """Return the official workday status where a configured calendar exists."""
    if value.year == 2026:
        if value in MAKEUP_WORKDAYS_2026:
            return True
        if value in HOLIDAYS_2026:
            return False
    return value.weekday() < 5


def is_weekend_or_holiday(value: date) -> bool:
    return not is_workday(value)


def calendar_warning(years: set[int]) -> str | None:
    unsupported = sorted(year for year in years if year != 2026)
    if not unsupported:
        return None
    values = "、".join(str(year) for year in unsupported)
    return f"{values} 年未配置法定节假日，已按周一至周五作为工作日处理。"
