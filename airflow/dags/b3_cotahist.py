"""Local COTAHIST ingestion from B3 through immutable S3 raw to bronze."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import pendulum
from airflow.sdk import dag, get_current_context, task
from airflow.sdk.exceptions import AirflowFailException

from include.alerts import notify_dag_failure
from include.config import DEFAULT_TIME_ZONE, raw_bucket, staging_dir
from include.cotahist.cotahist_bronze import (
    load_bronze as load_source_lines,
    reconcile as check_bronze,
)
from include.cotahist.cotahist_pipeline import ingest_one_day
from include.market_calendar import is_trading_day


SAO_PAULO = pendulum.timezone(DEFAULT_TIME_ZONE)


def _iso_date_to_date(value: object, name: str) -> date:
    """Parse an exact ISO date from an Airflow run configuration value."""
    if not isinstance(value, str):
        raise AirflowFailException(f"{name} must be YYYY-MM-DD")

    try:
        day = date.fromisoformat(value)
    except ValueError as exc:
        raise AirflowFailException(f"invalid {name}: {value!r}") from exc

    if day.isoformat() != value:
        raise AirflowFailException(f"invalid {name}: {value!r}")

    return day


@task
def daily_trade_date() -> str | None:
    """Choose a COTAHIST trading date, or return ``None`` for a market closure."""
    context = get_current_context()
    conf = context["dag_run"].conf or {}

    if "trade_date" in conf:
        day = _iso_date_to_date(conf["trade_date"], "trade_date")
        logging.info("Using manually configured COTAHIST trade date: %s", day)
    else:
        day = context["data_interval_end"].in_timezone(SAO_PAULO).date()
        logging.info("Using scheduled COTAHIST trade date: %s", day)

    try:
        if not is_trading_day(day):
            logging.info("B3 equities closed on %s; COTAHIST ingestion will not run", day)
            return None
    except ValueError as exc:
        raise AirflowFailException(str(exc)) from exc

    logging.info("COTAHIST trade date %s is a B3 trading day", day)

    return day.isoformat()


@task
def ingest_raw(trade_date: str | None) -> dict[str, Any] | None:
    """Download, validate, and persist one day's archive in raw S3."""
    if trade_date is None:
        logging.info("Skipping raw ingestion because B3 equities are closed")
        return None

    run_id = get_current_context()["dag_run"].run_id

    logging.info("Starting raw ingestion task for trade date %s", trade_date)
    reference = ingest_one_day(date.fromisoformat(trade_date), raw_bucket(), staging_dir(), run_id)
    logging.info("Finished raw ingestion task for trade date %s", trade_date)

    return reference


@task
def load_bronze(reference: dict[str, Any] | None) -> dict[str, Any] | None:
    """Load the raw archive represented by ``reference`` into Snowflake bronze."""
    if reference is None:
        logging.info("Skipping bronze load because no raw COTAHIST archive was ingested")
        return None

    logging.info("Starting bronze load task for %s", reference["s3_key"])
    result = load_source_lines(reference)
    logging.info("Finished bronze load task for %s", reference["s3_key"])

    return result


@task
def reconcile(reference: dict[str, Any] | None) -> None:
    """Verify the Snowflake bronze rows for a raw archive reference."""
    if reference is None:
        logging.info("Skipping bronze reconciliation because no raw COTAHIST archive was ingested")
        return

    logging.info("Starting bronze reconciliation task for %s", reference["s3_key"])
    result = check_bronze(reference)

    logging.info("COTAHIST bronze reconciliation: %s", result)


@dag(
    dag_id="b3_cotahist_daily",
    description="Collect published B3 daily quotations into raw S3 and bronze",
    start_date=pendulum.datetime(2025, 1, 1, tz=DEFAULT_TIME_ZONE),
    schedule="0 20 * * 1-5",
    catchup=False,
    on_failure_callback=notify_dag_failure,
    tags=["b3", "cotahist", "raw", "bronze"],
)
def daily() -> None:
    """Build the scheduled daily COTAHIST ingestion workflow."""
    day = daily_trade_date()

    raw = ingest_raw(day)
    bronze = load_bronze(raw)
    checked = reconcile(bronze)

    day >> raw >> bronze >> checked


daily()
