from datetime import date

import pytest

from include.market_calendar import default_backfill_range, is_trading_day, trading_days


def test_b3_calendar_handles_weekends_and_published_closures() -> None:
    assert is_trading_day(date(2026, 9, 1))
    assert not is_trading_day(date(2026, 9, 7))
    assert not is_trading_day(date(2026, 9, 6))
    assert is_trading_day(date(2026, 7, 9))
    assert trading_days(date(2026, 9, 4), date(2026, 9, 8)) == [
        date(2026, 9, 4), date(2026, 9, 8)
    ]


def test_b3_calendar_includes_2021_and_2022_equities_closures() -> None:
    assert not is_trading_day(date(2021, 1, 25))
    assert not is_trading_day(date(2021, 7, 9))
    assert is_trading_day(date(2022, 1, 25))
    assert trading_days(date(2022, 12, 29), date(2023, 1, 2)) == [
        date(2022, 12, 29), date(2023, 1, 2)
    ]


def test_b3_calendar_includes_2023_and_2024_equities_closures() -> None:
    assert is_trading_day(date(2023, 12, 28))
    assert not is_trading_day(date(2023, 12, 29))
    assert not is_trading_day(date(2024, 11, 20))
    assert trading_days(date(2024, 2, 9), date(2024, 2, 14)) == [
        date(2024, 2, 9), date(2024, 2, 14)
    ]


def test_b3_calendar_includes_2027_equities_closures() -> None:
    assert is_trading_day(date(2027, 1, 4))
    assert not is_trading_day(date(2027, 2, 8))
    assert not is_trading_day(date(2027, 2, 9))
    assert not is_trading_day(date(2027, 12, 24))
    assert trading_days(date(2027, 2, 5), date(2027, 2, 10)) == [
        date(2027, 2, 5), date(2027, 2, 10)
    ]


def test_backfill_defaults_to_prior_session_and_one_calendar_year() -> None:
    assert default_backfill_range(date(2026, 9, 23)) == (
        date(2025, 9, 23), date(2026, 9, 22)
    )
    with pytest.raises(ValueError, match="has not been checked"):
        is_trading_day(date(2028, 1, 4))
