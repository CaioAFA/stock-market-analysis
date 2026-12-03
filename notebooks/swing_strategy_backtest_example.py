"""Thin reporting example for the reusable :mod:`swing_backtest` package."""

from __future__ import annotations

from pathlib import Path
import sys

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from swing_backtest import (
    BacktestConfig,
    CommissionModel,
    Ema921CrossoverStrategy,
    Ema921CrossoverWithWmaRegimeStrategy,
    MeanReversionToEma21Strategy,
    PercentStopLoss,
    ProfitTarget,
    Strategy,
    TimeLimit,
    TrailingStop,
    TrendAlignmentStrategy,
    TrendPullbackToEma21Strategy,
    Wma50200CrossoverStrategy,
)


INPUT_PATH = Path("/home/caio/Downloads/itub4_sant3_price_technical_indicators_2026-11-30-2304.csv")
CONFIG = BacktestConfig(
    initial_capital=10_000,
    allocation_fraction=1.0,
    commission=CommissionModel(rate_per_side=0.0005, fixed_fee_per_side=0.0),
)


def read_gold_export(path: Path) -> pd.DataFrame:
    """Read a Gold-model CSV export and normalize its headers for the package."""

    market_data = pd.read_csv(path)
    market_data.columns = market_data.columns.str.strip().str.lower()
    return market_data


def configured_strategies() -> tuple[Strategy, ...]:
    """Return the six strategies with explicitly chosen research risk assumptions."""

    stop_loss = PercentStopLoss(0.08)
    exit_rules = (ProfitTarget(0.15), TrailingStop(0.10), TimeLimit(20))
    return (
        Ema921CrossoverStrategy(stop_loss, exit_rules),
        Ema921CrossoverWithWmaRegimeStrategy(stop_loss, exit_rules),
        Wma50200CrossoverStrategy(stop_loss, exit_rules),
        TrendAlignmentStrategy(stop_loss, exit_rules),
        TrendPullbackToEma21Strategy(stop_loss, exit_rules),
        MeanReversionToEma21Strategy(stop_loss, exit_rules),
    )


def report_ticker(market_data: pd.DataFrame) -> pd.DataFrame:
    """Return closed-trade summary rows for one normalized ticker frame."""

    rows: list[dict[str, object]] = []
    for strategy in configured_strategies():
        result = strategy.backtest(market_data, CONFIG)
        rows.append(
            {
                "strategy": strategy.name,
                "closed_trades": len(result.closed_trades),
                "wins": result.win_count,
                "losses": result.loss_count,
                "win_rate": result.win_rate,
                "realized_ending_capital": result.realized_ending_capital,
                "realized_return_pct": result.realized_return_pct,
            }
        )
    return pd.DataFrame(rows).sort_values("realized_return_pct", ascending=False)


if __name__ == "__main__":
    source = read_gold_export(INPUT_PATH)
    for ticker, ticker_data in source.groupby("ticker", sort=True):
        print(f"\n{ticker}")
        print(report_ticker(ticker_data).to_string(index=False))
