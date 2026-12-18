"""Deterministic order execution for close-signalled swing strategies."""

from __future__ import annotations

from dataclasses import replace
from math import floor
from typing import TYPE_CHECKING

import pandas as pd

from .data import normalize_market_data
from .models import BacktestConfig, BacktestResult, SimulatedTrade
from .rules import ProfitTarget, RiskRewardTarget, TimeLimit, TrailingStop

if TYPE_CHECKING:
    from .strategies import Strategy


def run_backtest(
    strategy: "Strategy", market_data: pd.DataFrame, config: BacktestConfig
) -> BacktestResult:
    """Run one strategy with close signals and deterministic next-open execution."""

    history = normalize_market_data(market_data)
    
    profit_target, trailing_stop, time_limit = _resolve_exit_rules(strategy)
    
    realized_capital = config.initial_capital
    idle_cash_daily_growth_factor = config.idle_cash_daily_growth_factor
    
    closed_trades: list[SimulatedTrade] = []

    position: SimulatedTrade | None = None
    pending_entry_signal_index: int | None = None
    pending_exit: tuple[int, str] | None = None

    for index in range(len(history)):
        exited_this_session = False
        attempted_entry_this_session = False

        if pending_entry_signal_index is not None:
            position = _open_position(
                strategy,
                history,
                pending_entry_signal_index,
                index,
                realized_capital,
                config,
                profit_target,
                trailing_stop,
            )
            pending_entry_signal_index = None
            attempted_entry_this_session = True

        if pending_exit is not None and position is not None:
            signal_index, exit_reason = pending_exit
            position = _close_position(
                position,
                index,
                float(history.iloc[index]["open_price"]),
                signal_index,
                exit_reason,
                config,
            )
            closed_trades.append(position)
            realized_capital += _required_net_pnl(position)
            position = None
            pending_exit = None
            exited_this_session = True

        if position is not None and index > position.entry_index:
            risk_exit = _risk_exit_for_bar(position, history, index)
            if risk_exit is not None:
                exit_price, exit_reason = risk_exit
                position = _close_position(position, index, exit_price, None, exit_reason, config)
                closed_trades.append(position)
                realized_capital += _required_net_pnl(position)
                position = None
                exited_this_session = True

        if position is not None:
            pending_exit = _close_signal_for_position(strategy, position, history, index, time_limit)

        if (
            position is None
            and not exited_this_session
            and not attempted_entry_this_session
            and pending_entry_signal_index is None
            and index + 1 < len(history)
            and strategy.entry_signal(history, index)
        ):
            pending_entry_signal_index = index

        if position is None:
            realized_capital *= idle_cash_daily_growth_factor

    trades = tuple(closed_trades + ([position] if position is not None else []))
    return BacktestResult(
        trades=trades,
        realized_ending_capital=realized_capital,
        initial_capital=config.initial_capital,
    )



def _resolve_exit_rules(

    strategy: "Strategy",
) -> tuple[ProfitTarget | RiskRewardTarget | None, TrailingStop | None, TimeLimit | None]:

    """Return one configured instance of each supported optional exit rule."""

    target_rules = [
        rule for rule in strategy.exit_rules if isinstance(rule, (ProfitTarget, RiskRewardTarget))
    ]
    trailing_stops = [rule for rule in strategy.exit_rules if isinstance(rule, TrailingStop)]
    time_limits = [rule for rule in strategy.exit_rules if isinstance(rule, TimeLimit)]

    if len(target_rules) > 1 or len(trailing_stops) > 1 or len(time_limits) > 1:
        raise ValueError("A strategy can contain at most one profit target, trailing stop, and time limit.")

    if any(
        type(rule) not in (ProfitTarget, RiskRewardTarget, TrailingStop, TimeLimit)
        for rule in strategy.exit_rules
    ):
        raise TypeError("Unsupported exit rule.")

    return (
        target_rules[0] if target_rules else None,
        trailing_stops[0] if trailing_stops else None,
        time_limits[0] if time_limits else None,
    )


def _open_position(
    strategy: "Strategy",
    history: pd.DataFrame,
    signal_index: int,
    entry_index: int,
    realized_capital: float,
    config: BacktestConfig,
    profit_target: ProfitTarget | RiskRewardTarget | None,
    trailing_stop: TrailingStop | None,
) -> SimulatedTrade | None:
    """Create a whole-share position at an entry session's open, when affordable."""

    entry_price = float(history.iloc[entry_index]["open_price"])
    initial_stop = strategy.stop_loss.initial_stop(entry_price, history.iloc[signal_index])
    if entry_price <= initial_stop.price:
        return None

    budget = realized_capital * config.allocation_fraction
    unit_cost = entry_price * (1 + config.commission.rate_per_side)
    shares = floor((budget - config.commission.fixed_fee_per_side) / unit_cost)
    if shares < 1:
        return None

    entry_commission = config.commission.charge(shares * entry_price)
    profit_target_price = None

    if isinstance(profit_target, ProfitTarget):
        profit_target_price = profit_target.target_price(entry_price)

    elif isinstance(profit_target, RiskRewardTarget):
        profit_target_price = profit_target.target_price(entry_price, initial_stop.price)

    return SimulatedTrade(
        strategy_name=strategy.name,
        market_data=history,
        entry_signal_index=signal_index,
        entry_index=entry_index,
        entry_price=entry_price,
        shares=shares,
        entry_commission=entry_commission,
        stop_loss_price=initial_stop.price,
        stop_reference_name=initial_stop.reference_name,
        stop_reference_price=initial_stop.reference_price,
        stop_buffer_fraction=initial_stop.buffer_fraction,
        profit_target_price=profit_target_price,
        trailing_stop_fraction=trailing_stop.trail_fraction if trailing_stop else None,
    )


def _close_signal_for_position(
    strategy: "Strategy",
    position: SimulatedTrade,
    history: pd.DataFrame,
    index: int,
    time_limit: TimeLimit | None,
) -> tuple[int, str] | None:
    """Return a next-open exit order triggered by this bar's close, if any."""

    if index + 1 >= len(history):
        return None
    
    if time_limit is not None and index - position.entry_index >= time_limit.max_holding_sessions - 1:
        return index, "time limit"

    if strategy.indicator_exit_signal(history, index):
        return index, "indicator exit"

    return None


def _risk_exit_for_bar(
    position: SimulatedTrade,
    history: pd.DataFrame,
    index: int,
) -> tuple[float, str] | None:
    """Return an intraday stop or target fill, using the conservative collision rule."""

    bar = history.iloc[index]
    stop_price, stop_reason = _active_stop(position, history, index)
    target_price = position.profit_target_price
    stop_touched = float(bar["low_price"]) <= stop_price
    target_touched = target_price is not None and float(bar["high_price"]) >= target_price

    if stop_touched:
        fill_price = float(bar["open_price"]) if float(bar["open_price"]) <= stop_price else stop_price
        return fill_price, stop_reason

    if target_touched and target_price is not None:
        fill_price = float(bar["open_price"]) if float(bar["open_price"]) >= target_price else target_price
        return fill_price, "profit target"

    return None


def _active_stop(position: SimulatedTrade, history: pd.DataFrame, index: int) -> tuple[float, str]:
    """Return the highest active stop, using only highs from previous completed bars."""

    fixed_stop = position.stop_loss_price
    if position.trailing_stop_fraction is None:
        return fixed_stop, "stop loss"

    highest_prior_high = float(history.iloc[position.entry_index:index]["high_price"].max())
    trailing_stop = highest_prior_high * (1 - position.trailing_stop_fraction)
    if trailing_stop > fixed_stop:
        return trailing_stop, "trailing stop"

    return fixed_stop, "stop loss"


def _close_position(
    position: SimulatedTrade,
    exit_index: int,
    exit_price: float,
    exit_signal_index: int | None,
    exit_reason: str,
    config: BacktestConfig,
) -> SimulatedTrade:
    """Return a closed copy of a position with exit-side commission included."""

    exit_commission = config.commission.charge(position.shares * exit_price)
    return replace(
        position,
        exit_signal_index=exit_signal_index,
        exit_index=exit_index,
        exit_price=exit_price,
        exit_reason=exit_reason,
        exit_commission=exit_commission,
    )


def _required_net_pnl(position: SimulatedTrade) -> float:
    """Return a closed position's net P/L with an explicit invariant check."""

    if position.net_pnl is None:
        raise RuntimeError("A closed position is missing a net P/L.")

    return position.net_pnl
