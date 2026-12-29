"""Send Telegram charts for completed swing-trade candidate evaluations."""

from __future__ import annotations

from datetime import date
import logging

import pendulum
from airflow.exceptions import AirflowSkipException
from airflow.sdk import dag, get_current_context, task

from include.alerts import notify_dag_failure
from include.config import DEFAULT_TIME_ZONE
from include.market_calendar import is_trading_day, previous_trading_day
from include.oci_vault import get_secret


LOGGER = logging.getLogger(__name__)


@task
def validate_reference_date() -> str:
    """Return a checked B3 trading-session date for the report task."""
    from include.swing_backtest.telegram_report import parse_reference_date

    context = get_current_context()
    today = pendulum.now(DEFAULT_TIME_ZONE).date()
    reference_date = parse_reference_date((context["dag_run"].conf or {}).get("reference_date"), today)
    if not is_trading_day(reference_date):
        raise AirflowSkipException(f"{reference_date} is not a B3 trading session")
    return reference_date.isoformat()


@task(retries=0)
def prepare_and_send_report(reference_date_value: str) -> None:
    """Preflight then deliver a checked report date in message order."""
    from include.common.connections import connect_snowflake
    from include.swing_backtest.telegram_report import (build_message, read_indicator_history, read_latest_signal_run, read_report_signals, report_sections, send_chart, send_message, temporary_chart_path, write_chart)

    reference_date = date.fromisoformat(reference_date_value)
    signal_date = previous_trading_day(reference_date)
    signal_run = read_latest_signal_run(signal_date, connect_snowflake)
    bot_token, chat_id = get_secret("TELEGRAM_BOT_TOKEN"), get_secret("TELEGRAM_CHAT_ID")
    if signal_run is None:
        send_message(
            bot_token,
            chat_id,
            f"<b>Swing report — {reference_date.isoformat()}</b>\n"
            f"No completed signal run was recorded for {signal_date.isoformat()}. "
            "Run the swing_trade_signal DAG for that date before requesting this report.",
        )
        LOGGER.info("Sent missing signal run notice for %s", signal_date)
        return

    signals = read_report_signals(signal_run, reference_date, connect_snowflake)
    sections = report_sections(signals)
    prepared: dict[str, tuple[object, object, object, str]] = {}
    try:
        for _, section_signals in sections:
            for signal in section_signals:
                history = read_indicator_history(signal.ticker, signal.signal_date, connect_snowflake)
                directory, chart_path = temporary_chart_path(signal.ticker)
                try:
                    write_chart(signal, history, chart_path)
                    message = build_message(signal, reference_date)
                except Exception:
                    directory.cleanup()
                    raise
                prepared[signal.ticker] = (signal, directory, chart_path, message)

        send_message(bot_token, chat_id, f"<b>Swing report — {reference_date.isoformat()}</b>\nSignals from {signal_date.isoformat()}: {signal_run.candidate_count}; skipped tickers: {signal_run.skipped_ticker_count}.")
        for title, section_signals in sections:
            send_message(bot_token, chat_id, title)
            if not section_signals:
                send_message(bot_token, chat_id, "None.")
                continue
            for signal in section_signals:
                _, _, chart_path, message = prepared[signal.ticker]
                send_message(bot_token, chat_id, message)
                send_chart(bot_token, chat_id, f"{signal.ticker} chart", chart_path)
    finally:
        for _, directory, _, _ in prepared.values():
            directory.cleanup()
    LOGGER.info("Sent swing report for %s using signal run %s", reference_date, signal_run.dag_run_id)


@dag(
    dag_id="swing_trade_telegram_report",
    description="Send current-price swing trade candidate reports to Telegram",
    start_date=pendulum.datetime(2026, 12, 23, tz=DEFAULT_TIME_ZONE),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    on_failure_callback=notify_dag_failure,
    tags=["b3", "swing", "telegram", "chatgpt"],
)
def swing_trade_telegram_report() -> None:
    prepare_and_send_report(validate_reference_date())


swing_trade_telegram_report()
