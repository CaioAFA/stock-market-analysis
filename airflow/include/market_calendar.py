"""B3 equities sessions checked against the published 2021–2027 calendars."""

from __future__ import annotations

from datetime import date, timedelta


# https://www.b3.com.br/en_us/solutions/platforms/puma-trading-system/for-members-and-traders/trading-calendar/holidays/
EQUITIES_CLOSED = {
    2021: frozenset({
        date(2021, 1, 1), date(2021, 1, 25), date(2021, 2, 15),
        date(2021, 2, 16), date(2021, 4, 2), date(2021, 4, 21),
        date(2021, 6, 3), date(2021, 7, 9), date(2021, 9, 7),
        date(2021, 10, 12), date(2021, 11, 2), date(2021, 11, 15),
        date(2021, 12, 24), date(2021, 12, 31),
    }),
    2022: frozenset({
        date(2022, 2, 28), date(2022, 3, 1), date(2022, 4, 15),
        date(2022, 4, 21), date(2022, 6, 16), date(2022, 9, 7),
        date(2022, 10, 12), date(2022, 11, 2), date(2022, 11, 15),
        date(2022, 12, 30),
    }),
    2023: frozenset({
        date(2023, 2, 20), date(2023, 2, 21), date(2023, 4, 7),
        date(2023, 4, 21), date(2023, 5, 1), date(2023, 6, 8),
        date(2023, 9, 7), date(2023, 10, 12), date(2023, 11, 2),
        date(2023, 11, 15), date(2023, 12, 25), date(2023, 12, 29),
    }),
    2024: frozenset({
        date(2024, 1, 1), date(2024, 2, 12), date(2024, 2, 13),
        date(2024, 3, 29), date(2024, 5, 1), date(2024, 5, 30),
        date(2024, 11, 15), date(2024, 11, 20), date(2024, 12, 24),
        date(2024, 12, 25), date(2024, 12, 31),
    }),
    2025: frozenset({
        date(2025, 1, 1), date(2025, 3, 3), date(2025, 3, 4),
        date(2025, 4, 18), date(2025, 4, 21), date(2025, 5, 1),
        date(2025, 6, 19), date(2025, 11, 20), date(2025, 12, 24),
        date(2025, 12, 25), date(2025, 12, 31),
    }),
    2026: frozenset({
        date(2026, 1, 1), date(2026, 2, 16), date(2026, 2, 17),
        date(2026, 4, 3), date(2026, 4, 21), date(2026, 5, 1),
        date(2026, 6, 4), date(2026, 9, 7), date(2026, 10, 12),
        date(2026, 11, 2), date(2026, 11, 20), date(2026, 12, 24),
        date(2026, 12, 25), date(2026, 12, 31),
    }),
    2027: frozenset({
        date(2027, 1, 1), date(2027, 2, 8), date(2027, 2, 9),
        date(2027, 3, 26), date(2027, 4, 21), date(2027, 5, 27),
        date(2027, 9, 7), date(2027, 10, 12), date(2027, 11, 2),
        date(2027, 11, 15), date(2027, 12, 24), date(2027, 12, 31),
    }),
}


def is_trading_day(day: date) -> bool:
    """Return whether ``day`` is a checked B3 equities trading session."""
    if day.year not in EQUITIES_CLOSED:
        raise ValueError(f"B3 trading calendar for {day.year} has not been checked")

    return day.weekday() < 5 and day not in EQUITIES_CLOSED[day.year]


def trading_days(start: date, end: date) -> list[date]:
    """Return checked B3 trading dates in the inclusive range."""
    if start > end:
        raise ValueError("start_date must be on or before end_date")

    days = []
    day = start

    while day <= end:
        if is_trading_day(day):
            days.append(day)

        day += timedelta(days=1)

    return days


def previous_trading_day(day: date) -> date:
    """Return the checked B3 trading session immediately before ``day``."""
    candidate = day - timedelta(days=1)

    while not is_trading_day(candidate):
        candidate -= timedelta(days=1)

    return candidate


def default_backfill_range(today: date) -> tuple[date, date]:
    """Return the one-year range ending with the B3 session before ``today``."""
    end = previous_trading_day(today)

    try:
        start = end.replace(year=end.year - 1) + timedelta(days=1)
    except ValueError:
        start = end.replace(year=end.year - 1, day=28) + timedelta(days=1)

    return start, end
