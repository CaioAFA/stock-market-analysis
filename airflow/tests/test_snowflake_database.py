"""Verify environment selection before any Snowflake operations run."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("value, expected", [("B3_MARKET", "B3_MARKET"), ("B3_MARKET_STAGING", "B3_MARKET_STAGING")])
def test_airflow_database_selection(value, expected):
    env = os.environ.copy()
    env.pop("MARKET_APP_SNOWFLAKE_DATABASE", None)
    env["PYTHONPATH"] = str(ROOT / "airflow")
    if value is not None:
        env["MARKET_APP_SNOWFLAKE_DATABASE"] = value

    result = subprocess.run(
        [sys.executable, "-c", "from include.config import SNOWFLAKE_DATABASE; print(SNOWFLAKE_DATABASE)"],
        env=env, capture_output=True, text=True, check=True,
    )
    assert result.stdout.strip() == expected


@pytest.mark.parametrize("value", ["", "staging"])
def test_airflow_rejects_invalid_database(value):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "airflow"), "MARKET_APP_SNOWFLAKE_DATABASE": value}
    result = subprocess.run([sys.executable, "-c", "import include.config"], env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "MARKET_APP_SNOWFLAKE_DATABASE must be" in result.stderr


@pytest.mark.parametrize("database", ["B3_MARKET", "B3_MARKET_STAGING"])
def test_bootstrap_renders_every_script_for_selected_database(tmp_path, database):
    snow = tmp_path / "snow"
    snow.write_text('#!/usr/bin/env bash\nwhile [[ $# -gt 0 ]]; do\n  if [[ "$1" == "--filename" ]]; then cat "$2" >> "$CAPTURE"; exit; fi\n  shift\ndone\nexit 1\n')
    snow.chmod(0o755)
    capture = tmp_path / "rendered.sql"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "CAPTURE": str(capture), "MARKET_APP_SNOWFLAKE_DATABASE": database}
    result = subprocess.run(["bash", str(ROOT / "scripts/bootstrap_snowflake.sh"), "test"], env=env, capture_output=True, text=True, check=True)
    expected = sorted(path.name for path in (ROOT / "infra/snowflake").glob("*.sql"))
    executed = [line.split(" against database ")[0].rsplit("/", 1)[-1] for line in result.stderr.splitlines() if line.startswith("Executing ")]
    assert executed == expected
    sql = capture.read_text()
    assert f"CREATE DATABASE IF NOT EXISTS {database};" in sql
    assert f"{database}.BRONZE.COTAHIST_LINE" in sql
    assert f"{database}.GOLD.SWING_TRADE_SIGNAL_RUN" in sql
    assert "{{MARKET_APP_SNOWFLAKE_DATABASE}}" not in sql
    assert "{{SNOWFLAKE_SQL_RUNNER}}" not in sql
    assert "B3_MARKET_INGEST_ROLE" in sql
    if database == "B3_MARKET_STAGING":
        assert "B3_MARKET." not in sql


def test_sql_runner_rejects_invalid_database(tmp_path):
    env = {**os.environ, "MARKET_APP_SNOWFLAKE_DATABASE": "B3_MARKET; DROP DATABASE B3_MARKET"}
    result = subprocess.run(["bash", str(ROOT / "scripts/snowflake_sql.sh"), "test", str(tmp_path / "unused.sql")], env=env, capture_output=True, text=True)
    assert result.returncode == 2
    assert "MARKET_APP_SNOWFLAKE_DATABASE must be" in result.stderr


def test_missing_database_is_rejected():
    env = os.environ.copy()
    env.pop("MARKET_APP_SNOWFLAKE_DATABASE", None)
    env["PYTHONPATH"] = str(ROOT / "airflow")
    config = subprocess.run([sys.executable, "-c", "import include.config"], env=env, capture_output=True, text=True)
    runner = subprocess.run(["bash", str(ROOT / "scripts/snowflake_sql.sh"), "test", "unused.sql"], env=env, capture_output=True, text=True)
    assert config.returncode != 0
    assert runner.returncode == 2
    assert "MARKET_APP_SNOWFLAKE_DATABASE" in config.stderr
    assert "MARKET_APP_SNOWFLAKE_DATABASE" in runner.stderr


def test_snowflake_templates_have_one_first_line_guard():
    for path in sorted((ROOT / "infra/snowflake").glob("*.sql")):
        lines = path.read_text().splitlines()
        assert lines[0] == "{{SNOWFLAKE_SQL_RUNNER}}", path
        assert lines[1].startswith("--"), path
        assert sum("{{SNOWFLAKE_SQL_RUNNER}}" in line for line in lines) == 1, path


def test_runner_executes_every_file_in_order_and_stops_on_failure(tmp_path):
    snow = tmp_path / "snow"
    snow.write_text('#!/usr/bin/env bash\nprintf "call\\n" >> "$CALLS"\nif [[ $(wc -l < "$CALLS") -eq 2 ]]; then exit 42; fi\n')
    snow.chmod(0o755)
    calls = tmp_path / "calls"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "CALLS": str(calls), "MARKET_APP_SNOWFLAKE_DATABASE": "B3_MARKET_STAGING"}
    result = subprocess.run(["bash", str(ROOT / "scripts/snowflake_sql.sh"), "test"], env=env, capture_output=True, text=True)
    assert result.returncode == 42
    assert calls.read_text().splitlines() == ["call", "call"]
    assert result.stderr.index("bootstrap.sql") < result.stderr.index("bronze.sql")
    assert "swing_strategy.sql" not in result.stderr


def test_runner_executes_only_requested_file(tmp_path):
    snow = tmp_path / "snow"
    snow.write_text('#!/usr/bin/env bash\nwhile [[ $# -gt 0 ]]; do\n  if [[ "$1" == "--filename" ]]; then cat "$2" > "$CAPTURE"; exit; fi\n  shift\ndone\nexit 1\n')
    snow.chmod(0o755)
    capture = tmp_path / "rendered.sql"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "CAPTURE": str(capture), "MARKET_APP_SNOWFLAKE_DATABASE": "B3_MARKET_STAGING"}
    sql_file = ROOT / "infra/snowflake/swing_trade_signal_run.sql"
    subprocess.run(["bash", str(ROOT / "scripts/snowflake_sql.sh"), "test", str(sql_file)], env=env, capture_output=True, text=True, check=True)
    sql = capture.read_text()
    assert "B3_MARKET_STAGING.GOLD.SWING_TRADE_SIGNAL_RUN" in sql
    assert "{{SNOWFLAKE_SQL_RUNNER}}" not in sql
    assert "CREATE WAREHOUSE" not in sql
