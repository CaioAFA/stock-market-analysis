"""Manually collect current fractional-market prices from Itaú Corretora."""

from __future__ import annotations

import logging
import time

import pendulum
from airflow.sdk import dag, get_current_context, task

from include.alerts import notify_dag_failure
from include.config import DEFAULT_TIME_ZONE
from include.itau_corretora.timetable import B3FractionalQuoteTimetable


LOGGER = logging.getLogger(__name__)


@task(retries=2, retry_delay=pendulum.duration(minutes=2))
def collect_fractional_quotes() -> int:
    """Collect current price for each currently selected strategy ticker."""
    from include.itau_corretora.quotes import fetch_current_price, persist_quotes, read_fractional_tickers

    quotes = []
    for position, ticker in enumerate(read_fractional_tickers()):
        if position:
            time.sleep(1)
        quote = fetch_current_price(ticker)
        quotes.append(quote)
        LOGGER.info("Collected Itaú fractional current price ticker=%s price=%s collected_at_utc=%s", quote.ticker, quote.current_price, quote.collected_at_utc)
    persisted = persist_quotes(quotes, get_current_context()["dag_run"].run_id)
    LOGGER.info("Persisted %s Itaú fractional current-price observations", persisted)
    return persisted


@dag(
    dag_id="itau_fractional_quote",
    description="Load Itaú fractional prices 20 minutes after supported B3 session boundaries",
    start_date=pendulum.datetime(2026, 12, 22, tz=DEFAULT_TIME_ZONE),
    schedule=B3FractionalQuoteTimetable(),
    catchup=False,
    max_active_runs=1,
    on_failure_callback=notify_dag_failure,
    tags=["b3", "itau", "fractional", "silver"],
)
def itau_fractional_quote() -> None:
    """Build the current-price-only fractional quote workflow."""
    collect_fractional_quotes()


itau_fractional_quote()
