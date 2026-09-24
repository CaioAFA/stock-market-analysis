"""COTAHIST raw-to-bronze workflows.

These DAGs stay manual while bronze loading and reconciliation are incomplete.
An unfinished task fails explicitly; a run cannot appear to have loaded data
when it has not.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
import os

from airflow.sdk import dag, get_current_context, task
from airflow.sdk.exceptions import AirflowFailException
from include.cotahist_raw import SourceError, archive_name, download_archive as fetch_archive
from include.cotahist_raw import validate_archive as check_archive
from include.cotahist_s3 import upload_validated


def _iso_date(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise AirflowFailException(f"DAG run conf must include {name} as YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise AirflowFailException(f"Invalid {name}: {value!r}; expected YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise AirflowFailException(f"Invalid {name}: {value!r}; expected YYYY-MM-DD")
    return value


@task
def prepare_daily_request() -> dict[str, str]:
    """Require an explicit trade date until publication-aware scheduling exists."""
    conf = get_current_context()["dag_run"].conf or {}
    return {"trade_date": _iso_date(conf.get("trade_date"), "trade_date")}


@task
def prepare_backfill_request() -> dict[str, str]:
    """Require a bounded date range; archive selection comes later."""
    conf = get_current_context()["dag_run"].conf or {}
    start = _iso_date(conf.get("start_date"), "start_date")
    end = _iso_date(conf.get("end_date"), "end_date")
    if start > end:
        raise AirflowFailException("start_date must be on or before end_date")
    return {"start_date": start, "end_date": end}


def _unfinished(stage: str) -> None:
    raise AirflowFailException(
        f"{stage} is not implemented. See infra/snowflake/DATA_CONTRACT.md; "
        "this DAG cannot report a successful run yet."
    )


@task
def download_archive(request: dict[str, str]) -> dict[str, str]:
    """Obtain source ZIP(s) and return small metadata, never ZIP bytes in XCom."""
    if "trade_date" not in request:
        _unfinished("COTAHIST backfill archive selection")
    try:
        name = archive_name(trade_date=request["trade_date"])
        staging = Path(os.environ.get("B3_COTAHIST_STAGING_DIR", "/tmp/b3-cotahist"))
        return fetch_archive(name, staging)
    except (SourceError, OSError, ValueError) as exc:
        raise AirflowFailException(str(exc)) from exc


@task
def validate_archive(download: dict[str, str]) -> dict[str, str]:
    """Validate the entire archive before it can be uploaded to S3."""
    try:
        return check_archive(
            Path(download["archive_path"]),
            source_url=download["source_url"],
            fetched_at_utc=download["fetched_at_utc"],
        )
    except (SourceError, KeyError, OSError) as exc:
        raise AirflowFailException(str(exc)) from exc


@task
def upload_raw(validation: dict[str, str]) -> dict[str, str]:
    """Preserve the original ZIP and manifest in the S3 raw zone."""
    bucket = os.environ.get("B3_RAW_BUCKET")
    if not bucket:
        raise AirflowFailException("B3_RAW_BUCKET is required for raw upload")
    try:
        return upload_validated(validation, bucket)
    except (SourceError, OSError) as exc:
        raise AirflowFailException(str(exc)) from exc


@task
def load_bronze(raw: dict[str, str]) -> dict[str, str]:
    """Load every source line, including header and trailer, into Snowflake."""
    _unfinished("Snowflake bronze load")


@task
def reconcile(bronze: dict[str, str]) -> None:
    """Check source/bronze counts, replay behavior, and quality findings."""
    _unfinished("COTAHIST reconciliation")


@dag(
    dag_id="b3_cotahist_daily",
    description="Manually ingest one daily COTAHIST archive to raw S3 and bronze",
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    tags=["b3", "cotahist", "raw", "bronze"],
)
def daily():
    request = prepare_daily_request()
    downloaded = download_archive(request)
    validated = validate_archive(downloaded)
    raw = upload_raw(validated)
    bronze = load_bronze(raw)
    reconcile(bronze)


@dag(
    dag_id="b3_cotahist_backfill",
    description="Manually backfill COTAHIST archives to raw S3 and bronze",
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    tags=["b3", "cotahist", "backfill", "raw", "bronze"],
)
def backfill():
    request = prepare_backfill_request()
    downloaded = download_archive(request)
    validated = validate_archive(downloaded)
    raw = upload_raw(validated)
    bronze = load_bronze(raw)
    reconcile(bronze)


daily()
backfill()
