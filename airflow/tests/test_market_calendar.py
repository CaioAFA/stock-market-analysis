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


def test_backfill_defaults_to_prior_session_and_one_calendar_year() -> None:
    assert default_backfill_range(date(2026, 9, 23)) == (
        date(2025, 9, 23), date(2026, 9, 22)
    )
    with pytest.raises(ValueError, match="has not been checked"):
        is_trading_day(date(2027, 1, 4))
