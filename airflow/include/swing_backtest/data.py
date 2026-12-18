"""Market-data validation and normalization for the backtesting engine."""

from __future__ import annotations

import math

import pandas as pd


REQUIRED_COLUMNS = (
    "ticker",
    "trade_date",

    # OHLC columns
    "open_price",
    "high_price",
    "low_price",
    "close_price",

    # Indicator columns
    "ema_9_close",
    "ema_21_close",
    "wma_50_close",
    "wma_200_close",
)
INDICATOR_COLUMNS = REQUIRED_COLUMNS[6:]
OHLC_COLUMNS = REQUIRED_COLUMNS[2:6]


def normalize_market_data(market_data: pd.DataFrame) -> pd.DataFrame:
    """Validate one ticker's chronological Gold-model data and return a copy."""

    if not isinstance(market_data, pd.DataFrame):
        raise TypeError("market_data must be a pandas DataFrame.")

    missing_columns = sorted(set(REQUIRED_COLUMNS) - set(market_data.columns))
    if missing_columns:
        raise ValueError(f"market_data is missing required columns: {', '.join(missing_columns)}.")
    
    if market_data.empty:
        raise ValueError("market_data must contain at least one row.")

    normalized = market_data.copy(deep=True)
    normalized["ticker"] = normalized["ticker"].astype("string").str.strip()

    if normalized["ticker"].isna().any() or (normalized["ticker"] == "").any():
        raise ValueError("market_data contains an empty ticker.")

    if normalized["ticker"].nunique() != 1:
        raise ValueError("market_data must contain exactly one ticker.")

    normalized["trade_date"] = pd.to_datetime(normalized["trade_date"], errors="coerce")
    if normalized["trade_date"].isna().any():
        raise ValueError("market_data contains an invalid trade_date.")

    if not normalized["trade_date"].is_monotonic_increasing:
        raise ValueError("market_data must be sorted by trade_date in ascending order.")

    if normalized["trade_date"].duplicated().any():
        raise ValueError("market_data contains duplicate trade_date values.")

    for column in OHLC_COLUMNS + INDICATOR_COLUMNS:
        original_values = normalized[column]
        normalized[column] = pd.to_numeric(original_values, errors="coerce")
        
        if (original_values.notna() & normalized[column].isna()).any():
            raise ValueError(f"market_data contains an invalid {column} value.")

    if normalized[list(OHLC_COLUMNS)].isna().any().any():
        raise ValueError("market_data contains an invalid OHLC price.")

    if (normalized[list(OHLC_COLUMNS)] <= 0).any().any():
        raise ValueError("market_data contains a non-positive OHLC price.")

    if not all(math.isfinite(float(value)) for value in normalized[list(OHLC_COLUMNS)].to_numpy().ravel()):
        raise ValueError("market_data contains a non-finite OHLC price.")

    if (normalized["low_price"] > normalized[["open_price", "close_price"]].min(axis=1)).any():
        raise ValueError("market_data contains a low_price above open or close.")

    if (normalized["high_price"] < normalized[["open_price", "close_price"]].max(axis=1)).any():
        raise ValueError("market_data contains a high_price below open or close.")

    for column in INDICATOR_COLUMNS:
        _validate_indicator_warmup(normalized[column], column)

    return normalized.reset_index(drop=True)


def _validate_indicator_warmup(series: pd.Series, column: str) -> None:
    """Allow leading indicator nulls only, rejecting invalid or resumed warm-up gaps."""

    non_null = series.dropna()
    if non_null.empty:
        return

    if not all(math.isfinite(float(value)) for value in non_null):
        raise ValueError(f"market_data contains a non-finite {column} value.")

    first_value_position = series.notna().to_numpy().argmax()
    if series.iloc[first_value_position:].isna().any():
        raise ValueError(f"market_data contains a non-leading null in {column}.")
