"""Run the notebook's swing research reports manually against Snowflake."""

from __future__ import annotations

import logging
from pathlib import Path

import pendulum
from airflow.sdk import dag, get_current_context, task

from include.alerts import notify_dag_failure
from include.config import DEFAULT_TIME_ZONE, SNOWFLAKE_DATABASE


@task
def build_reports() -> None:
    """Read the three-year window and write reports to the persistent logs volume."""
    import pandas as pd

    from include.common.connections import connect_snowflake
    from include.swing_backtest.research import (
        BASELINE_REWARD_RISK_MULTIPLIER,
        all_simulated_trades,
        best_strategy_trades,
        strategy_sweep_frame,
        top_three_strategies,
        write_strategy_ranking_report,
        write_trade_charts,
    )

    context = get_current_context()
    conf = context["dag_run"].conf or {}
    if not isinstance(conf.get("trade_date"), str):
        raise ValueError("Provide trade_date as YYYY-MM-DD in the DAG run configuration")

    from datetime import date

    end = date.fromisoformat(conf["trade_date"])
    if end.isoformat() != conf["trade_date"]:
        raise ValueError("trade_date must be YYYY-MM-DD")

    connection = connect_snowflake()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute(
                "SELECT ticker, trade_date, open_price, high_price, low_price, close_price, "
                "ema_9_close, ema_21_close, wma_50_close, wma_200_close "
                f"FROM {SNOWFLAKE_DATABASE}.GOLD.FCT_PRICE_TECHNICAL_INDICATOR "
                "WHERE trade_date > DATEADD(year, -3, %s::date) AND trade_date <= %s::date "
                "ORDER BY ticker, trade_date",
                (end.isoformat(), end.isoformat()),
            )
            frame = pd.DataFrame(cursor.fetchall(), columns=[column[0].lower() for column in cursor.description])
        finally:
            cursor.close()
    finally:
        connection.close()

    if frame.empty or pd.to_datetime(frame["trade_date"]).max().date() != end:
        raise ValueError(f"Gold indicator data is missing for {end}")

    output = Path("/opt/airflow/logs/swing_research") / end.isoformat()
    rankings = top_three_strategies(strategy_sweep_frame(frame))
    write_strategy_ranking_report(output / "strategy_ranking.html", rankings)
    write_trade_charts(output / "all_trades.html", all_simulated_trades(frame, BASELINE_REWARD_RISK_MULTIPLIER))
    write_trade_charts(output / "best_strategy_trades.html", best_strategy_trades(frame, rankings))
    logging.info("Wrote research reports to %s", output)


@dag(
    dag_id="swing_strategy_research",
    start_date=pendulum.datetime(2025, 1, 1, tz=DEFAULT_TIME_ZONE),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    on_failure_callback=notify_dag_failure,
    tags=["b3", "research", "swing"],
)
def swing_strategy_research() -> None:
    """Build the existing manually triggered report workflow."""
    build_reports()


swing_strategy_research()
