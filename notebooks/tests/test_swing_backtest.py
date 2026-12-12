from __future__ import annotations

import math

import pandas as pd
import pytest

from swing_backtest import (
    BacktestConfig,
    CommissionModel,
    Ema921CrossoverStrategy,
    Ema921CrossoverWithWmaRegimeStrategy,
    MeanReversionToEma21Strategy,
    MovingAverageSupportStopLoss,
    PercentStopLoss,
    ProfitTarget,
    RiskRewardTarget,
    Strategy,
    TimeLimit,
    TrailingStop,
    TrendAlignmentStrategy,
    TrendPullbackToEma21Strategy,
    Wma50200CrossoverStrategy,
)
from swing_backtest.data import normalize_market_data


class ScriptedStrategy(Strategy):
    """A deterministic strategy used to isolate order-execution behavior."""

    name = "Scripted"

    def __init__(self, entry_indices: set[int], exit_indices: set[int], **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.entry_indices = entry_indices
        self.exit_indices = exit_indices


    def entry_signal(self, history: pd.DataFrame, index: int) -> bool:
        return index in self.entry_indices


    def indicator_exit_signal(self, history: pd.DataFrame, index: int) -> bool:
        return index in self.exit_indices


def bars(*rows: dict[str, float | str]) -> pd.DataFrame:
    """Build compact valid market data, allowing individual values to be overridden."""

    base_rows = []
    for index, row in enumerate(rows):
        close = float(row.get("close_price", 100.0))
        base_row = {
            "ticker": "TEST3",
            "trade_date": f"2026-01-{index + 1:02d}",
            "open_price": close,
            "close_price": close,
            "ema_9_close": 100.0,
            "ema_21_close": 100.0,
            "wma_50_close": 100.0,
            "wma_200_close": 100.0,
        }
        base_row.update(row)
        base_row.setdefault("high_price", max(float(base_row["open_price"]), float(base_row["close_price"])) + 1)
        base_row.setdefault("low_price", min(float(base_row["open_price"]), float(base_row["close_price"])) - 1)
        base_rows.append(base_row)
    return pd.DataFrame(base_rows)


def config(
    initial_capital: float = 1_000.0,
    allocation_fraction: float = 1.0,
    rate: float = 0.0,
    fixed: float = 0.0,
    idle_cash_annual_rate: float = 0.0,
) -> BacktestConfig:
    """Build a concise account configuration for simulation tests."""

    return BacktestConfig(
        initial_capital,
        allocation_fraction,
        CommissionModel(rate, fixed),
        idle_cash_annual_rate,
    )


def scripted(entry_indices: set[int], exit_indices: set[int], exit_rules: tuple[object, ...] = ()) -> ScriptedStrategy:
    """Build a scripted strategy with a sufficiently distant fixed stop."""

    return ScriptedStrategy(entry_indices, exit_indices, stop_loss=PercentStopLoss(0.5), exit_rules=exit_rules)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda frame: frame.drop(columns=["close_price"]), "missing required columns"),
        (lambda frame: frame.assign(open_price=0), "non-positive OHLC"),
        (lambda frame: pd.concat([frame, frame.iloc[[0]]], ignore_index=True), "sorted by trade_date"),
        (lambda frame: frame.iloc[::-1].reset_index(drop=True), "sorted by trade_date"),
        (lambda frame: frame.assign(ticker=["TEST3", "OTHER3"]), "exactly one ticker"),
    ],
)
def test_market_data_validation_rejects_invalid_input(mutate: object, message: str) -> None:
    frame = bars({}, {})
    with pytest.raises(ValueError, match=message):
        normalize_market_data(mutate(frame))  # type: ignore[operator]


def test_market_data_validation_rejects_duplicate_dates_and_nonleading_indicator_nulls() -> None:
    duplicate = bars({}, {})
    duplicate.loc[1, "trade_date"] = duplicate.loc[0, "trade_date"]
    with pytest.raises(ValueError, match="duplicate"):
        normalize_market_data(duplicate)

    warmup_gap = bars({}, {}, {})
    warmup_gap.loc[0, "ema_9_close"] = math.nan
    warmup_gap.loc[2, "ema_9_close"] = math.nan
    with pytest.raises(ValueError, match="non-leading null"):
        normalize_market_data(warmup_gap)


def test_strategy_entry_and_indicator_exit_conditions() -> None:
    crossover = bars(
        {"ema_9_close": 9, "ema_21_close": 10},
        {"ema_9_close": 11, "ema_21_close": 10, "wma_50_close": 12, "wma_200_close": 10},
        {"ema_9_close": 9, "ema_21_close": 10, "wma_50_close": 9, "wma_200_close": 10},
    )
    rules = (PercentStopLoss(0.1), ())
    ema = Ema921CrossoverStrategy(*rules)
    filtered = Ema921CrossoverWithWmaRegimeStrategy(*rules)
    assert ema.entry_signal(crossover, 1)
    assert ema.indicator_exit_signal(crossover, 2)
    assert filtered.entry_signal(crossover, 1)
    assert filtered.indicator_exit_signal(crossover, 2)

    wma = Wma50200CrossoverStrategy(*rules)
    assert wma.entry_signal(bars({"wma_50_close": 9, "wma_200_close": 10}, {"wma_50_close": 11, "wma_200_close": 10}), 1)
    assert wma.indicator_exit_signal(bars({"wma_50_close": 11, "wma_200_close": 10}, {"wma_50_close": 9, "wma_200_close": 10}), 1)

    aligned = TrendAlignmentStrategy(*rules)
    alignment_history = bars(
        {"close_price": 9, "ema_9_close": 8, "ema_21_close": 10, "wma_50_close": 7, "wma_200_close": 6},
        {"close_price": 14, "ema_9_close": 13, "ema_21_close": 12, "wma_50_close": 11, "wma_200_close": 10},
    )
    assert aligned.entry_signal(alignment_history, 1)
    assert aligned.indicator_exit_signal(bars({"close_price": 9, "ema_21_close": 10}, {}), 0)

    pullback = TrendPullbackToEma21Strategy(*rules)
    pullback_history = bars(
        {"close_price": 9, "ema_21_close": 10, "wma_50_close": 10, "wma_200_close": 9},
        {"close_price": 11, "ema_21_close": 10, "wma_50_close": 11, "wma_200_close": 9},
    )
    assert pullback.entry_signal(pullback_history, 1)
    assert pullback.indicator_exit_signal(bars({"close_price": 9, "wma_50_close": 10, "wma_200_close": 9}, {}), 0)

    reversion = MeanReversionToEma21Strategy(*rules)
    reversion_history = bars(
        {"close_price": 9, "ema_9_close": 10, "ema_21_close": 12, "wma_50_close": 11, "wma_200_close": 10},
        {"close_price": 11, "ema_9_close": 10, "ema_21_close": 12, "wma_50_close": 11, "wma_200_close": 10},
    )
    assert reversion.entry_signal(reversion_history, 1)
    assert reversion.indicator_exit_signal(bars({"close_price": 12, "ema_21_close": 12, "wma_50_close": 10}, {}), 0)


def test_signal_orders_fill_at_the_following_open() -> None:
    result = scripted({1}, {2}).backtest(bars({}, {}, {"open_price": 102}, {"open_price": 97}), config())
    trade = result.trades[0]
    assert (trade.entry_index, trade.entry_price, trade.exit_index, trade.exit_price) == (2, 102, 3, 97)
    assert trade.exit_reason == "indicator exit"


def test_stop_target_gaps_and_collision_use_documented_prices() -> None:
    target = scripted({0}, set(), (ProfitTarget(0.1),)).backtest(
        bars(
            {},
            {"open_price": 100, "high_price": 101, "low_price": 99, "close_price": 100},
            {"open_price": 115, "high_price": 116, "low_price": 114, "close_price": 115},
        ),
        config(),
    )
    assert target.trades[0].exit_price == 115

    stop = scripted({0}, set()).backtest(
        bars(
            {},
            {"open_price": 100, "high_price": 101, "low_price": 99, "close_price": 100},
            {"open_price": 45, "high_price": 46, "low_price": 44, "close_price": 45},
        ),
        config(),
    )
    assert stop.trades[0].exit_price == 45

    collision = scripted({0}, set(), (ProfitTarget(0.1),)).backtest(
        bars(
            {},
            {"open_price": 100, "high_price": 101, "low_price": 99, "close_price": 100},
            {"open_price": 100, "high_price": 115, "low_price": 45, "close_price": 100},
        ),
        config(),
    )
    assert collision.trades[0].exit_reason == "stop loss"
    assert collision.trades[0].exit_price == 50


def test_risk_reward_target_uses_initial_stop_distance() -> None:
    result = scripted({0}, set(), (RiskRewardTarget(2),)).backtest(
        bars(
            {},
            {"open_price": 100, "high_price": 101, "low_price": 99, "close_price": 100},
            {"open_price": 200, "high_price": 205, "low_price": 199, "close_price": 200},
        ),
        config(),
    )
    trade = result.trades[0]
    assert trade.profit_target_price == 200
    assert trade.exit_price == 200
    assert trade.exit_reason == "profit target"


def test_moving_average_stop_uses_the_signal_bar_and_calculates_a_two_r_target() -> None:
    strategy = ScriptedStrategy(
        {0},
        set(),
        stop_loss=MovingAverageSupportStopLoss("ema_21_close", 0.01),
        exit_rules=(RiskRewardTarget(2),),
    )
    result = strategy.backtest(
        bars(
            {"ema_21_close": 90},
            {"open_price": 100},
            {"open_price": 100, "high_price": 122, "low_price": 99, "close_price": 100},
        ),
        config(),
    )

    trade = result.trades[0]
    assert trade.stop_loss_price == pytest.approx(89.1)
    assert trade.stop_reference_name == "EMA 21"
    assert trade.stop_reference_price == 90
    assert trade.stop_buffer_fraction == 0.01
    assert trade.profit_target_price == pytest.approx(121.8)
    assert trade.exit_price == pytest.approx(121.8)


def test_moving_average_stop_skips_an_entry_that_opens_below_its_stop() -> None:
    strategy = ScriptedStrategy(
        {0},
        set(),
        stop_loss=MovingAverageSupportStopLoss("ema_21_close", 0.01),
        exit_rules=(),
    )

    result = strategy.backtest(bars({"ema_21_close": 100}, {"open_price": 98}), config())

    assert result.trades == ()


@pytest.mark.parametrize(
    ("indicator_column", "buffer_fraction", "message"),
    [
        ("close_price", 0.01, "indicator_column"),
        ("ema_21_close", 0, "buffer_fraction"),
        ("ema_21_close", 1, "buffer_fraction"),
    ],
)
def test_moving_average_stop_rejects_invalid_configuration(
    indicator_column: str,
    buffer_fraction: float,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        MovingAverageSupportStopLoss(indicator_column, buffer_fraction)


@pytest.mark.parametrize("support_price", [math.nan, 0, -1])
def test_moving_average_stop_rejects_an_invalid_signal_value(support_price: float) -> None:
    stop_loss = MovingAverageSupportStopLoss("ema_21_close", 0.01)

    with pytest.raises(ValueError, match="invalid ema_21_close"):
        stop_loss.initial_stop(100, pd.Series({"ema_21_close": support_price}))


def test_moving_average_stop_rejects_a_signal_without_its_support_indicator() -> None:
    stop_loss = MovingAverageSupportStopLoss("ema_21_close", 0.01)

    with pytest.raises(ValueError, match="missing ema_21_close"):
        stop_loss.initial_stop(100, pd.Series(dtype=float))


def test_trailing_stop_uses_prior_completed_bar_high() -> None:
    result = scripted({0}, set(), (TrailingStop(0.1),)).backtest(
        bars(
            {},
            {"open_price": 100, "high_price": 120, "low_price": 95, "close_price": 110},
            {"open_price": 108, "high_price": 109, "low_price": 107, "close_price": 108},
        ),
        config(),
    )
    trade = result.trades[0]
    assert trade.exit_index == 2
    assert trade.exit_price == 108
    assert trade.exit_reason == "trailing stop"


def test_time_limit_and_same_session_exit_do_not_overlap_positions() -> None:
    result = scripted({0, 2}, set(), (TimeLimit(1),)).backtest(bars({}, {}, {}, {}, {}), config())
    assert len(result.trades) == 1
    assert result.trades[0].exit_reason == "time limit"
    assert (result.trades[0].entry_index, result.trades[0].exit_index) == (1, 2)


@pytest.mark.parametrize("idle_cash_annual_rate", [math.nan, math.inf, -0.01])
def test_backtest_config_rejects_invalid_idle_cash_rates(idle_cash_annual_rate: float) -> None:
    with pytest.raises(ValueError, match="idle_cash_annual_rate"):
        config(idle_cash_annual_rate=idle_cash_annual_rate)


def test_idle_cash_compounds_over_252_flat_sessions() -> None:
    history = bars(*({} for _ in range(252)))
    history["trade_date"] = pd.date_range("2026-01-01", periods=252, freq="B")

    result = scripted(set(), set()).backtest(history, config(idle_cash_annual_rate=0.10))

    assert result.realized_ending_capital == pytest.approx(1_100.0)


def test_idle_cash_accrues_only_when_the_strategy_finishes_flat() -> None:
    daily_growth_factor = 1.01
    annual_rate = daily_growth_factor**252 - 1
    result = scripted({0}, {1}).backtest(
        bars({}, {}, {}, {}),
        config(idle_cash_annual_rate=annual_rate),
    )

    assert result.realized_ending_capital == pytest.approx(1_000 * daily_growth_factor**3)


def test_sizing_compounding_commissions_and_open_trade_exclusion() -> None:
    result = scripted({0, 3}, {1}).backtest(
        bars(
            {},
            {"open_price": 100},
            {"open_price": 110},
            {"open_price": 100},
            {"open_price": 120},
        ),
        config(initial_capital=1_000, allocation_fraction=0.5, rate=0.01, fixed=1),
    )
    first, open_trade = result.trades
    assert first.shares == 4
    assert first.net_pnl == pytest.approx(29.6)
    assert result.realized_ending_capital == pytest.approx(1_029.6)
    assert open_trade.is_closed is False
    assert open_trade.net_return_pct is None
    assert open_trade.holding_sessions is None
    assert open_trade.is_profitable is None
    assert result.win_count == 1
    assert result.loss_count == 0
    assert result.win_rate == 1
    assert result.realized_return_pct == pytest.approx(2.96)


def test_whole_share_sizing_uses_realized_capital_after_a_closed_trade() -> None:
    result = scripted({0, 3}, {1, 4}).backtest(
        bars(
            {},
            {"open_price": 100},
            {"open_price": 110},
            {},
            {"open_price": 125.5},
            {"open_price": 125.5},
        ),
        config(initial_capital=1_000, allocation_fraction=0.5, rate=0.01, fixed=1),
    )
    assert [trade.shares for trade in result.closed_trades] == [4, 4]


def test_plot_returns_figure_for_closed_and_active_positions() -> None:
    plotly = pytest.importorskip("plotly.graph_objects")
    closed = scripted({0}, {1}).backtest(bars({}, {}, {}), config()).trades[0]
    active = scripted({0}, set()).backtest(bars({}, {}, {}), config()).trades[0]
    assert isinstance(closed.plot(), plotly.Figure)
    assert isinstance(active.plot(), plotly.Figure)


def test_plot_includes_requested_context_before_entry_and_after_exit() -> None:
    pytest.importorskip("plotly.graph_objects")
    trade = scripted({1}, {2}).backtest(bars({}, {}, {}, {}, {}), config()).trades[0]

    figure = trade.plot(context_bars=1)

    assert len(figure.data[0].x) == 4
    with pytest.raises(ValueError, match="non-negative integer"):
        trade.plot(context_bars=-1)
