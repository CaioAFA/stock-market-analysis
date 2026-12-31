"""Load all preserved COTAHIST TXT lines into Snowflake bronze."""

from __future__ import annotations

import json
import logging
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, Iterator

from include.common.connections import connect_snowflake
from include.config import SNOWFLAKE_DATABASE
from include.common.cotahist import (
    COTAHIST_LINE_FIELD_NAMES,
    decode_source_record,
    parse_source_fields,
)
from include.cotahist.cotahist_raw import SourceError, validate_archive
from include.cotahist.cotahist_s3 import download_raw, read_manifest

LOGGER = logging.getLogger(__name__)

FILE_TABLE = f"{SNOWFLAKE_DATABASE}.BRONZE.COTAHIST_FILE"
LINE_TABLE = f"{SNOWFLAKE_DATABASE}.BRONZE.COTAHIST_LINE"
STAGED_FIELD_COLUMNS = ", ".join(
    f"{name.upper()} VARCHAR" for name in COTAHIST_LINE_FIELD_NAMES
)
STAGED_FIELD_SELECT = ", ".join(
    f"$1:{name}::VARCHAR {name.upper()}" for name in COTAHIST_LINE_FIELD_NAMES
)
LINE_FIELD_COLUMNS = ", ".join(name.upper() for name in COTAHIST_LINE_FIELD_NAMES)
LINE_FIELD_SOURCE_COLUMNS = ", ".join(
    f"source.{name.upper()}" for name in COTAHIST_LINE_FIELD_NAMES
)


def _write_numbered_lines(zip_path: Path, member_name: str, destination: Path) -> int:
    """Write source lines as numbered JSONL records and return their count."""
    count = 0

    with zipfile.ZipFile(zip_path) as archive, archive.open(member_name) as source:
        with destination.open("w", encoding="utf-8", newline="\n") as output:
            for count, raw in enumerate(source, 1):
                line = decode_source_record(raw.removesuffix(b"\n").removesuffix(b"\r"))
                output.write(
                    json.dumps(
                        {
                            "line_number": count,
                            "raw_line": line,
                            **parse_source_fields(line),
                        },
                        ensure_ascii=False,
                    )
                )
                output.write("\n")

    return count


def _stage_lines(cursor: Any, json_path: Path, expected_count: int) -> None:
    """Copy numbered JSONL records into a temporary Snowflake staging table."""
    LOGGER.info("Staging %s numbered COTAHIST lines in Snowflake", expected_count)
    cursor.execute("CREATE TEMP STAGE COTAHIST_INGEST_STAGE FILE_FORMAT = (TYPE = JSON)")
    cursor.execute(
        "CREATE TEMP TABLE COTAHIST_INGEST_LINE "
        f"(LINE_NUMBER NUMBER, RAW_LINE VARCHAR(245), {STAGED_FIELD_COLUMNS})"
    )
    cursor.execute(f"PUT 'file://{json_path}' @COTAHIST_INGEST_STAGE AUTO_COMPRESS=TRUE")
    cursor.execute(f"""
        COPY INTO COTAHIST_INGEST_LINE
        FROM (SELECT $1:line_number::NUMBER LINE_NUMBER, $1:raw_line::VARCHAR RAW_LINE,
                     {STAGED_FIELD_SELECT}
              FROM @COTAHIST_INGEST_STAGE)
        FILE_FORMAT = (TYPE = JSON)
        ON_ERROR = ABORT_STATEMENT
    """)
    cursor.execute("""
        SELECT COUNT(*), COUNT(DISTINCT LINE_NUMBER), MIN(LINE_NUMBER),
               MAX(LINE_NUMBER), MIN(LENGTH(RAW_LINE)), MAX(LENGTH(RAW_LINE))
        FROM COTAHIST_INGEST_LINE
    """)
    count, distinct_count, first, last, min_length, max_length = cursor.fetchone()

    if (count, distinct_count, first, last, min_length, max_length) != (
        expected_count, expected_count, 1, expected_count, 245, 245
    ):
        raise SourceError(f"Snowflake stage line check failed: expected {expected_count}, found {count}")

    LOGGER.info("Snowflake staging check passed for %s lines", count)


def _merge_file_info(
    cursor: Any, reference: dict[str, Any], manifest: dict[str, Any]
) -> None:
    """Merge one immutable archive's provenance and validation metadata."""
    cursor.execute(f"""
        MERGE INTO {FILE_TABLE} target
        USING (SELECT
            %s::VARCHAR S3_BUCKET, %s::VARCHAR S3_KEY, %s::VARCHAR S3_VERSION_ID,
            %s::VARCHAR SOURCE_URL,
            TO_TIMESTAMP_TZ(%s) FETCHED_AT_UTC, %s::VARCHAR ARCHIVE_NAME,
            %s::VARCHAR MEMBER_NAME, %s::NUMBER ZIP_SIZE_BYTES,
            %s::NUMBER TXT_SIZE_BYTES, TO_DATE(%s) GENERATION_DATE,
            %s::NUMBER OBSERVED_LINE_COUNT,
            %s::VARCHAR VALIDATION_STATUS, PARSE_JSON(%s) QUALITY_FINDINGS) source
        ON target.S3_BUCKET = source.S3_BUCKET
           AND target.S3_KEY = source.S3_KEY
           AND EQUAL_NULL(target.S3_VERSION_ID, source.S3_VERSION_ID)
        WHEN NOT MATCHED THEN INSERT (
            S3_BUCKET, S3_KEY, S3_VERSION_ID, SOURCE_URL,
            FETCHED_AT_UTC, LOADED_AT_UTC, ARCHIVE_NAME, MEMBER_NAME,
            ZIP_SIZE_BYTES, TXT_SIZE_BYTES, GENERATION_DATE, OBSERVED_LINE_COUNT,
            VALIDATION_STATUS, QUALITY_FINDINGS
        ) VALUES (
            source.S3_BUCKET, source.S3_KEY, source.S3_VERSION_ID,
            source.SOURCE_URL, source.FETCHED_AT_UTC,
            CONVERT_TIMEZONE('UTC', CURRENT_TIMESTAMP()), source.ARCHIVE_NAME,
            source.MEMBER_NAME, source.ZIP_SIZE_BYTES, source.TXT_SIZE_BYTES,
            source.GENERATION_DATE, source.OBSERVED_LINE_COUNT,
            source.VALIDATION_STATUS, source.QUALITY_FINDINGS
        )
    """, (
        reference["s3_bucket"], reference["s3_key"],
        reference.get("s3_version_id"), manifest["source_url"], manifest["fetched_at_utc"],
        manifest["archive_name"], manifest["member_name"], manifest["zip_size_bytes"],
        manifest["txt_size_bytes"], manifest["generation_date"], manifest["line_count"],
        manifest["validation_status"], json.dumps(manifest["quality_findings"]),
    ))


def _merge_lines_info(cursor: Any, reference: dict[str, Any]) -> None:
    """Merge every staged source line using its S3 reference and line number."""
    cursor.execute(f"""
        MERGE INTO {LINE_TABLE} target
        USING (SELECT %s::VARCHAR S3_BUCKET, %s::VARCHAR S3_KEY,
                      %s::VARCHAR S3_VERSION_ID, LINE_NUMBER, RAW_LINE,
                      LEFT(RAW_LINE, 2) RECORD_TYPE, {LINE_FIELD_COLUMNS}
               FROM COTAHIST_INGEST_LINE) source
        ON target.S3_BUCKET = source.S3_BUCKET
           AND target.S3_KEY = source.S3_KEY
           AND EQUAL_NULL(target.S3_VERSION_ID, source.S3_VERSION_ID)
           AND target.LINE_NUMBER = source.LINE_NUMBER
        WHEN NOT MATCHED THEN INSERT (
            S3_BUCKET, S3_KEY, S3_VERSION_ID, LINE_NUMBER, RAW_LINE, RECORD_TYPE,
            {LINE_FIELD_COLUMNS}, LOADED_AT_UTC
        ) VALUES (
            source.S3_BUCKET, source.S3_KEY, source.S3_VERSION_ID, source.LINE_NUMBER,
            source.RAW_LINE,
            source.RECORD_TYPE, {LINE_FIELD_SOURCE_COLUMNS},
            CONVERT_TIMEZONE('UTC', CURRENT_TIMESTAMP())
        )
    """, (reference["s3_bucket"], reference["s3_key"], reference.get("s3_version_id")))


def _check_bronze(
    cursor: Any, reference: dict[str, Any], expected_count: int
) -> dict[str, int]:
    """Verify the ordered bronze line counts for one raw reference."""
    cursor.execute(f"""
        SELECT COUNT(*), COUNT(DISTINCT LINE_NUMBER), MIN(LINE_NUMBER), MAX(LINE_NUMBER)
        FROM {LINE_TABLE}
        WHERE S3_BUCKET = %s AND S3_KEY = %s AND EQUAL_NULL(S3_VERSION_ID, %s)
    """, (reference["s3_bucket"], reference["s3_key"], reference.get("s3_version_id")))
    count, distinct_count, first, last = cursor.fetchone()

    if (count, distinct_count, first, last) != (expected_count, expected_count, 1, expected_count):
        raise SourceError(f"bronze line count mismatch: expected {expected_count}, found {count}")

    return {"bronze_line_count": count}


def _source_lines(zip_path: Path, member_name: str) -> Iterator[tuple[int, str, str]]:
    """Yield ordered source lines as bronze comparison rows."""
    with zipfile.ZipFile(zip_path) as archive, archive.open(member_name) as source:
        for number, raw in enumerate(source, 1):
            line = decode_source_record(raw.removesuffix(b"\n").removesuffix(b"\r"))
            yield number, line[:2], line


def load_bronze(
    reference: dict[str, Any],
    *,
    s3_client: Any | None = None,
    connect: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Load every raw source line into bronze and return its counts.

    ``reference`` includes the S3 bucket, key, and version. Example output:
    ``{"bronze_line_count": 17787, ...}``.
    """
    manifest = read_manifest(reference, s3_client)
    LOGGER.info("Starting bronze load for %s", manifest["archive_name"])

    with tempfile.TemporaryDirectory(prefix="b3-bronze-") as temporary:
        zip_path = download_raw(reference, Path(temporary) / manifest["archive_name"], s3_client)
        checked = validate_archive(
            zip_path, source_url=manifest["source_url"],
            fetched_at_utc=manifest["fetched_at_utc"],
        )

        for name in ("line_count", "detail_count"):
            if checked[name] != manifest[name]:
                raise SourceError(f"S3 manifest {name} does not match preserved ZIP")

        json_path = Path(temporary) / "numbered-lines.jsonl"
        if _write_numbered_lines(zip_path, manifest["member_name"], json_path) != manifest["line_count"]:
            raise SourceError("numbered source line count changed during bronze preparation")
        LOGGER.info("Prepared %s numbered source lines for %s", manifest["line_count"], manifest["archive_name"])

        connection = connect() if connect is not None else connect_snowflake()
        try:
            cursor = connection.cursor()
            
            try:
                _stage_lines(cursor, json_path, manifest["line_count"])
                cursor.execute("BEGIN")

                try:
                    LOGGER.info("Merging COTAHIST file metadata and lines into bronze")
                    _merge_file_info(cursor, reference, manifest)
                    _merge_lines_info(cursor, reference)
                    cursor.execute("COMMIT")
                    LOGGER.info("Committed COTAHIST bronze load for %s", manifest["archive_name"])

                except Exception:
                    cursor.execute("ROLLBACK")
                    raise

                counts = _check_bronze(cursor, reference, manifest["line_count"])

            finally:
                cursor.close()

        finally:
            connection.close()

    result = {**reference, **counts, "quality_findings": manifest["quality_findings"]}
    LOGGER.info("Completed bronze load for %s: %s lines", manifest["archive_name"], counts["bronze_line_count"])

    return result


def reconcile(
    reference: dict[str, Any],
    *,
    s3_client: Any | None = None,
    connect: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Verify every bronze line against the ordered raw source TXT.

    Returns the bronze counts and preserved quality findings on success.
    """
    manifest = read_manifest(reference, s3_client)
    LOGGER.info("Starting bronze reconciliation for %s", manifest["archive_name"])

    with tempfile.TemporaryDirectory(prefix="b3-reconcile-") as temporary:
        zip_path = download_raw(reference, Path(temporary) / manifest["archive_name"], s3_client)
        connection = connect() if connect is not None else connect_snowflake()
        try:
            cursor = connection.cursor()
            try:
                counts = _check_bronze(cursor, reference, manifest["line_count"])
                cursor.execute(f"""
                    SELECT LINE_NUMBER, RECORD_TYPE, RAW_LINE
                    FROM {LINE_TABLE}
                    WHERE S3_BUCKET = %s AND S3_KEY = %s
                      AND EQUAL_NULL(S3_VERSION_ID, %s)
                    ORDER BY LINE_NUMBER
                """, (reference["s3_bucket"], reference["s3_key"], reference.get("s3_version_id")))

                for source_line, bronze_line in zip(_source_lines(zip_path, manifest["member_name"]), cursor):
                    if bronze_line != source_line:
                        raise SourceError("bronze raw_line differs from preserved S3 TXT")
            finally:
                cursor.close()
        finally:
            connection.close()

    result = {**counts, "quality_findings": manifest["quality_findings"]}
    LOGGER.info("Completed bronze reconciliation for %s: %s lines verified", manifest["archive_name"], counts["bronze_line_count"])

    return result
