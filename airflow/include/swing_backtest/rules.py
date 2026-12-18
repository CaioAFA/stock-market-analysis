"""Risk-management rules for long-only swing strategies."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from math import isfinite

import pandas as pd


STOP_REFERENCE_NAMES = {
    "ema_9_close": "EMA 9",
    "ema_21_close": "EMA 21",
    "wma_50_close": "WMA 50",
    "wma_200_close": "WMA 200",
}


@dataclass(frozen=True)
class InitialStop:
    """One initial stop calculation and the market level that produced it."""

    price: float
    reference_name: str
    reference_price: float
    buffer_fraction: float


class StopLossRule(ABC):
    """Calculate the initial protective stop for a filled entry."""

    @abstractmethod
    def initial_stop(self, entry_price: float, signal_bar: pd.Series) -> InitialStop:
        """Return the protective stop based on the completed entry-signal bar."""


class ExitRule(ABC):
    """Marker base class for optional non-indicator exit rules."""


@dataclass(frozen=True)
class PercentStopLoss(StopLossRule):
    """A fixed stop placed a fraction below the entry price."""

    loss_fraction: float

    def __post_init__(self) -> None:
        if not isfinite(self.loss_fraction) or not 0 < self.loss_fraction < 1:
            raise ValueError("loss_fraction must be greater than 0 and less than 1.")


    def initial_stop_price(self, entry_price: float) -> float:
        """Return the entry price reduced by the configured loss fraction."""

        if entry_price <= 0:
            raise ValueError("entry_price must be positive.")

        return entry_price * (1 - self.loss_fraction)


    def initial_stop(self, entry_price: float, signal_bar: pd.Series) -> InitialStop:
        """Return the fixed percentage stop, retaining ``signal_bar`` API compatibility."""

        return InitialStop(
            price=self.initial_stop_price(entry_price),
            reference_name="Entry price",
            reference_price=entry_price,
            buffer_fraction=self.loss_fraction,
        )


@dataclass(frozen=True)
class MovingAverageSupportStopLoss(StopLossRule):
    """Place a stop below one moving-average support level from the signal bar."""

    indicator_column: str
    buffer_fraction: float

    def __post_init__(self) -> None:
        if self.indicator_column not in STOP_REFERENCE_NAMES:
            allowed_columns = ", ".join(STOP_REFERENCE_NAMES)
            raise ValueError(f"indicator_column must be one of: {allowed_columns}.")

        if not isfinite(self.buffer_fraction) or not 0 < self.buffer_fraction < 1:
            raise ValueError("buffer_fraction must be greater than 0 and less than 1.")


    def initial_stop(self, entry_price: float, signal_bar: pd.Series) -> InitialStop:
        """Return a buffered stop based on a completed signal bar's support average."""

        if entry_price <= 0:
            raise ValueError("entry_price must be positive.")
        
        if self.indicator_column not in signal_bar:
            raise ValueError(f"signal_bar is missing {self.indicator_column}.")

        support_value = signal_bar[self.indicator_column]
        if pd.isna(support_value):
            raise ValueError(f"signal_bar contains an invalid {self.indicator_column} value.")

        try:
            support_price = float(support_value)
            
        except (TypeError, ValueError) as error:
            raise ValueError(f"signal_bar contains an invalid {self.indicator_column} value.") from error

        if not isfinite(support_price) or support_price <= 0:
            raise ValueError(f"signal_bar contains an invalid {self.indicator_column} value.")

        return InitialStop(
            price=support_price * (1 - self.buffer_fraction),
            reference_name=STOP_REFERENCE_NAMES[self.indicator_column],
            reference_price=support_price,
            buffer_fraction=self.buffer_fraction,
        )


@dataclass(frozen=True)
class ProfitTarget(ExitRule):
    """Exit when price reaches a fraction above the entry price."""

    gain_fraction: float

    def __post_init__(self) -> None:
        if not isfinite(self.gain_fraction) or self.gain_fraction <= 0:
            raise ValueError("gain_fraction must be greater than 0.")


    def target_price(self, entry_price: float) -> float:
        """Return the target price for a positive entry price."""

        if entry_price <= 0:
            raise ValueError("entry_price must be positive.")

        return entry_price * (1 + self.gain_fraction)


@dataclass(frozen=True)
class RiskRewardTarget(ExitRule):
    """Exit at a multiple of the entry-to-stop risk distance."""

    reward_multiple: float

    def __post_init__(self) -> None:
        if not isfinite(self.reward_multiple) or self.reward_multiple <= 0:
            raise ValueError("reward_multiple must be greater than 0.")


    def target_price(self, entry_price: float, stop_price: float) -> float:
        """Return ``entry_price + (entry_price - stop_price) × reward_multiple``."""

        if entry_price <= 0:
            raise ValueError("entry_price must be positive.")

        risk_per_share = entry_price - stop_price
        if risk_per_share <= 0:
            raise ValueError("stop_price must be below entry_price.")

        return entry_price + risk_per_share * self.reward_multiple


@dataclass(frozen=True)
class TrailingStop(ExitRule):
    """Protect gains by trailing a fraction below completed-bar highs."""

    trail_fraction: float

    def __post_init__(self) -> None:
        if not isfinite(self.trail_fraction) or not 0 < self.trail_fraction < 1:
            raise ValueError("trail_fraction must be greater than 0 and less than 1.")


    def stop_price(self, highest_completed_price: float) -> float:
        """Return the stop price based on a prior completed-bar high."""

        if highest_completed_price <= 0:
            raise ValueError("highest_completed_price must be positive.")

        return highest_completed_price * (1 - self.trail_fraction)


@dataclass(frozen=True)
class TimeLimit(ExitRule):
    """Exit after a maximum number of trading-bar intervals."""

    max_holding_sessions: int

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_holding_sessions, bool)
            or not isinstance(self.max_holding_sessions, int)
            or self.max_holding_sessions < 1
        ):
            raise ValueError("max_holding_sessions must be a positive integer.")
