#!/usr/bin/env python3
"""Extract, validate, and normalize a B3 COTAHIST ZIP file.

The source TXT is fixed-width (245 characters), despite often being described
informally as a CSV. This script preserves the extracted TXT and writes a CSV
containing the configured project's cash-market tickers.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
import zipfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path


DEFAULT_TICKERS = (
    "ITUB4",
    "BBDC4",
    "BBAS3",
    "BPAC11",
    "PETR4",
    "PRIO3",
    "BRAV3",
    "VBBR3",
    "AXIA3",
    "EQTL3",
    "SBSP3",
    "CPLE3",
    "VALE3",
    "EMBJ3",
    "WEGE3",
    "CSNA3",
    "ABEV3",
    "RENT3",
    "LREN3",
    "MGLU3",
    "BOVA11",
)

DAILY_NAME = re.compile(r"^COTAHIST_D(?P<day>\d{2})(?P<month>\d{2})(?P<year>\d{4})\.TXT$")
ANNUAL_NAME = re.compile(r"^COTAHIST_A(?P<year>\d{4})\.TXT$")
RECORD_LENGTH = 245

PRICE_FIELDS = {
    "open": (56, 69),
    "high": (69, 82),
    "low": (82, 95),
    "average": (95, 108),
    "close": (108, 121),
    "best_bid": (121, 134),
    "best_ask": (134, 147),
}

CSV_FIELDS = (
    "trade_date",
    "ticker",
    "bdi_code",
    "market_type",
    "issuer_name",
    "security_specification",
    "currency",
    "open",
    "high",
    "low",
    "average",
    "close",
    "best_bid",
    "best_ask",
    "trade_count",
    "quantity_traded",
    "financial_volume_brl",
    "quotation_factor",
    "isin",
    "distribution_number",
    "source_file",
)


class ValidationError(Exception):
    """Raised when a COTAHIST invariant is violated."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digits(record: str, start: int, end: int, field: str, line_number: int) -> int:
    value = record[start:end]
    if not value.isdigit():
        raise ValidationError(
            f"line {line_number}: {field} must be numeric; found {value!r}"
        )
    return int(value)


def decimal_cents(record: str, start: int, end: int, field: str, line_number: int) -> Decimal:
    return Decimal(digits(record, start, end, field, line_number)) / Decimal(100)


def decimal_text(value: Decimal) -> str:
    return format(value, ".2f")


def parse_date(value: str, field: str, line_number: int) -> str:
    try:
        return datetime.strptime(value, "%Y%m%d").date().isoformat()
    except ValueError as exc:
        raise ValidationError(
            f"line {line_number}: invalid {field} date {value!r}"
        ) from exc


def validate_archive(zip_path: Path) -> tuple[str, bytes, str]:
    if not zip_path.is_file():
        raise ValidationError(f"archive not found: {zip_path}")
    if not zipfile.is_zipfile(zip_path):
        raise ValidationError(f"not a valid ZIP archive: {zip_path}")

    with zipfile.ZipFile(zip_path) as archive:
        corrupt_member = archive.testzip()
        if corrupt_member:
            raise ValidationError(f"ZIP CRC check failed for {corrupt_member}")

        files = [member for member in archive.infolist() if not member.is_dir()]
        if len(files) != 1:
            raise ValidationError(
                f"expected exactly one file in the archive; found {len(files)}"
            )

        member = files[0]
        if Path(member.filename).name != member.filename:
            raise ValidationError(f"unsafe archive member path: {member.filename!r}")
        if Path(member.filename).suffix.upper() != ".TXT":
            raise ValidationError(f"expected a TXT member; found {member.filename!r}")

        expected_member = f"{zip_path.stem}.TXT"
        if member.filename.upper() != expected_member.upper():
            raise ValidationError(
                f"archive/member mismatch: expected {expected_member!r}, "
                f"found {member.filename!r}"
            )

        data = archive.read(member)
        return member.filename, data, sha256(data)


def extract_preserving_source(output_dir: Path, member_name: str, data: bytes) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / member_name

    if destination.exists():
        existing = destination.read_bytes()
        if existing != data:
            raise ValidationError(
                f"refusing to overwrite different existing file: {destination}"
            )
    else:
        destination.write_bytes(data)
    return destination


def validate_header(record: str, source_year: str) -> str:
    if record[0:2] != "00":
        raise ValidationError("line 1: expected header record type 00")
    if record[2:15] != f"COTAHIST.{source_year}":
        raise ValidationError(
            f"line 1: unexpected file identifier {record[2:15]!r}"
        )
    if record[15:23].strip() != "BOVESPA":
        raise ValidationError(f"line 1: unexpected source {record[15:23]!r}")
    return parse_date(record[23:31], "generation", 1)


def validate_trailer(record: str, source_year: str, detail_count: int, line_number: int) -> None:
    if record[0:2] != "99":
        raise ValidationError(f"line {line_number}: expected trailer record type 99")
    if record[2:15] != f"COTAHIST.{source_year}":
        raise ValidationError(
            f"line {line_number}: unexpected trailer identifier {record[2:15]!r}"
        )
    if record[15:23].strip() != "BOVESPA":
        raise ValidationError(
            f"line {line_number}: unexpected trailer source {record[15:23]!r}"
        )
    parse_date(record[23:31], "trailer generation", line_number)
    declared_count = digits(record, 31, 42, "trailer record count", line_number)
    if declared_count != detail_count:
        raise ValidationError(
            f"line {line_number}: trailer declares {declared_count} detail records, "
            f"but {detail_count} were found"
        )


def parse_detail(record: str, line_number: int, source_file: str) -> dict[str, str]:
    trade_date_raw = record[2:10]
    trade_date = parse_date(trade_date_raw, "trading", line_number)

    prices = {
        name: decimal_cents(record, start, end, name, line_number)
        for name, (start, end) in PRICE_FIELDS.items()
    }

    traded_prices = [
        prices[name] for name in ("open", "close") if prices[name] > 0
    ]
    if prices["high"] > 0 and prices["low"] > 0:
        if prices["high"] < prices["low"]:
            raise ValidationError(f"line {line_number}: high price is below low price")
        if traded_prices and prices["high"] < max(traded_prices):
            raise ValidationError(f"line {line_number}: high price is below open or close")
        if traded_prices and prices["low"] > min(traded_prices):
            raise ValidationError(f"line {line_number}: low price is above open or close")

    average_outside_range = (
        prices["average"] > 0
        and prices["high"] > 0
        and prices["low"] > 0
        and not prices["low"] <= prices["average"] <= prices["high"]
    )

    # Validate the remaining numeric fields, including fields not exported.
    trade_count = digits(record, 147, 152, "trade_count", line_number)
    quantity = digits(record, 152, 170, "quantity_traded", line_number)
    financial_volume = decimal_cents(record, 170, 188, "financial_volume", line_number)
    digits(record, 188, 201, "strike_price", line_number)
    digits(record, 201, 202, "price_correction_indicator", line_number)
    digits(record, 202, 210, "maturity_date", line_number)
    quotation_factor = digits(record, 210, 217, "quotation_factor", line_number)
    digits(record, 217, 230, "strike_price_points", line_number)
    distribution_number = digits(record, 242, 245, "distribution_number", line_number)

    if quotation_factor <= 0:
        raise ValidationError(f"line {line_number}: quotation_factor must be positive")

    return {
        "trade_date": trade_date,
        "ticker": record[12:24].strip(),
        "bdi_code": record[10:12],
        "market_type": record[24:27],
        "issuer_name": record[27:39].strip(),
        "security_specification": record[39:49].strip(),
        "currency": record[52:56].strip(),
        **{name: decimal_text(value) for name, value in prices.items()},
        "trade_count": str(trade_count),
        "quantity_traded": str(quantity),
        "financial_volume_brl": decimal_text(financial_volume),
        "quotation_factor": str(quotation_factor),
        "isin": record[230:242].strip(),
        "distribution_number": str(distribution_number),
        "source_file": source_file,
        "_trade_date_raw": trade_date_raw,
        "_average_outside_range": str(average_outside_range),
    }


def validate_and_select(
    data: bytes, source_file: str, expected_tickers: tuple[str, ...]
) -> tuple[list[dict[str, str]], int, str, int]:
    try:
        text = data.decode("latin-1")
    except UnicodeDecodeError as exc:
        raise ValidationError("TXT member is not decodable as Latin-1") from exc

    lines = text.splitlines()
    if len(lines) < 3:
        raise ValidationError("expected a header, at least one detail row, and a trailer")

    for line_number, record in enumerate(lines, start=1):
        if len(record) != RECORD_LENGTH:
            raise ValidationError(
                f"line {line_number}: expected {RECORD_LENGTH} characters, "
                f"found {len(record)}"
            )

    daily_match = DAILY_NAME.match(source_file)
    annual_match = ANNUAL_NAME.match(source_file)
    if not daily_match and not annual_match:
        raise ValidationError(f"unsupported COTAHIST filename: {source_file}")

    source_year = (daily_match or annual_match).group("year")
    expected_daily_date = None
    if daily_match:
        try:
            expected_daily_date = datetime.strptime(
                daily_match.group("day") + daily_match.group("month") + source_year,
                "%d%m%Y",
            ).strftime("%Y%m%d")
        except ValueError as exc:
            raise ValidationError(
                f"daily filename contains an invalid date: {source_file}"
            ) from exc

    generation_date = validate_header(lines[0], source_year)
    detail_records = lines[1:-1]
    selected: list[dict[str, str]] = []
    average_range_warnings = 0

    for line_number, record in enumerate(detail_records, start=2):
        if record[0:2] != "01":
            raise ValidationError(
                f"line {line_number}: expected detail record type 01"
            )
        parsed = parse_detail(record, line_number, source_file)
        if parsed["_average_outside_range"] == "True":
            average_range_warnings += 1
        if expected_daily_date and parsed["_trade_date_raw"] != expected_daily_date:
            raise ValidationError(
                f"line {line_number}: trading date does not match daily filename"
            )
        if parsed["ticker"] in expected_tickers and parsed["market_type"] == "010":
            parsed.pop("_trade_date_raw")
            parsed.pop("_average_outside_range")
            selected.append(parsed)

    validate_trailer(lines[-1], source_year, len(detail_records), len(lines))

    counts = {ticker: 0 for ticker in expected_tickers}
    for row in selected:
        counts[row["ticker"]] += 1
    missing = [ticker for ticker, count in counts.items() if count == 0]
    duplicates = [ticker for ticker, count in counts.items() if count > 1]
    if missing:
        raise ValidationError(f"missing expected cash-market tickers: {', '.join(missing)}")
    if duplicates:
        raise ValidationError(
            f"multiple cash-market records for expected tickers: {', '.join(duplicates)}"
        )

    selected.sort(key=lambda row: (row["trade_date"], row["ticker"]))
    return selected, len(detail_records), generation_date, average_range_warnings


def write_csv(destination: Path, rows: list[dict[str, str]]) -> None:
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(destination)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract and validate a B3 COTAHIST ZIP, then emit selected rows as CSV."
    )
    parser.add_argument("zip_path", type=Path, help="path to a COTAHIST ZIP archive")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/cotahist"),
        help="directory for the extracted TXT and normalized CSV",
    )
    parser.add_argument(
        "--tickers",
        default=",".join(DEFAULT_TICKERS),
        help="comma-separated tickers required in the cash market (TPMERC=010)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    expected_tickers = tuple(
        dict.fromkeys(ticker.strip().upper() for ticker in args.tickers.split(",") if ticker.strip())
    )
    if not expected_tickers:
        print("ERROR: at least one expected ticker is required", file=sys.stderr)
        return 2

    try:
        source_file, data, digest = validate_archive(args.zip_path.resolve())
        rows, detail_count, generation_date, average_range_warnings = validate_and_select(
            data, source_file, expected_tickers
        )
        extracted_path = extract_preserving_source(args.output_dir, source_file, data)
        csv_path = args.output_dir / f"{Path(source_file).stem}.selected.csv"
        write_csv(csv_path, rows)
    except (OSError, zipfile.BadZipFile, ValidationError) as exc:
        print(f"VALIDATION FAILED: {exc}", file=sys.stderr)
        return 1

    print("VALIDATION PASSED")
    print(f"Archive: {args.zip_path.resolve()}")
    print(f"Extracted TXT: {extracted_path.resolve()}")
    print(f"Normalized CSV: {csv_path.resolve()}")
    print(f"SHA-256 (TXT): {digest}")
    print(f"Generation date: {generation_date}")
    print(f"Validated detail records: {detail_count}")
    print(f"Selected cash-market records: {len(rows)}")
    print("Expected ticker coverage: complete")
    print(
        "Average-price range warnings: "
        f"{average_range_warnings} (reported by B3 outside the daily high/low range)"
    )
    print("NOTE: COTAHIST prices are raw and not adjusted for corporate actions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
