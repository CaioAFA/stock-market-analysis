"""Reusable swing backtest sweep and interactive research reports."""

from __future__ import annotations

from dataclasses import replace
from html import escape
import logging
from pathlib import Path
import sys

import pandas as pd
import plotly.graph_objects as go
from plotly.io import to_html

LOGGER = logging.getLogger(__name__)

# PROJECT_ROOT = Path.cwd()
# if not (PROJECT_ROOT / 'swing_backtest').is_dir():
#     PROJECT_ROOT = PROJECT_ROOT.parent

# if str(PROJECT_ROOT) not in sys.path:
#     sys.path.insert(0, str(PROJECT_ROOT))

from . import (
    BacktestConfig,
    CommissionModel,
    Ema921CrossoverStrategy,
    Ema921CrossoverWithWmaRegimeStrategy,
    MeanReversionToEma21Strategy,
    MovingAverageSupportStopLoss,
    RiskRewardTarget,
    SimulatedTrade,
    Strategy,
    TimeLimit,
    TrailingStop,
    TrendAlignmentStrategy,
    TrendPullbackToEma21Strategy,
    Wma50200CrossoverStrategy,
)


MAX_HOLDING_SESSIONS = 60
REWARD_RISK_MULTIPLIERS = tuple(multiplier / 10 for multiplier in range(10, 31))
BASELINE_REWARD_RISK_MULTIPLIER = 2.0
MA_STOP_BUFFER_FRACTION = 0.01
TRAILING_STOP_FRACTION = 0.10
CHART_CONTEXT_BARS = 10
TRADING_ZONE_COLOR = 'rgba(37, 99, 235, 0.18)'
IDLE_CASH_ANNUAL_RATE = 0.10
CONFIG = BacktestConfig(initial_capital=10_000, allocation_fraction=1.0, commission=CommissionModel(rate_per_side=0.0005))
IDLE_CASH_CONFIG = replace(CONFIG, idle_cash_annual_rate=IDLE_CASH_ANNUAL_RATE)


def read_gold_export(path: Path) -> pd.DataFrame:
    """Read a Gold-model CSV export with normalized column names."""

    market_data = pd.read_csv(path)
    market_data.columns = market_data.columns.str.strip().str.lower()
    return market_data


def configured_strategies(reward_risk_multiplier: float) -> tuple[Strategy, ...]:
    """Return the strategies configured for one reward/risk target."""

    ema_21_stop = MovingAverageSupportStopLoss('ema_21_close', MA_STOP_BUFFER_FRACTION)
    wma_50_stop = MovingAverageSupportStopLoss('wma_50_close', MA_STOP_BUFFER_FRACTION)
    wma_200_stop = MovingAverageSupportStopLoss('wma_200_close', MA_STOP_BUFFER_FRACTION)
    exit_rules = (
        RiskRewardTarget(reward_risk_multiplier),
        TrailingStop(TRAILING_STOP_FRACTION),
        TimeLimit(MAX_HOLDING_SESSIONS),
    )
    return (
        Ema921CrossoverStrategy(ema_21_stop, exit_rules),
        Ema921CrossoverWithWmaRegimeStrategy(ema_21_stop, exit_rules),
        Wma50200CrossoverStrategy(wma_200_stop, exit_rules),
        TrendAlignmentStrategy(ema_21_stop, exit_rules),
        TrendPullbackToEma21Strategy(wma_50_stop, exit_rules),
        MeanReversionToEma21Strategy(wma_50_stop, exit_rules),
    )


def trade_row(trade: SimulatedTrade) -> dict[str, object]:
    """Turn one simulated position into a printable report row."""

    return {
        'ticker': trade.ticker,
        'strategy': trade.strategy_name,
        'status': 'closed' if trade.is_closed else 'open',
        'entry signal': trade.market_data.iloc[trade.entry_signal_index]['trade_date'].date().isoformat(),
        'entry date': trade.entry_date.date().isoformat(),
        'entry price': round(trade.entry_price, 2),
        'shares': trade.shares,
        'exit signal': (
            trade.market_data.iloc[trade.exit_signal_index]['trade_date'].date().isoformat()
            if trade.exit_signal_index is not None
            else ''
        ),
        'exit date': trade.exit_date.date().isoformat() if trade.exit_date is not None else '',
        'exit price': round(trade.exit_price, 2) if trade.exit_price is not None else '',
        'exit reason': trade.exit_reason or '',
        'holding sessions': trade.holding_sessions if trade.holding_sessions is not None else '',
        'net P/L': round(trade.net_pnl, 2) if trade.net_pnl is not None else '',
        'net return %': round(trade.net_return_pct, 2) if trade.net_return_pct is not None else '',
    }


def all_simulated_trades(
    market_data: pd.DataFrame, reward_risk_multiplier: float
) -> tuple[SimulatedTrade, ...]:
    """Run every strategy for every ticker at one reward/risk target."""

    trades: list[SimulatedTrade] = []
    for _, ticker_data in market_data.groupby('ticker', sort=True):
        for strategy in configured_strategies(reward_risk_multiplier):
            result = strategy.backtest(ticker_data.reset_index(drop=True), CONFIG)
            trades.extend(result.trades)

    return tuple(trades)


def best_strategy_trades(
    market_data: pd.DataFrame, ticker_rankings: pd.DataFrame
) -> tuple[SimulatedTrade, ...]:
    """Run each ticker's historically top-ranked strategy and reward/risk target."""

    if ticker_rankings.empty:
        return ()

    best_rankings = ticker_rankings.loc[ticker_rankings['rank'] == 1]
    trades: list[SimulatedTrade] = []
    for ticker, ticker_data in market_data.groupby('ticker', sort=True):
        best_ranking = best_rankings.loc[best_rankings['ticker'] == str(ticker)]
        if best_ranking.empty:
            raise ValueError(f'No top-ranked strategy found for {ticker}.')

        strategy_name = str(best_ranking.iloc[0]['strategy'])
        reward_risk_multiplier = float(best_ranking.iloc[0]['reward/risk'])
        for strategy in configured_strategies(reward_risk_multiplier):
            if strategy.name != strategy_name:
                continue

            result = strategy.backtest(ticker_data.reset_index(drop=True), CONFIG)
            trades.extend(result.trades)
            break
        else:
            raise ValueError(f'Configured strategy not found: {strategy_name}.')

    return tuple(trades)


def all_trades_frame(trades: tuple[SimulatedTrade, ...]) -> pd.DataFrame:
    """Return a printable summary for simulated positions."""

    if not trades:
        return pd.DataFrame()

    return pd.DataFrame([trade_row(trade) for trade in trades]).sort_values(
        ['ticker', 'strategy', 'entry date'],
        ignore_index=True,
    )


def annualized_profit_pct(
    initial_capital: float, ending_capital: float, market_data: pd.DataFrame
) -> float:
    """Return the compound annualized realized return for one backtest period."""

    first_trade_date = pd.Timestamp(market_data.iloc[0]['trade_date'])
    last_trade_date = pd.Timestamp(market_data.iloc[-1]['trade_date'])
    elapsed_years = (last_trade_date - first_trade_date).days / 365.25
    if elapsed_years <= 0:
        return 0.0

    return ((ending_capital / initial_capital) ** (1 / elapsed_years) - 1) * 100


def strategy_sweep_frame(market_data: pd.DataFrame) -> pd.DataFrame:
    """Return every ticker/strategy/reward-risk combination and realized metrics."""

    return _strategy_sweep_frame(market_data, include_idle_cash=False)


def cash_inclusive_strategy_sweep_frame(market_data: pd.DataFrame) -> pd.DataFrame:
    """Return sweep metrics including returns earned while the account is flat."""

    return _strategy_sweep_frame(market_data, include_idle_cash=True)


def _strategy_sweep_frame(market_data: pd.DataFrame, include_idle_cash: bool) -> pd.DataFrame:
    """Run the configured grid, optionally retaining idle-cash account results."""

    rows: list[dict[str, object]] = []
    grouped = market_data.groupby('ticker', sort=True)
    total_tickers = grouped.ngroups
    for ticker_number, (ticker, ticker_data) in enumerate(grouped, start=1):
        if include_idle_cash:
            LOGGER.info('Starting ticker %s (%s/%s), bars=%s', ticker, ticker_number, total_tickers, len(ticker_data))

        ticker_data = ticker_data.reset_index(drop=True)
        start_count = len(rows)
        for reward_risk_multiplier in REWARD_RISK_MULTIPLIERS:
            for strategy in configured_strategies(reward_risk_multiplier):
                result = strategy.backtest(ticker_data, CONFIG)
                idle_cash_result = strategy.backtest(ticker_data, IDLE_CASH_CONFIG)
                row: dict[str, object] = {
                    'ticker': str(ticker),
                    'strategy': strategy.name,
                    'reward/risk': reward_risk_multiplier,
                    'total trades': len(result.closed_trades),
                    'trades won': result.win_count,
                    'trades lost': result.loss_count,
                    'win %': result.win_rate * 100,
                    'profit': result.realized_ending_capital - result.initial_capital,
                    'profit %': result.realized_return_pct,
                    'profit / year %': annualized_profit_pct(
                        result.initial_capital, result.realized_ending_capital, ticker_data
                    ),
                    'profit / year (no stopped money) %': annualized_profit_pct(
                        idle_cash_result.initial_capital,
                        idle_cash_result.realized_ending_capital,
                        ticker_data,
                    ),
                    'trade days': sum(
                        trade.holding_sessions + 1
                        for trade in result.closed_trades
                        if trade.holding_sessions is not None
                    ),
                }
                if include_idle_cash:
                    row['cash-inclusive profit'] = (
                        idle_cash_result.realized_ending_capital - idle_cash_result.initial_capital
                    )
                    row['cash-inclusive profit %'] = idle_cash_result.realized_return_pct
                    row['cash-inclusive total trades'] = len(idle_cash_result.closed_trades)
                    row['cash-inclusive trades won'] = idle_cash_result.win_count
                    row['cash-inclusive trades lost'] = idle_cash_result.loss_count
                    row['cash-inclusive win %'] = idle_cash_result.win_rate * 100

                rows.append(row)

        if include_idle_cash:
            LOGGER.info('Finished ticker %s (%s/%s), combinations=%s', ticker, ticker_number, total_tickers, len(rows) - start_count)

    return pd.DataFrame(rows)


def top_three_strategies(sweep_results: pd.DataFrame) -> pd.DataFrame:
    """Rank the three most profitable strategy/parameter pairs for each ticker."""

    if sweep_results.empty:
        return sweep_results

    ranked = sweep_results.sort_values(
        ['ticker', 'profit', 'win %', 'trades won', 'reward/risk', 'strategy'],
        ascending=[True, False, False, False, True, True],
        ignore_index=True,
    )
    ranked['rank'] = ranked.groupby('ticker').cumcount() + 1
    return ranked.loc[ranked['rank'] <= 3].reset_index(drop=True)


def top_cash_inclusive_strategies(sweep_results: pd.DataFrame) -> pd.DataFrame:
    """Rank the three best combinations by realized account profit including idle cash."""
    if sweep_results.empty:
        return sweep_results

    required = {'cash-inclusive profit', 'cash-inclusive profit %'}
    missing = sorted(required - set(sweep_results.columns))
    if missing:
        raise ValueError(f"cash-inclusive sweep is missing columns: {', '.join(missing)}")

    ranked = sweep_results.sort_values(
        [
            'ticker',
            'cash-inclusive profit',
            'cash-inclusive win %',
            'cash-inclusive trades won',
            'reward/risk',
            'strategy',
        ],
        ascending=[True, False, False, False, True, True],
        ignore_index=True,
    )
    ranked['rank'] = ranked.groupby('ticker').cumcount() + 1
    return ranked.loc[ranked['rank'] <= 3].reset_index(drop=True)


def profit_cell_html(profit: float) -> str:
    """Return a colored profit cell for the ranking report."""

    color_class = 'profit-positive' if profit > 0 else 'profit-negative' if profit < 0 else 'profit-flat'
    return f'<td class="{color_class}">${profit:,.2f}</td>'


def ranking_rows_html(ticker_results: pd.DataFrame) -> str:
    """Render one ticker's ranked strategy rows as safe HTML."""

    rows: list[str] = []
    for _, row in ticker_results.iterrows():
        rows.append(
            '<tr>'
            f'<td>{row["rank"]}</td>'
            f'<td>{escape(str(row["strategy"]))}</td>'
            f'<td>{row["reward/risk"]:.1f}×</td>'
            f'<td>{row["total trades"]}</td>'
            f'<td>{row["trades won"]}</td>'
            f'<td>{row["trades lost"]}</td>'
            f'<td>{row["win %"]:.1f}%</td>'
            f'{profit_cell_html(row["profit"])}'
            f'<td>{row["profit %"]:.2f}%</td>'
            f'<td>{row["profit / year %"]:.2f}%</td>'
            f'<td>{row["profit / year (no stopped money) %"]:.2f}%</td>'
            f'<td>{row["trade days"]}</td>'
            '</tr>'
        )

    return ''.join(rows)


def write_strategy_ranking_report(path: Path, ranking: pd.DataFrame) -> None:
    """Write the top-three realized strategy results for every ticker."""

    path.parent.mkdir(parents=True, exist_ok=True)
    table_header = (
        '<thead><tr><th>Rank</th><th>Strategy</th><th>Reward/risk</th>'
        '<th>Total trades</th><th>Trades won</th><th>Trades lost</th><th>Win %</th>'
        '<th>Profit</th><th>Profit %</th><th>Profit / year</th>'
        '<th>Profit / year (no stopped money)</th><th>Trade days</th>'
        '</tr></thead>'
    )
    sections: list[str] = []
    for ticker, ticker_results in ranking.groupby('ticker', sort=True):
        sections.append(
            f'<section><h2>{escape(str(ticker))}</h2><table>{table_header}'
            f'<tbody>{ranking_rows_html(ticker_results)}</tbody></table></section>'
        )

    if not sections:
        sections.append('<p>No strategy combinations were generated.</p>')

    document = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<title>Swing strategy ranking</title>'
        '<style>body{font-family:sans-serif;margin:2rem;max-width:1100px}'
        'section{margin:2rem 0}table{border-collapse:collapse;width:100%}'
        'th,td{border-bottom:1px solid #d1d5db;padding:.55rem;text-align:left}'
        'th{background:#f3f4f6}.profit-positive{color:#15803d;font-weight:600}'
        '.profit-negative{color:#b91c1c;font-weight:600}.profit-flat{color:#374151;font-weight:600}'
        '</style></head><body><h1>Swing strategy ranking</h1>'
        '<p>Top three combinations per ticker, ranked by realized net profit. '
        'Profit / year is the compound annualized realized return across the available history. '
        f'Profit / year (no stopped money) uses a {IDLE_CASH_ANNUAL_RATE:.0%} net annual '
        'safe-investment rate, compounded across each B3 session that finishes flat. '
        'Open positions are excluded from all reported metrics.</p>'
        + ''.join(sections)
        + '</body></html>'
    )
    path.write_text(document, encoding='utf-8')


def styled_trade_chart(trade: SimulatedTrade) -> go.Figure:
    """Return a trade chart with blue reserved for its holding period."""

    indicator_styles = (
        ('EMA 9', {'color': '#4b5563', 'dash': 'solid'}),
        ('EMA 21', {'color': '#6b7280', 'dash': 'dash'}),
        ('WMA 50', {'color': '#a16207', 'dash': 'solid'}),
        ('WMA 200', {'color': '#7c2d12', 'dash': 'dash'}),
    )
    chart = trade.plot(context_bars=CHART_CONTEXT_BARS)
    for indicator_name, line_style in indicator_styles:
        chart.update_traces(line=line_style, selector={'name': indicator_name})

    chart.add_vrect(
        x0=trade.entry_date,
        x1=trade.exit_date or trade.market_data.iloc[-1]['trade_date'],
        fillcolor=TRADING_ZONE_COLOR,
        line_width=0,
        layer='below',
    )
    return chart


def profit_value_html(value: float | None, prefix: str, suffix: str) -> str:
    """Format a realized profit value with its gain/loss color."""

    if value is None:
        return '<span class="profit-value">Open</span>'

    color_class = 'profit-positive' if value > 0 else 'profit-negative' if value < 0 else 'profit-flat'
    return f'<span class="profit-value {color_class}">{prefix}{value:,.2f}{suffix}</span>'


def trade_information_html(trade: SimulatedTrade) -> str:
    """Return the information displayed above one trade chart."""

    risk_per_share = trade.entry_price - trade.stop_loss_price
    risk_percent = risk_per_share / trade.entry_price
    risk = (
        f'${risk_per_share:,.2f} per share ({risk_percent:.2%}) = '
        f'entry ${trade.entry_price:,.2f} − initial stop ${trade.stop_loss_price:,.2f}'
    )

    if trade.profit_target_price is None:
        goal = 'No target'

    else:
        reward_risk_multiplier = (trade.profit_target_price - trade.entry_price) / risk_per_share
        goal = (
            f'${trade.profit_target_price:,.2f} = entry + '
            f'(${risk_per_share:,.2f} risk × {reward_risk_multiplier:g})'
        )

    signal_date = trade.market_data.iloc[trade.entry_signal_index]['trade_date']
    stop = (
        f'${trade.stop_loss_price:,.2f} = {trade.stop_reference_name} on {signal_date:%Y-%m-%d} '
        f'(${trade.stop_reference_price:,.2f}) × (1 − {trade.stop_buffer_fraction:.0%})'
    )
    entry = f'{trade.entry_date:%Y-%m-%d} at ${trade.entry_price:,.2f}'
    return (
        '<div class="trade-info">'
        f'<span><strong>Entry:</strong> {entry}</span>'
        f'<span><strong>Risk:</strong> {risk}</span>'
        f'<span><strong>Goal / Stop:</strong> {goal} / {stop}</span>'
        '<span><strong>Risk logic:</strong> the completed signal-bar support defines the initial stop; the next open must be above it or the trade is skipped. The trailing stop can exit early but does not move the goal.</span>'
        '<span><strong>Trigger:</strong> intraday high reaches the goal; low reaches the active stop (stop wins ties)</span>'
        f'<span><strong>Maximum days to wait:</strong> {MAX_HOLDING_SESSIONS} sessions</span>'
        f'<span><strong>% Profit:</strong> {profit_value_html(trade.net_return_pct, "", "%")}</span>'
        f'<span><strong>$ Profit:</strong> {profit_value_html(trade.net_pnl, "$", "")}</span>'
        '</div>'
    )


def write_trade_charts(
    path: Path,
    trades: tuple[SimulatedTrade, ...],
    report_title: str = 'All swing strategy trades',
) -> None:
    """Write one interactive HTML document containing a chart for every trade."""

    path.parent.mkdir(parents=True, exist_ok=True)
    chart_sections: list[str] = []
    for index, trade in enumerate(trades):
        heading = f'{trade.ticker} — {trade.strategy_name} — {trade.entry_date.date():%Y-%m-%d}'
        chart_html = to_html(
            styled_trade_chart(trade),
            full_html=False,
            include_plotlyjs=True if index == 0 else False,
        )
        chart_sections.append(
            f'<section><h2>{escape(heading)}</h2>{trade_information_html(trade)}{chart_html}</section>'
        )

    if not chart_sections:
        chart_sections.append('<p>No trades were generated for the configured strategies.</p>')

    document = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<title>{escape(report_title)}</title>'
        '<style>body{font-family:sans-serif;margin:2rem}section{margin-bottom:4rem}'
        '.trade-info{display:flex;flex-wrap:wrap;gap:.75rem 1.5rem;margin:.5rem 0 1rem}'
        '.profit-positive{color:#15803d}.profit-negative{color:#b91c1c}.profit-flat{color:#374151}'
        '.profit-value{font-weight:600}</style>'
        f'</head><body><h1>{escape(report_title)}</h1>'
        + ''.join(chart_sections)
        + '</body></html>'
    )
    path.write_text(document, encoding='utf-8')
