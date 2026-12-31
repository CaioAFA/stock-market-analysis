"""Collect current fractional-market prices from Itaú Corretora."""

from __future__ import annotations

import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from typing import Any, Callable, Iterable

from include.common.connections import connect_snowflake
from include.config import SNOWFLAKE_DATABASE
from include.swing_backtest.strategy_history import STRATEGY_HISTORY_TABLE


LOGGER = logging.getLogger(__name__)
SOURCE_NAME = "itau_corretora"
SOURCE_HOST = "www.itaucorretora.com.br"
QUOTE_TABLE = f"{SNOWFLAKE_DATABASE}.SILVER.ITAU_FRACTIONAL_QUOTE"
HTTP_TIMEOUT_SECONDS = 30
MAX_RESPONSE_BYTES = 2_000_000


class QuoteSourceError(ValueError):
    """An Itaú response cannot safely become a current-price observation."""


@dataclass(frozen=True)
class FractionalQuote:
    ticker: str
    source_url: str
    current_price: Decimal
    collected_at_utc: datetime


def read_fractional_tickers(connect: Callable[[], Any] = connect_snowflake) -> tuple[str, ...]:
    """Return current strategy tickers in their fractional-market form."""
    connection = connect()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute(f"SELECT ticker FROM {STRATEGY_HISTORY_TABLE} WHERE is_latest ORDER BY ticker")
            selected_tickers = tuple(str(row[0]).upper() for row in cursor.fetchall())
        finally:
            cursor.close()
    finally:
        connection.close()
    if not selected_tickers:
        raise QuoteSourceError("Strategy history has no current tickers")
    if len(set(selected_tickers)) != len(selected_tickers):
        raise QuoteSourceError("Strategy history has duplicate current tickers")
    if any(not re.fullmatch(r"[A-Z]{4}\d{1,2}(?:F)?", ticker) for ticker in selected_tickers):
        raise QuoteSourceError("A current strategy ticker is not supported for Itaú fractional quotes")
    fractional_tickers = tuple(ticker if ticker.endswith("F") else f"{ticker}F" for ticker in selected_tickers)
    if len(set(fractional_tickers)) != len(fractional_tickers):
        raise QuoteSourceError("Current strategy tickers resolve to duplicate fractional symbols")
    return fractional_tickers


def source_url(ticker: str) -> str:
    """Return the Finder URL for an exact fractional ticker."""
    return "https://%s/Finder/Finder/?%s" % (
        SOURCE_HOST, urllib.parse.urlencode({"stock": ticker, "type": "stock"}),
    )


def fetch_current_price(ticker: str) -> FractionalQuote:
    """Fetch and parse one exact ticker's displayed current price with retries."""
    if not re.fullmatch(r"[A-Z]{4}\d{1,2}F", ticker):
        raise QuoteSourceError(f"Unsupported fractional ticker {ticker!r}")
    url = source_url(ticker)
    request = urllib.request.Request(url, headers={"User-Agent": "market-research-quote-collector/1.0"})
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
                if response.status != 200:
                    raise QuoteSourceError(f"Itaú Corretora returned HTTP {response.status} for {ticker}")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if not raw or len(raw) > MAX_RESPONSE_BYTES:
                raise QuoteSourceError(f"Invalid Itaú response size for {ticker}")
            parser = _FractionalPriceParser()
            parser.feed(raw.decode("utf-8", errors="replace"))
            actual_ticker = " ".join(parser.ticker.split()).upper()
            if actual_ticker != ticker:
                raise QuoteSourceError(f"Expected {ticker}, received {actual_ticker or 'no fractional ticker'}")
            try:
                price = Decimal("".join(parser.price.split()).replace(".", "").replace(",", "."))
            except InvalidOperation as error:
                raise QuoteSourceError(f"Invalid Itaú current price for {ticker}") from error
            if price <= 0:
                raise QuoteSourceError(f"Invalid Itaú current price for {ticker}")
            return FractionalQuote(ticker, url, price, datetime.now(timezone.utc))
        except QuoteSourceError:
            raise
        except (OSError, urllib.error.URLError) as error:
            last_error = error
            LOGGER.warning("Itaú request %s of 3 failed for %s", attempt + 1, ticker)
            if attempt < 2:
                time.sleep(2**attempt)
    raise QuoteSourceError(f"Itaú request failed for {ticker}") from last_error


def persist_quotes(quotes: Iterable[FractionalQuote], dag_run_id: str, connect: Callable[[], Any] = connect_snowflake) -> int:
    """Atomically replace one DAG run's current-price observations."""
    rows = tuple(quotes)
    connection = connect()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute("BEGIN")
            try:
                cursor.execute(f"DELETE FROM {QUOTE_TABLE} WHERE dag_run_id = %s", (dag_run_id,))
                for quote in rows:
                    cursor.execute(
                        f"INSERT INTO {QUOTE_TABLE} (dag_run_id, ticker, source_name, source_url, current_price, collected_at_utc, loaded_at_utc) SELECT %s, %s, %s, %s, %s, TO_TIMESTAMP_TZ(%s), CONVERT_TIMEZONE('UTC', CURRENT_TIMESTAMP())",
                        (dag_run_id, quote.ticker, SOURCE_NAME, quote.source_url, quote.current_price, quote.collected_at_utc.isoformat()),
                    )
                cursor.execute("COMMIT")
            except Exception:
                cursor.execute("ROLLBACK")
                raise
        finally:
            cursor.close()
    finally:
        connection.close()
    return len(rows)


class _FractionalPriceParser(HTMLParser):
    """Read only Itaú's exact ``stock-fractional`` code and price panels."""

    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.in_fractional = self.in_strong = False
        self.capture = ""
        self.ticker = self.price = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "div" and values.get("id") == "stock-fractional":
            self.in_fractional, self.depth = True, 1
            return
        if self.in_fractional:
            if tag == "div":
                self.depth += 1
            classes = set((values.get("class") or "").split())
            if "cod" in classes:
                self.capture = "ticker"
            elif "preco" in classes:
                self.capture = "price"
            if tag == "strong" and self.capture:
                self.in_strong = True

    def handle_endtag(self, tag: str) -> None:
        if self.in_fractional:
            if tag == "div":
                self.depth -= 1
            if tag == "div" and self.depth == 0:
                self.in_fractional = self.in_strong = False
                self.capture = ""
            elif tag == "strong":
                self.in_strong = False

    def handle_data(self, data: str) -> None:
        if self.in_fractional and self.capture == "ticker" and self.in_strong:
            self.ticker += data
        if self.in_fractional and self.capture == "price" and self.in_strong:
            self.price += data
