"""Calculate the best historical swing strategy for each current B3 ticker."""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import TypedDict

import pendulum
from airflow.sdk import dag, get_current_context, task

from include.alerts import notify_dag_failure
from include.config import DEFAULT_TIME_ZONE


LOGGER = logging.getLogger(__name__)
LOG_ROOT = Path("/opt/airflow/logs")


class MarketDataReference(TypedDict):
    """Small XCom payload identifying the durable market-data handoff."""

    data_path: str
    trade_date: str
    ticker_count: int
    row_count: int


@task
def get_data() -> MarketDataReference:
    """Fetch the current ticker universe and its preceding three years of bars."""
    from include.common.connections import connect_snowflake
    from include.swing_backtest.data_access import (
        fetch_market_data,
        parse_trade_date,
        run_data_path,
        write_market_data,
    )

    context = get_current_context()
    trade_date = parse_trade_date((context["dag_run"].conf or {}).get("trade_date"))
    LOGGER.info("Starting market data retrieval for trade_date=%s run_id=%s", trade_date, context["dag_run"].run_id)
    frame = fetch_market_data(trade_date, connect_snowflake)
    path = run_data_path(LOG_ROOT, context["dag"].dag_id, context["dag_run"].run_id)
    LOGGER.info("Writing %s market data rows to shared handoff %s", len(frame), path)
    write_market_data(path, frame)

    reference: MarketDataReference = {
        "data_path": str(path),
        "trade_date": trade_date.isoformat(),
        "ticker_count": int(frame["ticker"].nunique()),
        "row_count": len(frame),
    }
    LOGGER.info(
        "Fetched %s bars for %s tickers through %s into %s",
        reference["row_count"],
        reference["ticker_count"],
        reference["trade_date"],
        reference["data_path"],
    )
    return reference


@task
def calculate_best_strategy(reference: MarketDataReference) -> None:
    """Calculate and persist one cash-inclusive best strategy per ticker."""
    from include.common.connections import connect_snowflake
    from include.swing_backtest.data_access import read_market_data
    from include.swing_backtest.research import (
        IDLE_CASH_ANNUAL_RATE,
        MA_STOP_BUFFER_FRACTION,
        MAX_HOLDING_SESSIONS,
        TRAILING_STOP_FRACTION,
        cash_inclusive_strategy_sweep_frame,
        top_cash_inclusive_strategies,
    )
    from include.swing_backtest.strategy_history import persist_selections, selection_from_winner

    LOGGER.info("Reading market data handoff %s for trade_date=%s", reference["data_path"], reference["trade_date"])
    frame = read_market_data(Path(reference["data_path"]))
    LOGGER.info("Starting strategy sweep for %s tickers and %s bars", frame["ticker"].nunique(), len(frame))

    sweep_results = cash_inclusive_strategy_sweep_frame(frame)
    LOGGER.info("Finished strategy sweep; ranking %s combinations", len(sweep_results))
    rankings = top_cash_inclusive_strategies(sweep_results)

    winners = rankings.loc[rankings["rank"] == 1]

    if winners.empty:
        raise ValueError(f"No strategy combinations were generated for {reference['trade_date']}")

    parameters = {
        "idle_cash_annual_rate": IDLE_CASH_ANNUAL_RATE,
        "moving_average_stop_buffer_fraction": MA_STOP_BUFFER_FRACTION,
        "maximum_holding_sessions": MAX_HOLDING_SESSIONS,
        "trailing_stop_fraction": TRAILING_STOP_FRACTION,
    }
    selections = tuple(selection_from_winner(winner, parameters=parameters) for _, winner in winners.iterrows())
    inserted = persist_selections(
        selections,
        date.fromisoformat(reference["trade_date"]),
        connect_snowflake,
    )

    LOGGER.info(
        "Ranking assumptions: idle_cash_annual_rate=%s, stop_buffer=%s, trailing_stop=%s, "
        "maximum_holding_sessions=%s",
        IDLE_CASH_ANNUAL_RATE,
        MA_STOP_BUFFER_FRACTION,
        TRAILING_STOP_FRACTION,
        MAX_HOLDING_SESSIONS,
    )
    for _, winner in winners.iterrows():
        ticker = str(winner["ticker"])
        ticker_dates = frame.loc[frame["ticker"] == ticker, "trade_date"]
        LOGGER.info(
            "Best strategy ticker=%s strategy=%s reward_risk=%s cash_inclusive_profit=%s "
            "cash_inclusive_return_pct=%s cash_inclusive_win_pct=%s closed_trades=%s "
            "wins=%s history=%s..%s",
            ticker,
            winner["strategy"],
            winner["reward/risk"],
            winner["cash-inclusive profit"],
            winner["cash-inclusive profit %"],
            winner["cash-inclusive win %"],
            winner["cash-inclusive total trades"],
            winner["cash-inclusive trades won"],
            ticker_dates.min(),
            ticker_dates.max(),
        )

    LOGGER.info(
        "Finished strategy selection for %s tickers; persisted %s changed selections",
        len(winners),
        inserted,
    )


@dag(
    dag_id="swing_strategy_selection",
    description="Find the cash-inclusive best swing strategy per B3 ticker",
    start_date=pendulum.datetime(2025, 1, 1, tz=DEFAULT_TIME_ZONE),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    on_failure_callback=notify_dag_failure,
    tags=["b3", "research", "swing"],
)
def swing_strategy_selection() -> None:
    """Build the manually triggered two-task strategy selection workflow."""
    calculate_best_strategy(get_data())


swing_strategy_selection()
