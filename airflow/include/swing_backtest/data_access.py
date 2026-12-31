"""Snowflake retrieval and durable task handoff for swing research."""

from __future__ import annotations

from datetime import date
from hashlib import sha256
import logging
from pathlib import Path
from typing import Any, Callable

import pandas as pd


from include.config import SNOWFLAKE_DATABASE

LOGGER = logging.getLogger(__name__)
GOLD_INDICATOR_RELATION = f"{SNOWFLAKE_DATABASE}.GOLD.FCT_PRICE_TECHNICAL_INDICATOR"
REQUIRED_COLUMNS = (
    "ticker",
    "trade_date",
    "open_price",
    "high_price",
    "low_price",
    "close_price",
    "ema_9_close",
    "ema_21_close",
    "wma_50_close",
    "wma_200_close",
)


def parse_trade_date(value: object) -> date:
    """Return an exact ISO date supplied in an Airflow run configuration."""
    if not isinstance(value, str):
        raise ValueError("trade_date must be YYYY-MM-DD")

    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("trade_date must be YYYY-MM-DD") from exc

    if parsed.isoformat() != value:
        raise ValueError("trade_date must be YYYY-MM-DD")

    return parsed


def fetch_market_data(
    trade_date: date, connect: Callable[[], Any]
) -> pd.DataFrame:
    """Fetch three years of bars for tickers present on ``trade_date``."""
    LOGGER.info("Connecting to Snowflake for swing market data through %s", trade_date)
    connection = connect()
    try:
        cursor = connection.cursor()
        try:
            LOGGER.info("Querying %s for the three-year window through %s", GOLD_INDICATOR_RELATION, trade_date)
            cursor.execute(
                f"""
                with active_tickers as (
                    select distinct ticker
                    from {GOLD_INDICATOR_RELATION}
                    where trade_date = %s::date
                        AND ticker IN (
                            'BBAS3F'
                            -- 'CSNA3F', 'ITSA4F', 'LREN3F', 'MGLU3F', 'PETR3F', 'PETR4F', 'PRIO3F', 'VALE3F'
                        )
                )
                select
                    indicator.ticker,
                    indicator.trade_date,
                    indicator.open_price,
                    indicator.high_price,
                    indicator.low_price,
                    indicator.close_price,
                    indicator.ema_9_close,
                    indicator.ema_21_close,
                    indicator.wma_50_close,
                    indicator.wma_200_close
                from {GOLD_INDICATOR_RELATION} as indicator
                inner join active_tickers
                    on indicator.ticker = active_tickers.ticker
                where indicator.trade_date > dateadd(year, -3, %s::date)
                    and indicator.trade_date <= %s::date
                order by indicator.ticker, indicator.trade_date
                """,
                (trade_date.isoformat(), trade_date.isoformat(), trade_date.isoformat()),
            )
            LOGGER.info("Snowflake query completed; fetching market data rows")
            rows = cursor.fetchall()
            LOGGER.info("Fetched %s market data rows from Snowflake", len(rows))
            columns = [column[0].lower() for column in cursor.description]
        finally:
            cursor.close()
    finally:
        connection.close()

    frame = pd.DataFrame(rows, columns=columns)
    if frame.empty:
        raise ValueError(f"Gold indicator data is missing for {trade_date}")

    missing = sorted(set(REQUIRED_COLUMNS) - set(frame.columns))
    if missing:
        raise ValueError(f"Gold indicator query is missing columns: {', '.join(missing)}")

    latest = pd.to_datetime(frame["trade_date"]).max().date()
    if latest != trade_date:
        raise ValueError(f"Gold indicator data is missing for {trade_date}")

    return frame


def run_data_path(log_root: Path, dag_id: str, run_id: str) -> Path:
    """Return a stable, safe data path for one DAG run."""
    run_key = sha256(run_id.encode("utf-8")).hexdigest()
    return log_root / "swing_strategy_research" / dag_id / run_key / "market_data.pkl"


def write_market_data(path: Path, frame: pd.DataFrame) -> None:
    """Atomically persist task data for a downstream Airflow task retry."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    frame.to_pickle(temporary)
    temporary.replace(path)


def read_market_data(path: Path) -> pd.DataFrame:
    """Read the trusted task handoff created by ``write_market_data``."""
    if not path.is_file():
        raise ValueError(f"Market data handoff does not exist: {path}")

    return pd.read_pickle(path)
