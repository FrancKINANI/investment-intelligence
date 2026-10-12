"""Deterministic calculations over ordered market observations."""

from investment_intelligence.analysis.engine import (
    PricePoint,
    SignalValue,
    calculate_signals,
    exclude_stale_market_rows,
)
from investment_intelligence.analysis.signals import (
    daily_returns,
    max_drawdown,
    period_return,
    relative_performance,
    rolling_correlation,
    rolling_volatility,
)

__all__ = [
    "daily_returns",
    "max_drawdown",
    "period_return",
    "relative_performance",
    "rolling_correlation",
    "rolling_volatility",
    "PricePoint",
    "SignalValue",
    "calculate_signals",
    "exclude_stale_market_rows",
]
