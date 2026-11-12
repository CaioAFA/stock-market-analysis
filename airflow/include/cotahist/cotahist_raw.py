"""Bounded COTAHIST download and full-source pre-upload validation."""

from __future__ import annotations

import logging
import os
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from include.common.cotahist import (
    NUMERIC_FIELDS,
    RECORD_LENGTH,
    SELECTED_TICKERS,
    ArchivePeriod,
    decode_source_record,
    parse_archive_name,
)

LOGGER = logging.getLogger(__name__)

SOURCE_BASE_URL = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist"
MAX_ZIP_BYTES = 500_000_000
MAX_TXT_BYTES = 3_000_000_000


class SourceError(ValueError):
    """An archive cannot be accepted into the raw zone."""


class ArchiveUnavailable(SourceError):
    """The requested B3 archive has not been published."""


@dataclass
class ArchiveSummary:
    """Accumulate validated source facts while streaming one COTAHIST TXT file."""

    generation_date: str = ""
    detail_count: int = 0
    line_count: int = 0
    selected_counts: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(SELECTED_TICKERS, 0)
    )
    ohlc_anomaly_count: int = 0
    zero_quotation_factor_count: int = 0


    def quality_findings(self, daily: bool) -> dict[str, Any]:
        """Return non-filtering quality findings for a daily or annual archive.

        Example: ``quality_findings(True)["selected_cash_count"]`` returns the
        number of selected cash-market detail records observed in the archive.
        """
        return {
            "selected_cash_count": sum(self.selected_counts.values()),
            "missing_selected_tickers": sorted(
                ticker for ticker, count in self.selected_counts.items() if count == 0
            ) if daily else [],
            "duplicate_selected_tickers": sorted(
                ticker for ticker, count in self.selected_counts.items() if count > 1
            ) if daily else [],
            "ohlc_anomaly_count": self.ohlc_anomaly_count,
            "zero_quotation_factor_count": self.zero_quotation_factor_count,
        }


def _download_once(url: str, staging_dir: Path, name: str) -> Path:
    """Download one archive to staging and return its final path."""
    request = urllib.request.Request(url, headers={"User-Agent": "b3-market-research/1.0"})
    temporary: Path | None = None
    LOGGER.info("Downloading B3 archive %s from %s", name, url)

    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            if response.status != 200:
                raise SourceError(f"B3 returned HTTP {response.status} for {name}")
            with tempfile.NamedTemporaryFile(dir=staging_dir, prefix=f".{name}.", delete=False) as output:
                temporary = Path(output.name)
                size = 0
                while chunk := response.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_ZIP_BYTES:
                        raise SourceError(f"ZIP exceeds {MAX_ZIP_BYTES} bytes: {name}")
                    output.write(chunk)
        if size == 0:
            raise SourceError(f"empty response for {name}")

        target = staging_dir / name
        os.replace(temporary, target)
        LOGGER.info("Downloaded B3 archive %s (%s bytes)", name, size)

        return target
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def download_archive(
    name: str, staging_dir: Path, base_url: str = SOURCE_BASE_URL
) -> dict[str, str]:
    """Fetch to a task-local directory and return metadata, never ZIP bytes.

    Example output: ``{"archive_path": "/tmp/.../COTAHIST_D01092026.ZIP", ...}``.
    """
    # Just a validation
    parse_archive_name(name)

    staging_dir.mkdir(parents=True, exist_ok=True)
    url = f"{base_url.rstrip('/')}/{name}"
    target = staging_dir / name

    for attempt in range(3):
        try:
            LOGGER.info("B3 download attempt %s of 3 for %s", attempt + 1, name)
            target = _download_once(url, staging_dir, name)
            return {"archive_path": str(target), "source_url": url,
                    "fetched_at_utc": datetime.now(timezone.utc).isoformat()}
        except urllib.error.HTTPError as exc:
            LOGGER.warning("B3 download returned HTTP %s for %s", exc.code, name)
            if exc.code == 404:
                raise ArchiveUnavailable(f"B3 archive not published: {url}") from exc

            if exc.code in (400, 401, 403):
                raise SourceError(f"B3 returned HTTP {exc.code}: {url}") from exc

            last_error = exc
        except (OSError, urllib.error.URLError) as exc:
            LOGGER.warning("B3 download attempt %s failed for %s: %s", attempt + 1, name, exc)
            last_error = exc

        if attempt < 2:
            time.sleep(2 ** attempt)

    raise SourceError(f"failed to download {url}: {last_error}") from last_error


def _source_date(value: str, label: str, line_number: int) -> str:
    """Convert a required ``YYYYMMDD`` source field into an ISO date string."""
    try:
        return datetime.strptime(value, "%Y%m%d").date().isoformat()
    except ValueError as exc:
        raise SourceError(f"line {line_number}: invalid {label} date {value!r}") from exc


def _validate_header(record: str, period: ArchivePeriod) -> str:
    """Validate the header record and return its generation date."""
    if record[:2] != "00" or record[2:15] != f"COTAHIST.{period.year}":
        raise SourceError("line 1: invalid COTAHIST header")

    if record[15:23].strip() != "BOVESPA":
        raise SourceError("line 1: invalid B3 source identifier")

    return _source_date(record[23:31], "generation", 1)


def _validate_detail(record: str, line_number: int, period: ArchivePeriod, summary: ArchiveSummary) -> None:
    """Validate one detail record and add its findings to ``summary``."""
    trade_date = _source_date(record[2:10], "trade", line_number)

    if trade_date[:4] != str(period.year):
        raise SourceError(f"line {line_number}: trade year conflicts with filename")

    if period.trade_date and trade_date != period.trade_date.isoformat():
        raise SourceError(f"line {line_number}: trade date conflicts with filename")

    for start, end in NUMERIC_FIELDS:
        if not record[start:end].isdigit():
            raise SourceError(f"line {line_number}: nonnumeric field at {start}:{end}")

    ticker = record[12:24].strip()

    if record[24:27] == "010" and ticker in summary.selected_counts:
        summary.selected_counts[ticker] += 1

    open_price, high, low, close = (
        int(record[start:end]) for start, end in
        ((56, 69), (69, 82), (82, 95), (108, 121))
    )
    if high and low and (high < low or any(
        price and not low <= price <= high for price in (open_price, close)
    )):
        summary.ohlc_anomaly_count += 1

    if int(record[210:217]) == 0:
        summary.zero_quotation_factor_count += 1

    summary.detail_count += 1


def _validate_trailer(record: str, line_number: int, period: ArchivePeriod, summary: ArchiveSummary) -> None:
    """Validate a trailer that declares either detail or total record count."""
    if record[:2] != "99" or record[2:15] != f"COTAHIST.{period.year}":
        raise SourceError(f"line {line_number}: invalid trailer")

    if record[15:23].strip() != "BOVESPA":
        raise SourceError(f"line {line_number}: invalid trailer source")

    _source_date(record[23:31], "trailer generation", line_number)

    trailer_count = record[31:42]
    expected_counts = (summary.detail_count, line_number)
    logging.info(f'Expected counts: {expected_counts}')
    if not trailer_count.isdigit() or int(trailer_count) not in expected_counts:
        raise SourceError(
            f"line {line_number}: trailer count does not match detail or total record count"
        )


def _validate_txt(archive: zipfile.ZipFile, member: zipfile.ZipInfo, period: ArchivePeriod) -> ArchiveSummary:
    """Validate every fixed-width TXT record and return its summary."""
    summary = ArchiveSummary()
    trailer_seen = False

    with archive.open(member) as source:
        for line_number, raw in enumerate(source, 1):
            record = raw.removesuffix(b"\n").removesuffix(b"\r")
            text = decode_source_record(record)

            if len(text) != RECORD_LENGTH:
                raise SourceError(
                    f"line {line_number}: expected {RECORD_LENGTH} characters; found {len(text)}"
                )

            if line_number == 1:
                summary.generation_date = _validate_header(text, period)
            elif trailer_seen:
                raise SourceError(f"line {line_number}: record after trailer")
            elif text[:2] == "01":
                _validate_detail(text, line_number, period, summary)
            elif text[:2] == "99":
                _validate_trailer(text, line_number, period, summary)
                trailer_seen = True
            else:
                raise SourceError(f"line {line_number}: invalid record type {text[:2]!r}")

            summary.line_count = line_number

    if not trailer_seen or summary.detail_count == 0:
        raise SourceError("expected header, detail records, and trailer")

    if summary.line_count != summary.detail_count + 2:
        raise SourceError("TXT line count does not match header/detail/trailer structure")

    return summary


def _expected_member_names(path: Path, period: ArchivePeriod) -> frozenset[str]:
    """Return the B3 TXT names allowed for a validated archive filename."""
    names = {f"{path.stem}.TXT"}

    if period.trade_date is not None:
        names.add(f"COTAHIST_D{period.trade_date:%Y%m%d}.TXT")

    return frozenset(names)


def validate_archive(
    path: Path, *, source_url: str, fetched_at_utc: str
) -> dict[str, Any]:
    """Validate a COTAHIST ZIP and return its source manifest metadata.

    Example output: ``{"line_count": 17787, "validation_status": "passed", ...}``.
    """
    path = Path(path)
    period = parse_archive_name(path.name)
    fetched = datetime.fromisoformat(fetched_at_utc)
    LOGGER.info("Validating B3 archive %s", path.name)

    if fetched.tzinfo is None or fetched.utcoffset() is None:
        raise SourceError("fetched_at_utc must include a UTC offset")

    try:
        zip_size = path.stat().st_size

        if zip_size > MAX_ZIP_BYTES:
            raise SourceError(f"ZIP exceeds {MAX_ZIP_BYTES} bytes: {path.name}")

        with zipfile.ZipFile(path) as archive:
            members = [member for member in archive.infolist() if not member.is_dir()]

            if len(members) != 1:
                raise SourceError(f"expected one TXT member; found {len(members)}")

            member = members[0]

            if member.filename not in _expected_member_names(path, period):
                raise SourceError(f"archive/member name mismatch: {member.filename}")

            if member.file_size > MAX_TXT_BYTES:
                raise SourceError(f"TXT exceeds {MAX_TXT_BYTES} bytes: {member.filename}")

            summary = _validate_txt(archive, member, period)
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile, EOFError) as exc:
        raise SourceError(f"invalid COTAHIST ZIP {path}: {exc}") from exc

    manifest = {
        "archive_path": str(path), "archive_name": path.name, "member_name": member.filename,
        "source_url": source_url, "fetched_at_utc": fetched.astimezone(timezone.utc).isoformat(),
        "zip_size_bytes": zip_size,
        "txt_size_bytes": member.file_size, "generation_date": summary.generation_date,
        "detail_count": summary.detail_count,
        "line_count": summary.line_count, "validation_status": "passed",
        "quality_findings": summary.quality_findings(period.trade_date is not None),
    }
    LOGGER.info(
        "Validated B3 archive %s: %s lines, %s detail records, %s ZIP bytes",
        path.name, summary.line_count, summary.detail_count, zip_size,
    )

    return manifest
