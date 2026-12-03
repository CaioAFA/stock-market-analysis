"""Reusable, end-of-day swing-strategy backtesting tools."""

from .models import BacktestConfig, BacktestResult, CommissionModel, SimulatedTrade
from .rules import ExitRule, PercentStopLoss, ProfitTarget, StopLossRule, TimeLimit, TrailingStop
from .strategies import (
    Ema921CrossoverStrategy,
    Ema921CrossoverWithWmaRegimeStrategy,
    MeanReversionToEma21Strategy,
    Strategy,
    TrendAlignmentStrategy,
    TrendPullbackToEma21Strategy,
    Wma50200CrossoverStrategy,
)

__all__ = [
    "BacktestConfig",
    "BacktestResult",
    "CommissionModel",
    "Ema921CrossoverStrategy",
    "Ema921CrossoverWithWmaRegimeStrategy",
    "ExitRule",
    "MeanReversionToEma21Strategy",
    "PercentStopLoss",
    "ProfitTarget",
    "SimulatedTrade",
    "StopLossRule",
    "Strategy",
    "TimeLimit",
    "TrailingStop",
    "TrendAlignmentStrategy",
    "TrendPullbackToEma21Strategy",
    "Wma50200CrossoverStrategy",
]
