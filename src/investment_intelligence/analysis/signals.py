"""Small, reproducible price-series calculations; inputs are oldest to newest."""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import correlation, stdev


def _prices(values: Sequence[float]) -> list[float]:
    result = [float(value) for value in values]
    if any(not math.isfinite(value) or value <= 0 for value in result):
        raise ValueError("Prices must be finite and greater than zero")
    return result


def daily_returns(prices: Sequence[float]) -> list[float]:
    """Return simple adjacent-period returns from ordered prices."""
    values = _prices(prices)
    return [current / previous - 1 for previous, current in zip(values, values[1:], strict=False)]


def period_return(prices: Sequence[float], periods: int) -> float:
    """Return the simple return over `periods` observations."""
    values = _prices(prices)
    if periods < 1 or len(values) <= periods:
        raise ValueError("Need at least periods + 1 prices and a positive period")
    return values[-1] / values[-periods - 1] - 1


def rolling_volatility(prices: Sequence[float], window: int) -> float:
    """Sample standard deviation of the last `window` adjacent returns."""
    if window < 2:
        raise ValueError("Volatility window must be at least 2")
    returns = daily_returns(prices)
    if len(returns) < window:
        raise ValueError("Not enough prices for the volatility window")
    return stdev(returns[-window:])


def max_drawdown(prices: Sequence[float]) -> float:
    """Return the largest peak-to-trough decline as a negative fraction."""
    values = _prices(prices)
    if not values:
        raise ValueError("At least one price is required")
    peak = values[0]
    drawdown = 0.0
    for value in values:
        peak = max(peak, value)
        drawdown = min(drawdown, value / peak - 1)
    return drawdown


def relative_performance(asset: Sequence[float], benchmark: Sequence[float], periods: int) -> float:
    """Return asset minus benchmark return; price series must be time-aligned."""
    if len(asset) != len(benchmark):
        raise ValueError("Asset and benchmark prices must be time-aligned")
    return period_return(asset, periods) - period_return(benchmark, periods)


def rolling_correlation(left: Sequence[float], right: Sequence[float], window: int) -> float | None:
    """Pearson correlation of the last `window` paired returns; None if undefined."""
    if len(left) != len(right):
        raise ValueError("Price series must be time-aligned")
    if window < 2:
        raise ValueError("Correlation window must be at least 2")
    left_returns = daily_returns(left)
    right_returns = daily_returns(right)
    if len(left_returns) < window:
        raise ValueError("Not enough prices for the correlation window")
    left_window, right_window = left_returns[-window:], right_returns[-window:]
    if stdev(left_window) == 0 or stdev(right_window) == 0:
        return None
    return correlation(left_window, right_window)
