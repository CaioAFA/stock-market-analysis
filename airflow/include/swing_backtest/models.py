"""Configuration and result value objects for swing backtests."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    import plotly.graph_objects as go


TRADING_SESSIONS_PER_YEAR = 252


@dataclass(frozen=True)
class CommissionModel:
    """Percentage and fixed commission charged independently on each side."""

    rate_per_side: float
    fixed_fee_per_side: float = 0.0

    def __post_init__(self) -> None:
        if (
            not isfinite(self.rate_per_side)
            or not isfinite(self.fixed_fee_per_side)
            or self.rate_per_side < 0
            or self.fixed_fee_per_side < 0
        ):
            raise ValueError("Commission values cannot be negative.")


    def charge(self, gross_value: float) -> float:
        """Return the commission charged for one order with ``gross_value``."""

        return gross_value * self.rate_per_side + self.fixed_fee_per_side


@dataclass(frozen=True)
class BacktestConfig:
    """Account assumptions kept separate from a strategy's market logic."""

    initial_capital: float
    allocation_fraction: float
    commission: CommissionModel
    idle_cash_annual_rate: float = 0.0

    def __post_init__(self) -> None:
        if not isfinite(self.initial_capital) or self.initial_capital <= 0:
            raise ValueError("initial_capital must be positive.")

        if not isfinite(self.allocation_fraction) or not 0 < self.allocation_fraction <= 1:
            raise ValueError("allocation_fraction must be greater than 0 and at most 1.")

        if not isfinite(self.idle_cash_annual_rate) or self.idle_cash_annual_rate < 0:
            raise ValueError("idle_cash_annual_rate must be finite and non-negative.")


    @property
    def idle_cash_daily_growth_factor(self) -> float:
        """Return one B3 session's compounded safe-investment growth factor."""

        return (1 + self.idle_cash_annual_rate) ** (1 / TRADING_SESSIONS_PER_YEAR)


@dataclass(frozen=True)
class SimulatedTrade:
    """One closed or active position, sharing its normalized market-data frame."""

    strategy_name: str
    market_data: pd.DataFrame
    entry_signal_index: int
    entry_index: int
    entry_price: float
    shares: int
    entry_commission: float
    stop_loss_price: float
    stop_reference_name: str
    stop_reference_price: float
    stop_buffer_fraction: float
    profit_target_price: float | None
    trailing_stop_fraction: float | None
    exit_signal_index: int | None = None
    exit_index: int | None = None
    exit_price: float | None = None
    exit_reason: str | None = None
    exit_commission: float | None = None

    @property
    def ticker(self) -> str:
        """Return the single ticker represented by this trade."""

        return str(self.market_data.iloc[0]["ticker"])


    @property
    def entry_date(self) -> pd.Timestamp:
        """Return the entry session date."""

        return pd.Timestamp(self.market_data.iloc[self.entry_index]["trade_date"])


    @property
    def exit_date(self) -> pd.Timestamp | None:
        """Return the exit session date when the trade has closed."""

        if self.exit_index is None:
            return None

        return pd.Timestamp(self.market_data.iloc[self.exit_index]["trade_date"])


    @property
    def is_closed(self) -> bool:
        """Return whether this position has an executable exit."""

        return self.exit_index is not None


    @property
    def holding_sessions(self) -> int | None:
        """Return the trading-bar distance between entry and exit."""

        if self.exit_index is None:
            return None

        return self.exit_index - self.entry_index


    @property
    def entry_cost(self) -> float:
        """Return the cash required to open the position, including commission."""

        return self.shares * self.entry_price + self.entry_commission


    @property
    def gross_pnl(self) -> float | None:
        """Return gross profit or loss for a closed trade."""

        if self.exit_price is None:
            return None

        return self.shares * (self.exit_price - self.entry_price)


    @property
    def net_pnl(self) -> float | None:
        """Return profit or loss after both order commissions."""

        if self.exit_price is None or self.exit_commission is None:
            return None

        return (
            self.shares * (self.exit_price - self.entry_price)
            - self.entry_commission
            - self.exit_commission
        )


    @property
    def net_return_pct(self) -> float | None:
        """Return percentage return after entry and exit costs."""

        if self.net_pnl is None:
            return None

        return self.net_pnl / self.entry_cost * 100


    @property
    def is_profitable(self) -> bool | None:
        """Return profitability after costs, or ``None`` for an active position."""

        if self.net_pnl is None:
            return None

        return self.net_pnl > 0


    def trailing_stop_prices(self) -> tuple[float | None, ...]:
        """Return per-bar trailing stops using highs from prior completed bars only."""

        if self.trailing_stop_fraction is None:
            return ()

        end_index = self.exit_index if self.exit_index is not None else len(self.market_data) - 1
        prices: list[float | None] = []
        for index in range(self.entry_index, end_index + 1):
            if index == self.entry_index:
                prices.append(None)
                continue

            prior_high = float(self.market_data.iloc[self.entry_index:index]["high_price"].max())
            prices.append(prior_high * (1 - self.trailing_stop_fraction))

        return tuple(prices)


    def plot(self, context_bars: int = 0) -> "go.Figure":
        """Build a chart with optional bars of context before entry and after exit."""

        if isinstance(context_bars, bool) or not isinstance(context_bars, int) or context_bars < 0:
            raise ValueError("context_bars must be a non-negative integer.")

        import plotly.graph_objects as go

        end_index = self.exit_index if self.exit_index is not None else len(self.market_data) - 1
        chart_start_index = max(0, self.entry_index - context_bars)
        chart_end_index = min(len(self.market_data), end_index + context_bars + 1)
        bars = self.market_data.iloc[chart_start_index:chart_end_index]
        figure = go.Figure(
            data=[
                go.Candlestick(
                    x=bars["trade_date"],
                    open=bars["open_price"],
                    high=bars["high_price"],
                    low=bars["low_price"],
                    close=bars["close_price"],
                    name="Price",
                )
            ]
        )
        for column, name in (
            ("ema_9_close", "EMA 9"),
            ("ema_21_close", "EMA 21"),
            ("wma_50_close", "WMA 50"),
            ("wma_200_close", "WMA 200"),
        ):
            figure.add_scatter(x=bars["trade_date"], y=bars[column], mode="lines", name=name)

        figure.add_scatter(
            x=[self.entry_date],
            y=[self.entry_price],
            mode="markers",
            marker={"symbol": "triangle-up", "size": 11, "color": "green"},
            name="Entry",
        )
        figure.add_hline(y=self.stop_loss_price, line_dash="dot", line_color="red", annotation_text="Stop")
        if self.profit_target_price is not None:
            figure.add_hline(
                y=self.profit_target_price,
                line_dash="dot",
                line_color="green",
                annotation_text="Target",
            )
        if self.trailing_stop_fraction is not None:
            leading_context = [None] * (self.entry_index - chart_start_index)
            trailing_context = [None] * (chart_end_index - end_index - 1)
            figure.add_scatter(
                x=bars["trade_date"],
                y=leading_context + list(self.trailing_stop_prices()) + trailing_context,
                mode="lines",
                line={"dash": "dash", "color": "orange"},
                name="Trailing stop",
            )
        if self.exit_date is not None and self.exit_price is not None:
            figure.add_scatter(
                x=[self.exit_date],
                y=[self.exit_price],
                mode="markers",
                marker={"symbol": "triangle-down", "size": 11, "color": "red"},
                name="Exit",
            )

        figure.update_layout(title=f"{self.ticker} — {self.strategy_name}", xaxis_rangeslider_visible=False)
        return figure


@dataclass(frozen=True)
class BacktestResult:
    """Closed trades plus an optional final active position for one strategy run."""

    trades: tuple[SimulatedTrade, ...]
    realized_ending_capital: float
    initial_capital: float

    @property
    def closed_trades(self) -> tuple[SimulatedTrade, ...]:
        """Return only positions with an executable exit."""

        return tuple(trade for trade in self.trades if trade.is_closed)


    @property
    def win_count(self) -> int:
        """Return the number of closed profitable trades."""

        return sum(trade.is_profitable is True for trade in self.closed_trades)


    @property
    def loss_count(self) -> int:
        """Return the number of closed non-profitable trades."""

        return sum(trade.is_profitable is False for trade in self.closed_trades)


    @property
    def win_rate(self) -> float:
        """Return the closed-trade win rate as a fraction from zero to one."""

        closed_count = len(self.closed_trades)
        if closed_count == 0:
            return 0.0

        return self.win_count / closed_count


    @property
    def realized_return_pct(self) -> float:
        """Return the realized account return; active positions are excluded."""

        return (self.realized_ending_capital / self.initial_capital - 1) * 100
