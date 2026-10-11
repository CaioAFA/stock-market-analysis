"""Task-local COTAHIST source ingestion through immutable S3 raw storage."""

from __future__ import annotations

import logging
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from include.common.cotahist import daily_B3_archive_name
from include.cotahist.cotahist_raw import (
    SOURCE_BASE_URL,
    SourceError,
    download_archive,
    validate_archive,
)
from include.cotahist.cotahist_s3 import record_rejection, upload_validated

LOGGER = logging.getLogger(__name__)


def _record_source_failure(bucket: str, name: str, run_id: str, reason: str) -> None:
    """Record a validation or download failure without retaining invalid bytes."""
    try:
        record_rejection(
            bucket, name=name, source_url=f"{SOURCE_BASE_URL}/{name}",
            reason=reason, run_id=run_id,
        )
    except Exception:
        LOGGER.exception("Could not persist COTAHIST rejection report")


def ingest_one_day(
    trade_date: date, bucket: str, stage_root: Path, run_id: str
) -> dict[str, Any]:
    """Ingest one daily ZIP and return its immutable S3 reference.

    Example output: ``{"s3_key": "raw/.../COTAHIST_D01092026.ZIP", ...}``.
    """
    name = daily_B3_archive_name(trade_date)
    stage_root.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Starting COTAHIST raw ingestion for %s", name)

    with tempfile.TemporaryDirectory(prefix="b3-raw-", dir=stage_root) as directory:
        zip_path = Path(directory) / name

        try:
            downloaded = download_archive(name, Path(directory))
            manifest = validate_archive(
                zip_path, source_url=downloaded["source_url"],
                fetched_at_utc=downloaded["fetched_at_utc"],
            )
            LOGGER.info(
                "Validated %s with %s source lines", name, manifest["line_count"]
            )
        except SourceError as exc:
            _record_source_failure(bucket, name, run_id, str(exc))
            raise

        reference = upload_validated(manifest, bucket)
        LOGGER.info("Stored %s at s3://%s/%s", name, bucket, reference["s3_key"])

        return reference
