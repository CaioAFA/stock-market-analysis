"""Risk-management rules for long-only swing strategies."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from math import isfinite


class StopLossRule(ABC):
    """Calculate the initial protective stop for a filled entry."""

    @abstractmethod
    def initial_stop_price(self, entry_price: float) -> float:
        """Return the protective stop price for ``entry_price``."""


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
