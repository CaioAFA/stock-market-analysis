"""Reusable, end-of-day swing-strategy backtesting tools."""

from .models import BacktestConfig, BacktestResult, CommissionModel, SimulatedTrade
from .rules import (
    ExitRule,
    InitialStop,
    MovingAverageSupportStopLoss,
    PercentStopLoss,
    ProfitTarget,
    RiskRewardTarget,
    StopLossRule,
    TimeLimit,
    TrailingStop,
)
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
    "InitialStop",
    "MeanReversionToEma21Strategy",
    "MovingAverageSupportStopLoss",
    "PercentStopLoss",
    "ProfitTarget",
    "RiskRewardTarget",
    "SimulatedTrade",
    "StopLossRule",
    "Strategy",
    "TimeLimit",
    "TrailingStop",
    "TrendAlignmentStrategy",
    "TrendPullbackToEma21Strategy",
    "Wma50200CrossoverStrategy",
]
