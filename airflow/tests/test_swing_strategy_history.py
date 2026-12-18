from datetime import date

import pytest

from include.swing_backtest.strategy_history import (
    SelectedStrategy,
    StrategySelection,
    persist_selections,
)


class Cursor:
    def __init__(self, current=()):
        self.current = current
        self.commands = []
        self._result = []

    def execute(self, statement, parameters=None):
        self.commands.append((" ".join(statement.split()), parameters))
        if "SELECT ticker, latest_trade_date" in statement:
            self._result = []
        elif "HAVING COUNT(*) > 1" in statement:
            self._result = []
        elif "SELECT ticker, strategy, TO_JSON(parameters)" in statement:
            self._result = self.current

    def fetchone(self):
        return self._result[0] if self._result else None

    def fetchall(self):
        return self._result

    def close(self):
        pass


class Connection:
    def __init__(self, cursor):
        self.cursor_value = cursor
        self.closed = False

    def cursor(self):
        return self.cursor_value

    def close(self):
        self.closed = True


def selection():
    return StrategySelection(
        ticker="PETR4F",
        strategy=SelectedStrategy.EMA_9_21_CROSSOVER,
        parameters={"reward_risk_multiplier": 2.0, "trailing_stop_fraction": 0.1},
        raw_profit=120.5,
        profit=140.5,
    )


def test_unchanged_strategy_and_parameters_do_not_insert_a_version():
    item = selection()
    cursor = Cursor([(item.ticker, item.strategy.value, item.parameters_json)])
    connection = Connection(cursor)

    assert persist_selections((item,), date(2026, 1, 5), lambda: connection) == 0

    assert not any("INSERT INTO B3_MARKET.GOLD.SWING_STRATEGY_HISTORY" in sql for sql, _ in cursor.commands)
    assert any(sql == "COMMIT" for sql, _ in cursor.commands)


def test_changed_parameters_supersede_and_append_a_version():
    cursor = Cursor([])
    connection = Connection(cursor)

    assert persist_selections((selection(),), date(2026, 1, 5), lambda: connection) == 1

    commands = [sql for sql, _ in cursor.commands]
    assert any("SET is_latest = FALSE" in sql for sql in commands)
    assert any("INSERT INTO B3_MARKET.GOLD.SWING_STRATEGY_HISTORY" in sql for sql in commands)
    assert any("MERGE INTO B3_MARKET.GOLD.SWING_STRATEGY_PROCESSING_WATERMARK" in sql for sql in commands)


def test_rejects_duplicate_ticker_in_one_write():
    with pytest.raises(ValueError, match="each ticker only once"):
        persist_selections((selection(), selection()), date(2026, 1, 5), lambda: None)
