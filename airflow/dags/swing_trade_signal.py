"""Find close-time entry candidates for the current swing strategies."""

from __future__ import annotations

import logging

import pendulum
from airflow.sdk import dag, get_current_context, task

from include.alerts import notify_dag_failure
from include.config import DEFAULT_TIME_ZONE


LOGGER = logging.getLogger(__name__)


@task
def find_trade_signals() -> None:
    """Evaluate saved strategies after one completed trading session close."""
    from include.common.connections import connect_snowflake
    from include.swing_backtest.data_access import parse_trade_date
    from include.swing_backtest.trade_signals import (
        detect_trade_signals,
        persist_trade_signal_report,
        read_current_selections,
        read_market_data,
    )

    context = get_current_context()
    raw_date = (context["dag_run"].conf or {}).get("trade_date")
    trade_date = parse_trade_date(raw_date) if raw_date is not None else pendulum.now(DEFAULT_TIME_ZONE).date()
    
    selections = read_current_selections(connect_snowflake)
    logging.info(f'Selected tickers: {selections}')
    
    market_data = read_market_data(selections, trade_date, connect_snowflake)
    report = detect_trade_signals(selections, market_data, trade_date)
    persisted = persist_trade_signal_report(
        report,
        context["dag_run"].run_id,
        trade_date,
        connect_snowflake,
    )
    for signal in report.signals:
        LOGGER.info(
            "Swing entry candidate ticker=%s strategy=%s signal_date=%s close=%s stop=%s (%s=%s); evaluate at next open",
            signal.ticker,
            signal.strategy.value,
            signal.signal_date,
            signal.signal_close_price,
            signal.initial_stop_price,
            signal.stop_reference_name,
            signal.stop_reference_price,
        )
    LOGGER.info(
        "Evaluated %s current strategies through %s; saved %s candidates and skipped %s tickers",
        len(selections), trade_date, persisted, len(report.skipped_tickers),
    )


@dag(
    dag_id="swing_trade_signal",
    description="Find next-open swing entry candidates from current ticker strategies",
    start_date=pendulum.datetime(2025, 1, 1, tz=DEFAULT_TIME_ZONE),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    on_failure_callback=notify_dag_failure,
    tags=["b3", "swing", "signal"],
)
def swing_trade_signal() -> None:
    """Build the manual close-time swing-signal workflow."""
    find_trade_signals()


swing_trade_signal()
