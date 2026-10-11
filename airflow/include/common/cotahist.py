"""COTAHIST names, raw keys, and fixed-width field positions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime


ARCHIVE_PATTERN = re.compile(r"^COTAHIST_(?P<kind>[DA])(?P<period>\d{4}|\d{8})\.ZIP$")
RECORD_LENGTH = 245
NUMERIC_FIELDS = (
    (56, 69), (69, 82), (82, 95), (95, 108), (108, 121),
    (121, 134), (134, 147), (147, 152), (152, 170), (170, 188),
    (188, 201), (201, 202), (202, 210), (210, 217), (217, 230),
    (242, 245),
)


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
