"""Detect and persist close-time swing entry candidates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
import logging
from typing import Any, Callable, Iterable

import pandas as pd

from include.config import SNOWFLAKE_DATABASE

from .data import normalize_market_data
from .rules import MovingAverageSupportStopLoss, RiskRewardTarget, TimeLimit, TrailingStop
from .strategies import Ema921CrossoverStrategy, Ema921CrossoverWithWmaRegimeStrategy, MeanReversionToEma21Strategy, Strategy, TrendAlignmentStrategy, TrendPullbackToEma21Strategy, Wma50200CrossoverStrategy
from .strategy_history import STRATEGY_HISTORY_TABLE, SelectedStrategy

SIGNAL_TABLE = f"{SNOWFLAKE_DATABASE}.GOLD.SWING_TRADE_SIGNAL"
SIGNAL_RUN_TABLE = f"{SNOWFLAKE_DATABASE}.GOLD.SWING_TRADE_SIGNAL_RUN"
GOLD_INDICATOR_RELATION = f"{SNOWFLAKE_DATABASE}.GOLD.FCT_PRICE_TECHNICAL_INDICATOR"
MARKET_COLUMNS = ("ticker", "trade_date", "open_price", "high_price", "low_price", "close_price", "ema_9_close", "ema_21_close", "wma_50_close", "wma_200_close")
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class CurrentSelection:
    ticker: str
    strategy: SelectedStrategy
    parameters: dict[str, object]


@dataclass(frozen=True)
class TradeSignal:
    ticker: str
    strategy: SelectedStrategy
    parameters: dict[str, object]
    signal_date: date
    signal_close_price: float
    initial_stop_price: float
    stop_reference_name: str
    stop_reference_price: float


@dataclass(frozen=True)
class TradeSignalReport:
    """Signals and deliberately skipped ticker evaluations for one date."""

    signals: tuple[TradeSignal, ...]
    skipped_tickers: tuple[str, ...]


def read_current_selections(connect: Callable[[], Any]) -> tuple[CurrentSelection, ...]:
    """Read and validate one current best strategy for every ticker."""
    connection = connect()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute(f"SELECT ticker, strategy, TO_JSON(parameters) FROM {STRATEGY_HISTORY_TABLE} WHERE is_latest")
            rows = cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()
    selections = tuple(_selection_from_row(row) for row in rows)
    if len({selection.ticker for selection in selections}) != len(selections):
        raise ValueError("Strategy history has multiple current rows for a ticker")
    if not selections:
        raise ValueError("Strategy history has no current selections")
    return selections


def read_market_data(selections: Iterable[CurrentSelection], trade_date: date, connect: Callable[[], Any]) -> pd.DataFrame:
    """Read each selected ticker's indicator history through the signal day."""
    tickers = tuple(selection.ticker for selection in selections)
    placeholders = ", ".join("%s" for _ in tickers)
    connection = connect()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute(
                f"SELECT {', '.join(MARKET_COLUMNS)} FROM {GOLD_INDICATOR_RELATION} WHERE ticker IN ({placeholders}) AND trade_date > DATEADD(year, -3, %s::date) AND trade_date <= %s::date ORDER BY ticker, trade_date",
                (*tickers, trade_date, trade_date),
            )
            rows = cursor.fetchall()
            columns = [column[0].lower() for column in cursor.description]
        finally:
            cursor.close()
    finally:
        connection.close()
    frame = pd.DataFrame(rows, columns=columns)
    if frame.empty:
        raise ValueError(f"Gold indicator data is missing through {trade_date}")
    return frame


def detect_trade_signals(selections: Iterable[CurrentSelection], market_data: pd.DataFrame, trade_date: date) -> TradeSignalReport:
    """Return candidate entries formed at the requested session close."""
    market_data = market_data.copy()
    market_data["trade_date"] = pd.to_datetime(market_data["trade_date"], errors="raise")
    selection_by_ticker = {selection.ticker: selection for selection in selections}
    requested_rows = market_data.loc[market_data["trade_date"] == pd.Timestamp(trade_date)]
    if requested_rows.empty:
        raise ValueError(f"Gold indicator data is missing for {trade_date}")
    signals: list[TradeSignal] = []
    skipped: list[str] = []
    for ticker, selection in selection_by_ticker.items():
        ticker_data = market_data.loc[market_data["ticker"] == ticker]
        if ticker_data.empty:
            skipped.append(ticker)
            LOGGER.warning("Skipping %s: indicator history is unavailable", ticker)
            continue
        history = normalize_market_data(ticker_data)
        matching = history.index[history["trade_date"] == pd.Timestamp(trade_date)]
        if len(matching) != 1:
            skipped.append(ticker)
            LOGGER.warning("Skipping %s: indicator data is unavailable on %s", ticker, trade_date)
            continue
        index = int(matching[0])
        strategy = strategy_from_selection(selection)
        required_positions = _required_indicator_positions(selection.strategy, index)
        if any(pd.isna(history.iloc[position][column]) for position, column in required_positions):
            skipped.append(ticker)
            LOGGER.warning("Skipping %s: required indicators are unavailable on %s", ticker, trade_date)
            continue
        if not strategy.entry_signal(history, index):
            continue
        bar = history.iloc[index]
        stop = strategy.stop_loss.initial_stop(float(bar["close_price"]), bar)
        signals.append(TradeSignal(ticker, selection.strategy, selection.parameters, trade_date, float(bar["close_price"]), stop.price, stop.reference_name, stop.reference_price))
    return TradeSignalReport(tuple(signals), tuple(skipped))


def _required_indicator_positions(strategy: SelectedStrategy, index: int) -> tuple[tuple[int, str], ...]:
    """Return the current and prior indicator values required for an entry decision."""
    current = {
        SelectedStrategy.EMA_9_21_CROSSOVER: ("ema_9_close", "ema_21_close"),
        SelectedStrategy.EMA_9_21_CROSSOVER_WMA_REGIME: ("ema_9_close", "ema_21_close", "wma_50_close", "wma_200_close"),
        SelectedStrategy.WMA_50_200_REGIME_CROSSOVER: ("wma_50_close", "wma_200_close"),
        SelectedStrategy.TREND_ALIGNMENT: ("ema_9_close", "ema_21_close", "wma_50_close", "wma_200_close"),
        SelectedStrategy.TREND_PULLBACK_EMA_21: ("ema_21_close", "wma_50_close", "wma_200_close"),
        SelectedStrategy.MEAN_REVERSION_EMA_21: ("ema_9_close", "ema_21_close", "wma_50_close", "wma_200_close"),
    }[strategy]
    prior = {
        SelectedStrategy.EMA_9_21_CROSSOVER: ("ema_9_close", "ema_21_close"),
        SelectedStrategy.EMA_9_21_CROSSOVER_WMA_REGIME: ("ema_9_close", "ema_21_close"),
        SelectedStrategy.WMA_50_200_REGIME_CROSSOVER: ("wma_50_close", "wma_200_close"),
        SelectedStrategy.TREND_ALIGNMENT: (),
        SelectedStrategy.TREND_PULLBACK_EMA_21: ("ema_21_close", "wma_50_close"),
        SelectedStrategy.MEAN_REVERSION_EMA_21: ("ema_9_close",),
    }[strategy]
    current_positions = tuple((index, column) for column in current)
    if index == 0:
        return current_positions
    return current_positions + tuple((index - 1, column) for column in prior)


def persist_trade_signal_report(
    report: TradeSignalReport,
    run_id: str,
    trade_date: date,
    connect: Callable[[], Any],
) -> int:
    """Atomically replace one run's signals and its completed-run record."""
    rows = report.signals
    connection = connect()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute("BEGIN")
            try:
                cursor.execute(f"DELETE FROM {SIGNAL_TABLE} WHERE dag_run_id = %s", (run_id,))
                cursor.execute(f"DELETE FROM {SIGNAL_RUN_TABLE} WHERE dag_run_id = %s", (run_id,))
                for signal in rows:
                    cursor.execute(
                        f"INSERT INTO {SIGNAL_TABLE} (dag_run_id, signal_date, ticker, strategy, parameters, signal_close_price, initial_stop_price, stop_reference_name, stop_reference_price, processed_at) SELECT %s, %s, %s, %s, PARSE_JSON(%s), %s, %s, %s, %s, CURRENT_TIMESTAMP()",
                        (run_id, signal.signal_date, signal.ticker, signal.strategy.value, json.dumps(signal.parameters, sort_keys=True, separators=(",", ":")), signal.signal_close_price, signal.initial_stop_price, signal.stop_reference_name, signal.stop_reference_price),
                    )
                cursor.execute(
                    f"INSERT INTO {SIGNAL_RUN_TABLE} (dag_run_id, signal_date, candidate_count, skipped_ticker_count, processed_at) SELECT %s, %s, %s, %s, CURRENT_TIMESTAMP()",
                    (run_id, trade_date, len(rows), len(report.skipped_tickers)),
                )
                cursor.execute("COMMIT")
            except Exception:
                cursor.execute("ROLLBACK")
                raise
        finally:
            cursor.close()
    finally:
        connection.close()
    return len(rows)


def strategy_from_selection(selection: CurrentSelection) -> Strategy:
    """Rebuild a selected strategy with its persisted parameters."""
    try:
        reward_risk = float(selection.parameters["reward_risk_multiplier"])
        stop_buffer = float(selection.parameters["moving_average_stop_buffer_fraction"])
        trailing_stop = float(selection.parameters["trailing_stop_fraction"])
        holding_sessions = int(selection.parameters["maximum_holding_sessions"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Stored parameters for {selection.ticker} are invalid") from exc
    exits = (RiskRewardTarget(reward_risk), TrailingStop(trailing_stop), TimeLimit(holding_sessions))
    stop_column = {SelectedStrategy.EMA_9_21_CROSSOVER: "ema_21_close", SelectedStrategy.EMA_9_21_CROSSOVER_WMA_REGIME: "ema_21_close", SelectedStrategy.WMA_50_200_REGIME_CROSSOVER: "wma_200_close", SelectedStrategy.TREND_ALIGNMENT: "ema_21_close", SelectedStrategy.TREND_PULLBACK_EMA_21: "wma_50_close", SelectedStrategy.MEAN_REVERSION_EMA_21: "wma_50_close"}[selection.strategy]
    strategy_class = {SelectedStrategy.EMA_9_21_CROSSOVER: Ema921CrossoverStrategy, SelectedStrategy.EMA_9_21_CROSSOVER_WMA_REGIME: Ema921CrossoverWithWmaRegimeStrategy, SelectedStrategy.WMA_50_200_REGIME_CROSSOVER: Wma50200CrossoverStrategy, SelectedStrategy.TREND_ALIGNMENT: TrendAlignmentStrategy, SelectedStrategy.TREND_PULLBACK_EMA_21: TrendPullbackToEma21Strategy, SelectedStrategy.MEAN_REVERSION_EMA_21: MeanReversionToEma21Strategy}[selection.strategy]
    return strategy_class(MovingAverageSupportStopLoss(stop_column, stop_buffer), exits)


def _selection_from_row(row: tuple[object, object, object]) -> CurrentSelection:
    ticker, strategy_value, parameters_value = row
    try:
        strategy = SelectedStrategy(str(strategy_value))
        parameters = json.loads(str(parameters_value))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Stored selection for {ticker} is invalid") from exc
    if not isinstance(parameters, dict):
        raise ValueError(f"Stored parameters for {ticker} must be a JSON object")
    return CurrentSelection(str(ticker), strategy, parameters)
