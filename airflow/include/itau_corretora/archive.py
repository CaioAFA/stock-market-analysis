"""Archive and restore fractional quote snapshots."""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from botocore.exceptions import ClientError

from include.common.connections import connect_snowflake, s3_connection
from include.config import DEFAULT_TIME_ZONE, raw_bucket
from include.itau_corretora.quotes import QUOTE_TABLE, SOURCE_NAME, FractionalQuote
from include.market_calendar import trading_days

LOGGER = logging.getLogger(__name__)
ZONE = ZoneInfo(DEFAULT_TIME_ZONE)
PREFIX = "itau-fractional-quotes"
START_DATE = date(2026, 12, 22)


def archive_key(started_at: datetime) -> str:
    """Return the stable run-start key in Brazilian time."""
    local = started_at.astimezone(ZONE)
    return f"{PREFIX}/{local:%Y-%m-%d/%H:%M:%S}.json"


def existing_snapshot(key: str, run_id: str) -> bool:
    """Find a completed snapshot and reject a key owned by another run."""
    client = s3_connection()
    try:
        response = client.get_object(Bucket=raw_bucket(), Key=key)
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound"):
            return False
        raise

    document = json.loads(response["Body"].read())
    if document.get("dag_run_id") != run_id:
        raise ValueError(f"Archive key collision: {key}")
    LOGGER.info("Reusing existing snapshot s3://%s/%s", raw_bucket(), key)
    return True


def archive_quotes(key: str, run_id: str, quotes: list[FractionalQuote]) -> None:
    """Write one complete, immutable snapshot."""
    day = key.split("/")[-2]
    rows = []
    for quote in quotes:
        local = quote.collected_at_utc.astimezone(ZONE)
        if local.date().isoformat() != day:
            raise ValueError("Collection crossed a Brazilian date boundary")
        rows.append({"ticker": quote.ticker, "source_url": quote.source_url,
                     "current_price": str(quote.current_price),
                     "collected_at_utc": quote.collected_at_utc.isoformat(),
                     "datetime": local.strftime("%Y-%m-%d %H:%M:%S")})
    if not rows:
        raise ValueError("Cannot archive an empty quote collection")
    body = json.dumps({"dag_run_id": run_id, "quotes": rows}, ensure_ascii=False).encode()
    s3_connection().put_object(Bucket=raw_bucket(), Key=key, Body=body,
                               ContentType="application/json", IfNoneMatch="*")
    LOGGER.info("Archived %s observations to s3://%s/%s", len(rows), raw_bucket(), key)


def snapshot_rows(document: dict, day: date) -> list[tuple]:
    """Validate a snapshot completely before any database mutation."""
    run_id = document["dag_run_id"]
    quotes = document["quotes"]
    if not isinstance(run_id, str) or not run_id or not isinstance(quotes, list) or not quotes:
        raise ValueError("Invalid snapshot contents")
    result = []
    for quote in quotes:
        ticker = quote["ticker"]
        price = Decimal(quote["current_price"])
        collected = datetime.fromisoformat(quote["collected_at_utc"])
        local = collected.astimezone(ZONE)
        if (not re.fullmatch(r"[A-Z]{4}\d{1,2}F", ticker) or not price.is_finite()
                or price <= 0 or collected.tzinfo is None or local.date() != day
                or quote["datetime"] != local.strftime("%Y-%m-%d %H:%M:%S")
                or not isinstance(quote["source_url"], str) or not quote["source_url"]):
            raise ValueError(f"Invalid archived quote for {day}")
        result.append((run_id, ticker, SOURCE_NAME, quote["source_url"], price,
                       collected.isoformat(), quote["datetime"]))
    return result


def restore_quotes() -> None:
    """Replace each available trading day from its archived snapshots."""
    client = s3_connection()
    bucket = raw_bucket()
    connection = connect_snowflake()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute(f"SELECT MAX(DATETIME::DATE) FROM {QUOTE_TABLE}")
            start = cursor.fetchone()[0] or START_DATE
            end = datetime.now(ZONE).date()
            LOGGER.info("Restoring archived quotes from %s through %s", start, end)
            if start > end:
                LOGGER.warning("Latest Snowflake date %s is after today %s", start, end)
                return
            for day in trading_days(start, end):
                prefix = f"{PREFIX}/{day.isoformat()}/"
                keys = [item["Key"] for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
                        for item in page.get("Contents", []) if item["Key"].endswith(".json")]
                if not keys:
                    LOGGER.warning("No quote snapshots for trading day %s", day)
                    continue
                rows = []
                for key in sorted(keys):
                    LOGGER.info("Reading snapshot s3://%s/%s", bucket, key)
                    document = json.loads(client.get_object(Bucket=bucket, Key=key)["Body"].read())
                    rows.extend(snapshot_rows(document, day))
                identities = [(row[0], row[1]) for row in rows]
                if len(identities) != len(set(identities)):
                    raise ValueError(f"Duplicate archived run/ticker for {day}")
                cursor.execute("BEGIN")
                try:
                    cursor.execute(f"DELETE FROM {QUOTE_TABLE} WHERE DATETIME::DATE = %s", (day,))
                    for row in rows:
                        cursor.execute(f"INSERT INTO {QUOTE_TABLE} (dag_run_id, ticker, source_name, source_url, current_price, collected_at_utc, datetime, loaded_at_utc) SELECT %s, %s, %s, %s, %s, TO_TIMESTAMP_TZ(%s), TO_TIMESTAMP_NTZ(%s), CONVERT_TIMEZONE('UTC', CURRENT_TIMESTAMP())", row)
                    cursor.execute("COMMIT")
                except Exception:
                    cursor.execute("ROLLBACK")
                    raise
                LOGGER.info("Committed %s observations from %s snapshots for %s", len(rows), len(keys), day)
        finally:
            cursor.close()
    finally:
        connection.close()
