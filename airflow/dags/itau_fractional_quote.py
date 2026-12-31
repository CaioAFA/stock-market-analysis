"""Manually collect current fractional-market prices from Itaú Corretora."""

from __future__ import annotations

import logging
import time

import pendulum
from airflow.sdk import Param, dag, get_current_context, task

from include.alerts import notify_dag_failure
from include.config import DEFAULT_TIME_ZONE
from include.itau_corretora.timetable import B3FractionalQuoteTimetable


LOGGER = logging.getLogger(__name__)


@task(retries=2, retry_delay=pendulum.duration(minutes=2))
def collect_fractional_quotes() -> None:
    """Collect and archive a complete snapshot, unless restoring only."""
    from include.itau_corretora.archive import archive_key, archive_quotes, existing_snapshot
    from include.itau_corretora.quotes import fetch_current_price, read_fractional_tickers

    context = get_current_context()
    mode = context["params"]["run_mode"]
    LOGGER.info("Itaú fractional quote run mode: %s", mode)
    if mode == "restore_only":
        LOGGER.info("Restore-only mode: skipping quote collection")
        return

    run = context["dag_run"]
    key = archive_key(run.start_date)
    if existing_snapshot(key, run.run_id):
        return

    quotes = []
    for position, ticker in enumerate(read_fractional_tickers()):
        if position:
            time.sleep(1)

        quote = fetch_current_price(ticker)
        quotes.append(quote)
        LOGGER.info("Collected Itaú fractional quote ticker=%s price=%s collected_at_utc=%s", quote.ticker, quote.current_price, quote.collected_at_utc)

    archive_quotes(key, run.run_id, quotes)


@task(retries=2, retry_delay=pendulum.duration(minutes=2))
def load_fractional_quotes() -> None:
    """Restore available daily snapshots into Snowflake."""
    from include.itau_corretora.archive import restore_quotes

    restore_quotes()


@dag(
    dag_id="itau_fractional_quote",
    description="Load Itaú fractional prices 20 minutes after supported B3 session boundaries",
    start_date=pendulum.datetime(2026, 12, 22, tz=DEFAULT_TIME_ZONE),
    schedule=B3FractionalQuoteTimetable(),
    catchup=False,
    params={"run_mode": Param("normal", type="string", enum=["normal", "restore_only"], title="Run mode", description="Normal collects and archives quotes before loading Snowflake. Restore only loads existing S3 snapshots without fetching quotes.")},
    max_active_runs=1,
    on_failure_callback=notify_dag_failure,
    tags=["b3", "itau", "fractional", "silver"],
)
def itau_fractional_quote() -> None:
    """Build the current-price-only fractional quote workflow."""
    collect_fractional_quotes() >> load_fractional_quotes()


itau_fractional_quote()
