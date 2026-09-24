"""Download and structurally validate B3 COTAHIST archives before raw upload."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path


SOURCE_BASE_URL = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist"
NAME = re.compile(r"^COTAHIST_(?P<kind>[DA])(?P<period>\d{4}|\d{8})\.ZIP$")
NUMERIC_FIELDS = (
    (56, 69), (69, 82), (82, 95), (95, 108), (108, 121),
    (121, 134), (134, 147), (147, 152), (152, 170), (170, 188),
    (188, 201), (201, 202), (202, 210), (210, 217), (217, 230),
    (242, 245),
)
MAX_ZIP_BYTES = 500_000_000
MAX_TXT_BYTES = 3_000_000_000
SELECTED_TICKERS = frozenset({
    "ITUB4", "BBDC4", "BBAS3", "BPAC11", "PETR4", "PRIO3", "BRAV3", "VBBR3",
    "AXIA3", "EQTL3", "SBSP3", "CPLE3", "VALE3", "EMBJ3", "WEGE3", "CSNA3",
    "ABEV3", "RENT3", "LREN3", "MGLU3", "BOVA11",
})


class SourceError(ValueError):
    """The source archive cannot be accepted into raw storage."""


def archive_name(*, trade_date: str | None = None, year: int | None = None) -> str:
    if (trade_date is None) == (year is None):
        raise ValueError("specify exactly one of trade_date or year")
    if trade_date is not None:
        day = date.fromisoformat(trade_date)
        return f"COTAHIST_D{day:%d%m%Y}.ZIP"
    if year is None or year < 1986 or year > date.today().year:
        raise ValueError(f"invalid COTAHIST year: {year}")
    return f"COTAHIST_A{year}.ZIP"


def _source_period(name: str) -> tuple[str, str]:
    match = NAME.fullmatch(name)
    if not match:
        raise SourceError(f"unsupported archive filename: {name}")
    kind, period = match.group("kind", "period")
    if kind == "D":
        if len(period) != 8:
            raise SourceError(f"invalid daily filename: {name}")
        try:
            day = datetime.strptime(period, "%d%m%Y").date()
        except ValueError as exc:
            raise SourceError(f"invalid daily filename date: {name}") from exc
        return str(day.year), day.strftime("%Y%m%d")
    if len(period) != 4:
        raise SourceError(f"invalid annual filename: {name}")
    return period, ""


def download_archive(name: str, staging_dir: Path, base_url: str = SOURCE_BASE_URL) -> dict:
    """Download to a stable local path; never return archive bytes to Airflow XCom."""
    _source_period(name)
    if not base_url.startswith("https://"):
        raise ValueError("COTAHIST source URL must use HTTPS")
    staging_dir.mkdir(parents=True, exist_ok=True)
    target = staging_dir / name
    url = f"{base_url.rstrip('/')}/{name}"
    if target.exists():
        return {"archive_path": str(target), "source_url": url,
                "fetched_at_utc": datetime.fromtimestamp(target.stat().st_mtime, timezone.utc).isoformat()}

    last_error = None
    for attempt in range(3):
        temporary = None
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "b3-market-research/1.0"}), timeout=45) as response:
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
            if not size:
                raise SourceError(f"empty response for {name}")
            os.replace(temporary, target)
            return {"archive_path": str(target), "source_url": url,
                    "fetched_at_utc": datetime.now(timezone.utc).isoformat()}
        except (OSError, urllib.error.URLError) as exc:
            last_error = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 401, 403, 404):
                break
            if attempt < 2:
                time.sleep(2 ** attempt)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    raise SourceError(f"failed to download {url}: {last_error}") from last_error


def _source_date(raw: str, label: str, line_number: int) -> str:
    try:
        return datetime.strptime(raw, "%Y%m%d").date().isoformat()
    except ValueError as exc:
        raise SourceError(f"line {line_number}: invalid {label} date {raw!r}") from exc


def validate_archive(path: Path, *, source_url: str, fetched_at_utc: str) -> dict:
    """Check source structure and return a small manifest ready for S3 upload."""
    path = Path(path)
    year, daily_date = _source_period(path.name)
    try:
        fetched = datetime.fromisoformat(fetched_at_utc)
        if fetched.tzinfo is None or fetched.utcoffset() is None:
            raise ValueError("missing UTC offset")
        with path.open("rb") as source:
            zip_hash = hashlib.file_digest(source, "sha256").hexdigest()
        zip_size = path.stat().st_size
        with zipfile.ZipFile(path) as archive:
            members = [member for member in archive.infolist() if not member.is_dir()]
            if len(members) != 1:
                raise SourceError(f"expected one TXT member; found {len(members)}")
            member = members[0]
            expected = f"{path.stem}.TXT"
            if member.filename != expected or member.file_size > MAX_TXT_BYTES:
                raise SourceError(f"unexpected or oversized TXT member: {member.filename!r}")
            txt_hash = hashlib.sha256()
            count = 0
            selected_counts = {ticker: 0 for ticker in SELECTED_TICKERS}
            ohlc_anomaly_count = 0
            zero_quotation_factor_count = 0
            generation_date = None
            header = None
            last = None
            with archive.open(member) as source:
                for line_number, raw in enumerate(source, 1):
                    txt_hash.update(raw)
                    record = raw.removesuffix(b"\n").removesuffix(b"\r")
                    if len(record) != 245:
                        raise SourceError(f"line {line_number}: expected 245 bytes; found {len(record)}")
                    text = record.decode("latin-1")
                    if line_number == 1:
                        header = text
                        if text[:2] != "00" or text[2:15] != f"COTAHIST.{year}" or text[15:23].strip() != "BOVESPA":
                            raise SourceError("line 1: invalid COTAHIST header")
                        generation_date = _source_date(text[23:31], "generation", 1)
                    elif text[:2] == "01":
                        if last is not None:
                            raise SourceError(f"line {line_number}: detail after trailer")
                        trade_date = _source_date(text[2:10], "trade", line_number)
                        if trade_date[:4] != year or (daily_date and text[2:10] != daily_date):
                            raise SourceError(f"line {line_number}: trade date conflicts with filename")
                        for start, end in NUMERIC_FIELDS:
                            if not text[start:end].isdigit():
                                raise SourceError(f"line {line_number}: nonnumeric field at {start}:{end}")
                        ticker = text[12:24].strip()
                        if text[24:27] == "010" and ticker in selected_counts:
                            selected_counts[ticker] += 1
                        open_price, high, low, close = (
                            int(text[start:end]) for start, end in
                            ((56, 69), (69, 82), (82, 95), (108, 121))
                        )
                        if high and low and (high < low or
                                             any(price and not low <= price <= high
                                                 for price in (open_price, close))):
                            ohlc_anomaly_count += 1
                        if int(text[210:217]) == 0:
                            zero_quotation_factor_count += 1
                        count += 1
                    elif text[:2] == "99":
                        if last is not None:
                            raise SourceError(f"line {line_number}: multiple trailers")
                        last = (text, line_number)
                    else:
                        raise SourceError(f"line {line_number}: invalid record type {text[:2]!r}")
            if header is None or last is None or count == 0:
                raise SourceError("expected header, detail records, and trailer")
            trailer, line_number = last
            if trailer[2:15] != f"COTAHIST.{year}" or trailer[15:23].strip() != "BOVESPA":
                raise SourceError(f"line {line_number}: invalid trailer identifier")
            _source_date(trailer[23:31], "trailer generation", line_number)
            if not trailer[31:42].isdigit() or int(trailer[31:42]) != count:
                raise SourceError(f"line {line_number}: trailer detail count does not match {count}")
            if line_number != count + 2:
                raise SourceError("trailer is not the final line")
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile, EOFError) as exc:
        raise SourceError(f"invalid COTAHIST ZIP {path}: {exc}") from exc
    return {
        "archive_path": str(path), "archive_name": path.name, "member_name": member.filename,
        "source_url": source_url, "fetched_at_utc": fetched.astimezone(timezone.utc).isoformat(),
        "zip_sha256": zip_hash, "txt_sha256": txt_hash.hexdigest(), "zip_size_bytes": zip_size,
        "txt_size_bytes": member.file_size, "generation_date": generation_date,
        "detail_count": count, "line_count": count + 2, "validation_status": "passed",
        "quality_findings": {
            "selected_cash_count": sum(selected_counts.values()),
            "missing_selected_tickers": sorted(ticker for ticker, n in selected_counts.items() if not n) if daily_date else [],
            "duplicate_selected_tickers": sorted(ticker for ticker, n in selected_counts.items() if n > 1) if daily_date else [],
            "ohlc_anomaly_count": ohlc_anomaly_count,
            "zero_quotation_factor_count": zero_quotation_factor_count,
        },
    }
