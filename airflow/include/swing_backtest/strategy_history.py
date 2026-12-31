"""Durable history for the current swing strategy selected for each ticker."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
import json
from typing import Any, Callable, Iterable

from include.config import SNOWFLAKE_DATABASE


STRATEGY_HISTORY_TABLE = f"{SNOWFLAKE_DATABASE}.GOLD.SWING_STRATEGY_HISTORY"
WATERMARK_TABLE = f"{SNOWFLAKE_DATABASE}.GOLD.SWING_STRATEGY_PROCESSING_WATERMARK"


class SelectedStrategy(str, Enum):
    """Database-safe names for every strategy the sweep can select."""

    EMA_9_21_CROSSOVER = "EMA_9_21_CROSSOVER"
    EMA_9_21_CROSSOVER_WMA_REGIME = "EMA_9_21_CROSSOVER_WMA_REGIME"
    WMA_50_200_REGIME_CROSSOVER = "WMA_50_200_REGIME_CROSSOVER"
    TREND_ALIGNMENT = "TREND_ALIGNMENT"
    TREND_PULLBACK_EMA_21 = "TREND_PULLBACK_EMA_21"
    MEAN_REVERSION_EMA_21 = "MEAN_REVERSION_EMA_21"


STRATEGY_NAMES = {
    "EMA 9/21 crossover": SelectedStrategy.EMA_9_21_CROSSOVER,
    "EMA 9/21 crossover with WMA regime": SelectedStrategy.EMA_9_21_CROSSOVER_WMA_REGIME,
    "WMA 50/200 regime crossover": SelectedStrategy.WMA_50_200_REGIME_CROSSOVER,
    "Trend alignment": SelectedStrategy.TREND_ALIGNMENT,
    "Trend pullback to EMA 21": SelectedStrategy.TREND_PULLBACK_EMA_21,
    "Mean reversion to EMA 21": SelectedStrategy.MEAN_REVERSION_EMA_21,
}


@dataclass(frozen=True)
class StrategySelection:
    """One ticker's winning backtest result, ready for durable persistence."""

    ticker: str
    strategy: SelectedStrategy
    parameters: dict[str, object]
    raw_profit: float
    profit: float

    @property
    def parameters_json(self) -> str:
        """Return a canonical JSON representation used for equality checks."""

        return json.dumps(self.parameters, sort_keys=True, separators=(",", ":"))


def selection_from_winner(winner: Any, *, parameters: dict[str, object]) -> StrategySelection:
    """Normalize a ranked pandas row into the persisted selection contract."""

    strategy_name = str(winner["strategy"])
    try:
        strategy = STRATEGY_NAMES[strategy_name]
    except KeyError as exc:
        raise ValueError(f"No persisted strategy enum is configured for {strategy_name!r}") from exc

    return StrategySelection(
        ticker=str(winner["ticker"]),
        strategy=strategy,
        parameters={**parameters, "reward_risk_multiplier": float(winner["reward/risk"])},
        raw_profit=float(winner["profit"]),
        profit=float(winner["cash-inclusive profit"]),
    )


def persist_selections(
    selections: Iterable[StrategySelection],
    trade_date: date,
    connect: Callable[[], Any],
) -> int:
    """Append changed selections and atomically advance the selection watermark.

    A selection is versioned only when its strategy enum or canonical parameters
    differ from the one current row for that ticker.  Reprocessing the same date
    is therefore safe; processing an older date is rejected.
    """

    rows = tuple(selections)
    if not rows:
        return 0
    if len({selection.ticker for selection in rows}) != len(rows):
        raise ValueError("A strategy-selection write may contain each ticker only once")

    connection = connect()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute("BEGIN")
            try:
                cursor.execute(f"SELECT ticker, latest_trade_date FROM {WATERMARK_TABLE}")
                watermark_rows = cursor.fetchall()
                watermarks = {str(ticker): processed_date for ticker, processed_date in watermark_rows}
                if len(watermarks) != len(watermark_rows):
                    raise ValueError("Strategy selection watermark has duplicate ticker rows")
                stale = next(
                    (
                        selection.ticker
                        for selection in rows
                        if watermarks.get(selection.ticker) is not None
                        and watermarks[selection.ticker] > trade_date
                    ),
                    None,
                )
                if stale is not None:
                    raise ValueError(
                        f"Cannot process {trade_date}: strategy selection for {stale} is already processed through "
                        f"{watermarks[stale]}"
                    )

                cursor.execute(
                    f"""
                    SELECT ticker
                    FROM {STRATEGY_HISTORY_TABLE}
                    WHERE is_latest
                    GROUP BY ticker
                    HAVING COUNT(*) > 1
                    LIMIT 1
                    """
                )
                duplicate = cursor.fetchone()
                if duplicate is not None:
                    raise ValueError(f"Strategy history has multiple current rows for {duplicate[0]}")

                cursor.execute(
                    f"SELECT ticker, strategy, TO_JSON(parameters) FROM {STRATEGY_HISTORY_TABLE} WHERE is_latest"
                )
                current = {
                    str(ticker): (str(strategy), _canonical_json(str(parameters)))
                    for ticker, strategy, parameters in cursor.fetchall()
                }
                inserted = 0
                for selection in rows:
                    prior = current.get(selection.ticker)
                    if prior == (selection.strategy.value, selection.parameters_json):
                        continue

                    cursor.execute(
                        f"UPDATE {STRATEGY_HISTORY_TABLE} SET is_latest = FALSE WHERE ticker = %s AND is_latest",
                        (selection.ticker,),
                    )
                    cursor.execute(
                        f"""
                        INSERT INTO {STRATEGY_HISTORY_TABLE} (
                            ticker, strategy, parameters, raw_profit, profit,
                            processed_at, source_trade_date, is_latest
                        ) SELECT %s, %s, PARSE_JSON(%s), %s, %s, CURRENT_TIMESTAMP(), %s, TRUE
                        """,
                        (
                            selection.ticker,
                            selection.strategy.value,
                            selection.parameters_json,
                            selection.raw_profit,
                            selection.profit,
                            trade_date,
                        ),
                    )
                    inserted += 1

                for selection in rows:
                    cursor.execute(
                        f"""
                        MERGE INTO {WATERMARK_TABLE} target
                        USING (SELECT %s AS ticker, %s::DATE AS latest_trade_date) source
                        ON target.ticker = source.ticker
                        WHEN MATCHED THEN UPDATE SET
                            latest_trade_date = source.latest_trade_date,
                            processed_at = CURRENT_TIMESTAMP()
                        WHEN NOT MATCHED THEN INSERT (ticker, latest_trade_date, processed_at)
                        VALUES (source.ticker, source.latest_trade_date, CURRENT_TIMESTAMP())
                        """,
                        (selection.ticker, trade_date),
                    )
                cursor.execute("COMMIT")
            except Exception:
                cursor.execute("ROLLBACK")
                raise
        finally:
            cursor.close()
    finally:
        connection.close()

    return inserted


def _canonical_json(value: str) -> str:
    """Normalize Snowflake VARIANT JSON before comparing parameter sets."""

    try:
        return json.dumps(json.loads(value), sort_keys=True, separators=(",", ":"))
    except json.JSONDecodeError as exc:
        raise ValueError("Stored strategy parameters are not valid JSON") from exc
