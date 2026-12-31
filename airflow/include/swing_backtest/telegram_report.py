"""Build Telegram-ready swing-trade reports from persisted Snowflake data."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import html
import json
from pathlib import Path
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Iterable

import pandas as pd

from include.config import SNOWFLAKE_DATABASE


SIGNAL_RUN_TABLE = f"{SNOWFLAKE_DATABASE}.GOLD.SWING_TRADE_SIGNAL_RUN"
SIGNAL_TABLE = f"{SNOWFLAKE_DATABASE}.GOLD.SWING_TRADE_SIGNAL"
QUOTE_TABLE = f"{SNOWFLAKE_DATABASE}.SILVER.ITAU_FRACTIONAL_QUOTE"
INDICATOR_TABLE = f"{SNOWFLAKE_DATABASE}.GOLD.FCT_PRICE_TECHNICAL_INDICATOR"
TELEGRAM_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class ReportSignal:
    ticker: str
    strategy: str
    parameters: dict[str, object]
    signal_date: date
    signal_close_price: Decimal
    initial_stop_price: Decimal
    stop_reference_name: str
    stop_reference_price: Decimal
    quote_price: Decimal | None
    quote_collected_at: datetime | None

    @property
    def is_above_stop(self) -> bool | None:
        return None if self.quote_price is None else self.quote_price > self.initial_stop_price


@dataclass(frozen=True)
class SignalRun:
    dag_run_id: str
    signal_date: date
    candidate_count: int
    skipped_ticker_count: int


def parse_reference_date(value: object, today: date) -> date:
    """Parse an optional exact ISO report date, defaulting to ``today``."""
    if value is None:
        return today
    if not isinstance(value, str):
        raise ValueError("reference_date must be YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("reference_date must be YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError("reference_date must be YYYY-MM-DD")
    if parsed > today:
        raise ValueError("reference_date cannot be in the future")
    return parsed


def read_latest_signal_run(signal_date: date, connect: Callable[[], Any]) -> SignalRun | None:
    """Read the newest evaluation, or return None when no run was recorded."""
    rows = _fetch_rows(
        connect,
        f"""SELECT dag_run_id, signal_date, candidate_count, skipped_ticker_count
            FROM {SIGNAL_RUN_TABLE}
            WHERE signal_date = %s::DATE
            ORDER BY processed_at DESC, dag_run_id DESC LIMIT 1""",
        (signal_date,),
    )
    if not rows:
        return None
    run_id, stored_date, count, skipped = rows[0]
    return SignalRun(str(run_id), stored_date, int(count), int(skipped))


def read_report_signals(run: SignalRun, reference_date: date, connect: Callable[[], Any]) -> tuple[ReportSignal, ...]:
    """Read a signal batch and latest same-date Itaú quote by exact ticker."""
    rows = _fetch_rows(
        connect,
        f"""WITH quotes AS (
                SELECT ticker, current_price, collected_at_utc,
                       ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY collected_at_utc DESC, loaded_at_utc DESC) AS position
                FROM {QUOTE_TABLE}
                WHERE CONVERT_TIMEZONE('America/Sao_Paulo', collected_at_utc)::DATE = %s::DATE
            )
            SELECT signal.ticker, signal.strategy, TO_JSON(signal.parameters), signal.signal_date,
                   signal.signal_close_price, signal.initial_stop_price, signal.stop_reference_name,
                   signal.stop_reference_price, quote.current_price, quote.collected_at_utc
            FROM {SIGNAL_TABLE} signal
            LEFT JOIN quotes quote ON quote.ticker = signal.ticker AND quote.position = 1
            WHERE signal.dag_run_id = %s ORDER BY signal.ticker""",
        (reference_date, run.dag_run_id),
    )
    if len(rows) != run.candidate_count:
        raise ValueError(f"Signal run {run.dag_run_id} declares {run.candidate_count} candidates but has {len(rows)} rows")
    return tuple(_signal_from_row(row) for row in rows)


def read_indicator_history(ticker: str, signal_date: date, connect: Callable[[], Any]) -> pd.DataFrame:
    """Read six months of completed bars for an exact persisted ticker."""
    rows, columns = _fetch_rows_with_columns(
        connect,
        f"""SELECT ticker, trade_date, open_price, high_price, low_price, close_price,
                   ema_9_close, ema_21_close, wma_50_close, wma_200_close
            FROM {INDICATOR_TABLE}
            WHERE ticker = %s AND trade_date > DATEADD(month, -6, %s::DATE)
              AND trade_date <= %s::DATE ORDER BY trade_date""",
        (ticker, signal_date, signal_date),
    )
    frame = pd.DataFrame(rows, columns=columns)
    if frame.empty or pd.to_datetime(frame["trade_date"]).max().date() != signal_date:
        raise ValueError(f"Indicator history is missing for {ticker} through {signal_date}")
    return frame


def report_sections(signals: Iterable[ReportSignal]) -> tuple[tuple[str, tuple[ReportSignal, ...]], ...]:
    all_signals = tuple(signals)
    return (
        ("<b>Possible entries — currently above initial stop</b>", tuple(s for s in all_signals if s.is_above_stop)),
        ("<b>Discard / do not enter — at or below initial stop</b>", tuple(s for s in all_signals if s.is_above_stop is False)),
        ("<b>Quote unavailable — not classified</b>", tuple(s for s in all_signals if s.is_above_stop is None)),
    )


def build_message(signal: ReportSignal, reference_date: date) -> str:
    status = "Quote unavailable" if signal.is_above_stop is None else ("Currently above stop" if signal.is_above_stop else "At or below stop")
    lines = [
        f"<b>{html.escape(signal.ticker)} — {html.escape(status)}</b>",
        f"Strategy: {html.escape(signal.strategy.replace('_', ' ').title())}",
        f"Signal date: {signal.signal_date.isoformat()} | Reference date: {reference_date.isoformat()}",
        f"Initial stop: {signal.initial_stop_price:.4f} ({html.escape(signal.stop_reference_name)} {signal.stop_reference_price:.4f})",
        f"Signal close: {signal.signal_close_price:.4f}",
        f"Parameters: {html.escape(json.dumps(signal.parameters, sort_keys=True))}",
    ]
    if signal.quote_price is None:
        lines.append("Itaú quote: unavailable for this reference date")
    else:
        quote_time = signal.quote_collected_at.astimezone(timezone.utc)
        age = datetime.now(timezone.utc) - quote_time
        age_minutes = max(0, int(age.total_seconds() // 60))
        lines.append(f"Itaú price snapshot: {signal.quote_price:.4f} at {quote_time.isoformat()} ({age_minutes} minutes old)")
        if signal.is_above_stop:
            multiplier = _reward_risk_multiplier(signal.parameters)
            risk = signal.quote_price - signal.initial_stop_price
            target = signal.quote_price + risk * multiplier
            lines += [f"Illustrative risk: {risk:.4f} per share", f"Illustrative target ({multiplier:g}R): {target:.4f}"]
    prompt = _chatgpt_prompt(signal, reference_date)
    link = f"https://chatgpt.com/?{urllib.parse.urlencode({'q': prompt})}"
    lines.append(f'<a href="{html.escape(link, quote=True)}">Analyze in ChatGPT</a>')
    return "\n".join(lines)


def write_chart(signal: ReportSignal, history: pd.DataFrame, destination: Path) -> None:
    """Render a static Telegram chart from completed indicator bars."""
    import plotly.graph_objects as go

    figure = go.Figure(data=[go.Candlestick(
        x=history["trade_date"], open=history["open_price"], high=history["high_price"],
        low=history["low_price"], close=history["close_price"], name="Price",
    )])
    for column, label in (("ema_9_close", "EMA 9"), ("ema_21_close", "EMA 21"), ("wma_50_close", "WMA 50"), ("wma_200_close", "WMA 200")):
        figure.add_scatter(x=history["trade_date"], y=history[column], mode="lines", name=label)
    figure.add_hline(y=float(signal.initial_stop_price), line_dash="dot", line_color="red", annotation_text="Stop")
    if signal.quote_price is not None:
        figure.add_hline(y=float(signal.quote_price), line_dash="dash", line_color="blue", annotation_text="Itaú quote")
    if signal.is_above_stop:
        multiplier = _reward_risk_multiplier(signal.parameters)
        target = signal.quote_price + (signal.quote_price - signal.initial_stop_price) * multiplier
        figure.add_hline(y=float(target), line_dash="dot", line_color="green", annotation_text=f"Target {multiplier:g}R")
    figure.update_layout(title=f"{signal.ticker} — {signal.strategy.replace('_', ' ').title()}", xaxis_rangeslider_visible=False, width=1280, height=720, template="plotly_white")
    figure.write_image(destination, format="png", scale=1)


def temporary_chart_path(ticker: str) -> tuple[tempfile.TemporaryDirectory[str], Path]:
    directory = tempfile.TemporaryDirectory(prefix="swing-telegram-")
    return directory, Path(directory.name) / f"{ticker}.png"


def send_message(bot_token: str, chat_id: str, message: str) -> None:
    _telegram_json_request(bot_token, "sendMessage", {"chat_id": chat_id, "text": message, "parse_mode": "HTML"})


def send_chart(bot_token: str, chat_id: str, caption: str, image: Path) -> None:
    """Send a static chart as a Telegram photo with the trade message."""
    boundary = "----market-telegram-boundary"
    body = bytearray()
    for name, value in {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"}.items():
        body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{image.name}\"\r\nContent-Type: image/png\r\n\r\n".encode())
    body.extend(image.read_bytes())
    body.extend(f"\r\n--{boundary}--\r\n".encode())
    request = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/sendPhoto", data=bytes(body), headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST")
    _send_request(request)


def _signal_from_row(row: tuple[object, ...]) -> ReportSignal:
    try:
        parameters = json.loads(str(row[2]))
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Signal {row[0]} has invalid parameters") from exc
    if not isinstance(parameters, dict):
        raise ValueError(f"Signal {row[0]} parameters must be an object")
    return ReportSignal(
        ticker=str(row[0]), strategy=str(row[1]), parameters=parameters, signal_date=row[3],
        signal_close_price=Decimal(str(row[4])), initial_stop_price=Decimal(str(row[5])),
        stop_reference_name=str(row[6]), stop_reference_price=Decimal(str(row[7])),
        quote_price=None if row[8] is None else Decimal(str(row[8])), quote_collected_at=row[9],
    )


def _reward_risk_multiplier(parameters: dict[str, object]) -> Decimal:
    try:
        value = Decimal(str(parameters["reward_risk_multiplier"]))
    except (KeyError, ValueError) as exc:
        raise ValueError("Signal parameters lack a valid reward_risk_multiplier") from exc
    if value <= 0:
        raise ValueError("Signal reward_risk_multiplier must be positive")
    return value


def _chatgpt_prompt(signal: ReportSignal, reference_date: date) -> str:
    analysis = "The quote is unavailable, so do not classify entry eligibility."
    if signal.is_above_stop:
        multiplier = _reward_risk_multiplier(signal.parameters)
        risk = signal.quote_price - signal.initial_stop_price
        target = signal.quote_price + risk * multiplier
        analysis = f"Illustrative risk per share: {risk}; target at {multiplier}R: {target}."
    elif signal.quote_price is not None:
        analysis = "The saved quote is at or below the initial stop; do not treat this as an entry."
    return ("Review this B3 swing-trade candidate for research only. Do not provide personalized financial advice. "
            f"Ticker: {signal.ticker}. Strategy: {signal.strategy}. Signal date: {signal.signal_date}. "
            f"Reference date: {reference_date}. Itaú quote: {signal.quote_price}. Initial stop: {signal.initial_stop_price}. "
            f"Stop reference: {signal.stop_reference_name} at {signal.stop_reference_price}. {analysis} "
            f"Parameters: {json.dumps(signal.parameters, sort_keys=True)}. Explain risks, assumptions, and data gaps.")


def _fetch_rows(connect: Callable[[], Any], sql: str, parameters: tuple[object, ...]) -> list[tuple[object, ...]]:
    return _fetch_rows_with_columns(connect, sql, parameters)[0]


def _fetch_rows_with_columns(connect: Callable[[], Any], sql: str, parameters: tuple[object, ...]) -> tuple[list[tuple[object, ...]], list[str]]:
    connection = connect()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute(sql, parameters)
            return cursor.fetchall(), [column[0].lower() for column in cursor.description]
        finally:
            cursor.close()
    finally:
        connection.close()


def _telegram_json_request(bot_token: str, method: str, payload: dict[str, str]) -> None:
    request = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/{method}", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
    _send_request(request)


def _send_request(request: urllib.request.Request) -> None:
    try:
        with urllib.request.urlopen(request, timeout=TELEGRAM_TIMEOUT_SECONDS) as response:
            result: Any = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Telegram request returned HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError):
        raise RuntimeError("Telegram request failed") from None
    except json.JSONDecodeError:
        raise RuntimeError("Telegram request returned invalid JSON") from None
    if not isinstance(result, dict) or not result.get("ok"):
        raise RuntimeError("Telegram request returned an unsuccessful response")
