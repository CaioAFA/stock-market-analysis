"""COTAHIST names, raw keys, and fixed-width field positions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final


ARCHIVE_PATTERN = re.compile(r"^COTAHIST_(?P<kind>[DA])(?P<period>\d{4}|\d{8})\.ZIP$")
RECORD_LENGTH = 245
NUMERIC_FIELDS = (
    (56, 69), (69, 82), (82, 95), (95, 108), (108, 121),
    (121, 134), (134, 147), (147, 152), (152, 170), (170, 188),
    (188, 201), (201, 202), (202, 210), (210, 217), (217, 230),
    (242, 245),
)


FixedWidthField = tuple[str, int, int]

HEADER_FIELDS: Final[tuple[FixedWidthField, ...]] = (
    ("archive_identifier_raw", 2, 15),
    ("source_organization_raw", 15, 23),
    ("generation_date_raw", 23, 31),
)
TRAILER_FIELDS: Final[tuple[FixedWidthField, ...]] = (
    *HEADER_FIELDS,
    ("declared_detail_count_raw", 31, 42),
)
DETAIL_FIELDS: Final[tuple[FixedWidthField, ...]] = (
    ("trade_date_raw", 2, 10),
    ("bdi_code_raw", 10, 12),
    ("ticker_raw", 12, 24),
    ("market_type_raw", 24, 27),
    ("issuer_name_raw", 27, 39),
    ("security_specification_raw", 39, 49),
    ("term_raw", 49, 52),
    ("reference_currency_raw", 52, 56),
    ("open_price_raw", 56, 69),
    ("high_price_raw", 69, 82),
    ("low_price_raw", 82, 95),
    ("average_price_raw", 95, 108),
    ("close_price_raw", 108, 121),
    ("best_bid_price_raw", 121, 134),
    ("best_ask_price_raw", 134, 147),
    ("trade_count_raw", 147, 152),
    ("traded_quantity_raw", 152, 170),
    ("traded_volume_raw", 170, 188),
    ("exercise_price_raw", 188, 201),
    ("option_indicator_raw", 201, 202),
    ("maturity_date_raw", 202, 210),
    ("quotation_factor_raw", 210, 217),
    ("exercise_price_points_raw", 217, 230),
    ("isin_raw", 230, 242),
    ("distribution_number_raw", 242, 245),
)
COTAHIST_LINE_FIELD_NAMES: Final[tuple[str, ...]] = tuple(
    dict.fromkeys(
        field[0]
        for fields in (HEADER_FIELDS, TRAILER_FIELDS, DETAIL_FIELDS)
        for field in fields
    )
)
COTAHIST_FIELDS_BY_RECORD_TYPE: Final[dict[str, tuple[FixedWidthField, ...]]] = {
    "00": HEADER_FIELDS,
    "01": DETAIL_FIELDS,
    "99": TRAILER_FIELDS,
}


SELECTED_TICKERS = frozenset({
    "ITUB4", "BBDC4", "BBAS3", "BPAC11", "PETR4", "PRIO3", "BRAV3", "VBBR3",
    "AXIA3", "EQTL3", "SBSP3", "CPLE3", "VALE3", "EMBJ3", "WEGE3", "CSNA3",
    "ABEV3", "RENT3", "LREN3", "MGLU3", "BOVA11",
})


@dataclass(frozen=True)
class ArchivePeriod:
    """The year and optional trade date encoded in a COTAHIST archive name."""

    year: int
    trade_date: date | None


def daily_B3_archive_name(trade_date: date) -> str:
    """Return the B3 daily archive name for ``trade_date``."""
    return f"COTAHIST_D{trade_date:%d%m%Y}.ZIP"


def parse_archive_name(name: str) -> ArchivePeriod:
    """Parse a daily or annual COTAHIST archive name into its period."""
    match = ARCHIVE_PATTERN.fullmatch(name)

    if not match:
        raise ValueError(f"unsupported COTAHIST archive name: {name}")

    period = match.group("period")

    if match.group("kind") == "A":
        if len(period) != 4:
            raise ValueError(f"invalid annual archive name: {name}")

        return ArchivePeriod(year=int(period), trade_date=None)

    if len(period) != 8:
        raise ValueError(f"invalid daily archive name: {name}")

    try:
        trade_date = datetime.strptime(period, "%d%m%Y").date()
    except ValueError as exc:
        raise ValueError(f"invalid daily archive date: {name}") from exc

    return ArchivePeriod(year=trade_date.year, trade_date=trade_date)


def raw_key(name: str) -> str:
    """Return the immutable raw S3 key for a COTAHIST archive name."""
    period = parse_archive_name(name)

    if period.trade_date:
        return f"raw/b3/cotahist/granularity=daily/trade_date={period.trade_date}/{name}"

    return f"raw/b3/cotahist/granularity=annual/year={period.year}/{name}"


def decode_source_record(record: bytes) -> str:
    """Decode one line-ending-free COTAHIST record without shifting fields."""
    try:
        return record.decode("utf-8")
    except UnicodeDecodeError:
        return record.decode("latin-1")


def parse_source_fields(record: str) -> dict[str, str | None]:
    """Return lossless fixed-width fields for one validated COTAHIST record.

    Every returned value is an untrimmed source slice; fields not applicable to
    the record type are ``None``. For example, a detail ticker remains exactly
    12 characters wide, including any source padding.
    """
    if len(record) != RECORD_LENGTH:
        raise ValueError(f"expected {RECORD_LENGTH}-character record; found {len(record)}")

    parsed: dict[str, str | None] = dict.fromkeys(COTAHIST_LINE_FIELD_NAMES)
    for name, start, end in COTAHIST_FIELDS_BY_RECORD_TYPE.get(record[:2], ()):
        parsed[name] = record[start:end]

    return parsed
