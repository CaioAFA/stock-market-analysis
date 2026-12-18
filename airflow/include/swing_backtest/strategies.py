"""Concrete long-only moving-average strategy signal definitions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

import pandas as pd

from .rules import ExitRule, StopLossRule

if TYPE_CHECKING:
    from .models import BacktestConfig, BacktestResult


class Strategy(ABC):
    """A close-evaluated long-only strategy with explicit risk rules."""

    name: str

    def __init__(self, stop_loss: StopLossRule, exit_rules: tuple[ExitRule, ...]) -> None:
        """Create a strategy with its mandatory stop and selected exits."""

        if not isinstance(stop_loss, StopLossRule):
            raise TypeError("stop_loss must implement StopLossRule.")

        if not isinstance(exit_rules, tuple) or not all(isinstance(rule, ExitRule) for rule in exit_rules):
            raise TypeError("exit_rules must be a tuple of ExitRule instances.")

        self.stop_loss = stop_loss
        self.exit_rules = exit_rules


    def backtest(self, market_data: pd.DataFrame, config: "BacktestConfig") -> "BacktestResult":
        """Run this strategy against one ticker's daily market data."""

        from .engine import run_backtest

        return run_backtest(self, market_data, config)


    @abstractmethod
    def entry_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Return whether the close of ``index`` creates an entry order."""


    @abstractmethod
    def indicator_exit_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Return whether the close of ``index`` creates an indicator exit order."""


def _has_values(*values: object) -> bool:
    """Return whether every requested price or indicator is present."""

    return all(not pd.isna(value) for value in values)


def _crossed_above(history: pd.DataFrame, index: int, fast: str, slow: str) -> bool:
    """Return whether ``fast`` crossed from at-or-below to above ``slow``."""

    if index < 1:
        return False

    current = history.iloc[index]
    prior = history.iloc[index - 1]
    values = (current[fast], current[slow], prior[fast], prior[slow])
    return _has_values(*values) and prior[fast] <= prior[slow] and current[fast] > current[slow]


def _crossed_below(history: pd.DataFrame, index: int, fast: str, slow: str) -> bool:
    """Return whether ``fast`` crossed from at-or-above to below ``slow``."""

    if index < 1:
        return False

    current = history.iloc[index]
    prior = history.iloc[index - 1]
    values = (current[fast], current[slow], prior[fast], prior[slow])
    return _has_values(*values) and prior[fast] >= prior[slow] and current[fast] < current[slow]


class Ema921CrossoverStrategy(Strategy):
    """Trade EMA 9/21 bullish and bearish crossovers."""

    name = "EMA 9/21 crossover"

    def entry_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Enter when EMA 9 crosses above EMA 21."""

        return _crossed_above(history, index, "ema_9_close", "ema_21_close")


    def indicator_exit_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Exit when EMA 9 crosses below EMA 21."""

        return _crossed_below(history, index, "ema_9_close", "ema_21_close")


class Ema921CrossoverWithWmaRegimeStrategy(Ema921CrossoverStrategy):
    """Trade EMA crossovers only while WMA 50 is above WMA 200."""

    name = "EMA 9/21 crossover with WMA regime"

    def entry_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Enter on an EMA crossover in a bullish WMA regime."""

        current = history.iloc[index]
        return (
            _has_values(current["wma_50_close"], current["wma_200_close"])
            and current["wma_50_close"] > current["wma_200_close"]
            and super().entry_signal(history, index)
        )


    def indicator_exit_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Exit on a bearish EMA crossover or bearish WMA regime."""

        current = history.iloc[index]
        if not _has_values(current["wma_50_close"], current["wma_200_close"]):
            return False

        return (
            super().indicator_exit_signal(history, index)
            or current["wma_50_close"] < current["wma_200_close"]
        )


class Wma50200CrossoverStrategy(Strategy):
    """Trade WMA 50/200 regime crossovers."""

    name = "WMA 50/200 regime crossover"

    def entry_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Enter when WMA 50 crosses above WMA 200."""

        return _crossed_above(history, index, "wma_50_close", "wma_200_close")


    def indicator_exit_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Exit when WMA 50 crosses below WMA 200."""

        return _crossed_below(history, index, "wma_50_close", "wma_200_close")


class TrendAlignmentStrategy(Strategy):
    """Trade a newly established bullish moving-average alignment."""

    name = "Trend alignment"

    def entry_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Enter when close and all moving averages first become aligned."""

        current = history.iloc[index]
        values = (
            current["ema_9_close"],
            current["ema_21_close"],
            current["wma_50_close"],
            current["wma_200_close"],
        )
        if not _has_values(*values):
            return False

        aligned = (
            current["close_price"]
            > current["ema_9_close"]
            > current["ema_21_close"]
            > current["wma_50_close"]
            > current["wma_200_close"]
        )
        if not aligned or index == 0:
            return aligned

        prior = history.iloc[index - 1]
        prior_values = (
            prior["ema_9_close"],
            prior["ema_21_close"],
            prior["wma_50_close"],
            prior["wma_200_close"],
        )
        if not _has_values(*prior_values):
            return True

        prior_aligned = (
            prior["close_price"]
            > prior["ema_9_close"]
            > prior["ema_21_close"]
            > prior["wma_50_close"]
            > prior["wma_200_close"]
        )
        return not prior_aligned


    def indicator_exit_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Exit when close loses EMA 21 or WMA 50 loses WMA 200."""

        current = history.iloc[index]
        if not _has_values(current["ema_21_close"], current["wma_50_close"], current["wma_200_close"]):
            return False

        return (
            current["close_price"] < current["ema_21_close"]
            or current["wma_50_close"] < current["wma_200_close"]
        )


class TrendPullbackToEma21Strategy(Strategy):
    """Trade EMA 21 recoveries while the long-term trend is positive."""

    name = "Trend pullback to EMA 21"

    def entry_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Enter on a close recovery above EMA 21 in a rising WMA regime."""

        if index < 1:
            return False

        current = history.iloc[index]
        prior = history.iloc[index - 1]
        values = (
            current["ema_21_close"],
            current["wma_50_close"],
            current["wma_200_close"],
            prior["ema_21_close"],
            prior["wma_50_close"],
        )
        if not _has_values(*values):
            return False

        return (
            current["wma_50_close"] > current["wma_200_close"]
            and current["wma_50_close"] > prior["wma_50_close"]
            and prior["close_price"] <= prior["ema_21_close"]
            and current["close_price"] > current["ema_21_close"]
        )


    def indicator_exit_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Exit when close falls below WMA 50 or the regime turns bearish."""

        current = history.iloc[index]
        if not _has_values(current["wma_50_close"], current["wma_200_close"]):
            return False

        return (
            current["close_price"] < current["wma_50_close"]
            or current["wma_50_close"] < current["wma_200_close"]
        )


class MeanReversionToEma21Strategy(Strategy):
    """Trade rebounds to EMA 21 while the WMA regime remains bullish."""

    name = "Mean reversion to EMA 21"

    def entry_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Enter on an EMA 9 rebound that remains below EMA 21."""

        if index < 1:
            return False

        current = history.iloc[index]
        prior = history.iloc[index - 1]
        values = (
            current["ema_9_close"],
            current["ema_21_close"],
            current["wma_50_close"],
            current["wma_200_close"],
            prior["ema_9_close"],
        )
        if not _has_values(*values):
            return False

        return (
            current["wma_50_close"] > current["wma_200_close"]
            and prior["close_price"] < prior["ema_9_close"]
            and current["close_price"] > current["ema_9_close"]
            and current["close_price"] < current["ema_21_close"]
        )


    def indicator_exit_signal(self, history: pd.DataFrame, index: int) -> bool:
        """Exit when close reaches EMA 21 or falls below WMA 50."""

        current = history.iloc[index]
        if not _has_values(current["ema_21_close"], current["wma_50_close"]):
            return False

        return (
            current["close_price"] >= current["ema_21_close"]
            or current["close_price"] < current["wma_50_close"]
        )
