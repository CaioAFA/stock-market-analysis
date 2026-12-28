from datetime import date, datetime, timezone
from decimal import Decimal

from include.swing_backtest.telegram_report import (
    ReportSignal,
    build_message,
    parse_reference_date,
    report_sections,
)
from include.swing_backtest import telegram_report


def _signal(price: str | None) -> ReportSignal:
    return ReportSignal(
        ticker="PETR4F",
        strategy="EMA_9_21_CROSSOVER",
        parameters={"reward_risk_multiplier": 2},
        signal_date=date(2026, 12, 22),
        signal_close_price=Decimal("10"),
        initial_stop_price=Decimal("9"),
        stop_reference_name="EMA 21",
        stop_reference_price=Decimal("9.1"),
        quote_price=None if price is None else Decimal(price),
        quote_collected_at=None if price is None else datetime(2026, 12, 23, tzinfo=timezone.utc),
    )


def test_reference_date_defaults_and_rejects_non_iso_or_future_dates():
    today = date(2026, 12, 23)
    assert parse_reference_date(None, today) == today
    assert parse_reference_date("2026-12-22", today) == date(2026, 12, 22)
    for value in ("2026/12/22", "2026-12-24", 20261222):
        try:
            parse_reference_date(value, today)
        except ValueError:
            pass
        else:
            raise AssertionError(f"{value!r} must be rejected")


def test_missing_signal_run_returns_none(monkeypatch):
    monkeypatch.setattr(telegram_report, "_fetch_rows", lambda *args: [])

    assert telegram_report.read_latest_signal_run(date(2026, 12, 22), lambda: None) is None


def test_missing_signal_run_sends_notice_without_reading_candidates(monkeypatch):
    from dags import swing_trade_telegram_report as dag_module

    sent = []
    monkeypatch.setattr(telegram_report, "read_latest_signal_run", lambda *args: None)
    monkeypatch.setattr(telegram_report, "send_message", lambda token, chat_id, message: sent.append(message))
    monkeypatch.setattr(dag_module, "required_setting", lambda name: name)

    def unexpected_read(*args):
        raise AssertionError("No candidates should be read when the signal run is missing")

    monkeypatch.setattr(telegram_report, "read_report_signals", unexpected_read)
    dag_module.prepare_and_send_report.function("2026-12-23")

    assert len(sent) == 1
    assert "No completed signal run" in sent[0]
    assert "2026-12-22" in sent[0]


def test_sections_are_ordered_by_exact_quote_status():
    above, below, missing = _signal("10"), _signal("9"), _signal(None)
    sections = report_sections((above, below, missing))
    assert sections[0][1] == (above,)
    assert sections[1][1] == (below,)
    assert sections[2][1] == (missing,)


def test_message_shows_snapshot_risk_target_and_chatgpt_link():
    message = build_message(_signal("10"), date(2026, 12, 23))
    assert "Itaú price snapshot" in message
    assert "Illustrative risk: 1.0000" in message
    assert "Illustrative target (2R): 12.0000" in message
    assert "chatgpt.com" in message
