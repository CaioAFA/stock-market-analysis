from datetime import date

import pandas as pd

from include.swing_backtest.trade_signals import CurrentSelection, detect_trade_signals
from include.swing_backtest.strategy_history import SelectedStrategy


def test_detects_ema_crossover_on_requested_close():
    selection = CurrentSelection(
        "PETR4F",
        SelectedStrategy.EMA_9_21_CROSSOVER,
        {
            "reward_risk_multiplier": 2.0,
            "moving_average_stop_buffer_fraction": 0.01,
            "trailing_stop_fraction": 0.10,
            "maximum_holding_sessions": 60,
        },
    )
    frame = pd.DataFrame(
        [
            ("PETR4F", "2026-01-02", 10, 10, 9, 9.5, 9, 10, 8, 7),
            ("PETR4F", "2026-01-05", 10, 11, 9, 10.5, 11, 10, 8, 7),
        ],
        columns=(
            "ticker", "trade_date", "open_price", "high_price", "low_price", "close_price",
            "ema_9_close", "ema_21_close", "wma_50_close", "wma_200_close",
        ),
    )

    report = detect_trade_signals((selection,), frame, date(2026, 1, 5))

    assert len(report.signals) == 1
    assert report.signals[0].signal_close_price == 10.5
    assert report.signals[0].initial_stop_price == 9.9


def test_does_not_signal_without_requested_date_entry_condition():
    selection = CurrentSelection(
        "PETR4F",
        SelectedStrategy.EMA_9_21_CROSSOVER,
        {
            "reward_risk_multiplier": 2.0,
            "moving_average_stop_buffer_fraction": 0.01,
            "trailing_stop_fraction": 0.10,
            "maximum_holding_sessions": 60,
        },
    )
    frame = pd.DataFrame(
        [
            ("PETR4F", "2026-01-02", 10, 10, 9, 9.5, 9, 10, 8, 7),
            ("PETR4F", "2026-01-05", 10, 11, 9, 10.5, 10, 10, 8, 7),
        ],
        columns=(
            "ticker", "trade_date", "open_price", "high_price", "low_price", "close_price",
            "ema_9_close", "ema_21_close", "wma_50_close", "wma_200_close",
        ),
    )

    assert detect_trade_signals((selection,), frame, date(2026, 1, 5)).signals == ()


def test_skips_ticker_when_required_indicator_is_unavailable_on_signal_date():
    selection = CurrentSelection(
        "PETR4F",
        SelectedStrategy.EMA_9_21_CROSSOVER,
        {
            "reward_risk_multiplier": 2.0,
            "moving_average_stop_buffer_fraction": 0.01,
            "trailing_stop_fraction": 0.10,
            "maximum_holding_sessions": 60,
        },
    )
    frame = pd.DataFrame(
        [
            ("PETR4F", "2026-01-02", 10, 10, 9, 9.5, 9, None, 8, 7),
            ("PETR4F", "2026-01-05", 10, 11, 9, 10.5, 11, None, 8, 7),
        ],
        columns=(
            "ticker", "trade_date", "open_price", "high_price", "low_price", "close_price",
            "ema_9_close", "ema_21_close", "wma_50_close", "wma_200_close",
        ),
    )

    report = detect_trade_signals((selection,), frame, date(2026, 1, 5))

    assert report.signals == ()
    assert report.skipped_tickers == ("PETR4F",)
