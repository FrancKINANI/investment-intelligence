"""Build reproducible signals from daily, valid market observations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from investment_intelligence.analysis.signals import (
    max_drawdown,
    period_return,
    relative_performance,
    rolling_correlation,
    rolling_volatility,
)


@dataclass(frozen=True)
class PricePoint:
    day: date
    value: float
    observation_id: int


@dataclass(frozen=True)
class SignalValue:
    signal_type: str
    asset_id: str
    window: str
    value: float
    input_observation_ids: list[int]


def exclude_stale_market_rows(
    rows: list,
    max_age_hours_by_source: dict[str, int],
    now: datetime | None = None,
) -> tuple[list, list[str]]:
    """Exclude stale series and sources without a valid freshness policy."""
    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)

    latest_by_series: dict[tuple[str, str], datetime] = {}
    for row in rows:
        key = (row.source_id, row.asset_id)
        observed_at = row.observation_ts
        if observed_at.tzinfo is None:
            observed_at = observed_at.replace(tzinfo=UTC)
        if key not in latest_by_series or observed_at > latest_by_series[key]:
            latest_by_series[key] = observed_at

    stale_series = {
        key
        for key, latest in latest_by_series.items()
        if key[0] not in max_age_hours_by_source
        or max_age_hours_by_source[key[0]] < 1
        or current_time - latest > timedelta(hours=max_age_hours_by_source[key[0]])
    }
    kept_rows = [row for row in rows if (row.source_id, row.asset_id) not in stale_series]
    stale_labels = [f"{source_id}:{asset_id}" for source_id, asset_id in sorted(stale_series)]
    return kept_rows, stale_labels


def _window_days(window: str) -> int:
    if not window.endswith("d") or not window[:-1].isdigit() or int(window[:-1]) < 1:
        raise ValueError(f"Unsupported analysis window: {window}")
    return int(window[:-1])


def _daily_points(points: list[PricePoint]) -> list[PricePoint]:
    by_day: dict[date, PricePoint] = {}
    for point in sorted(points, key=lambda item: (item.day, item.observation_id)):
        by_day[point.day] = point
    return list(by_day.values())


def calculate_signals(
    prices: dict[str, list[PricePoint]],
    return_windows: list[str],
    volatility_windows: list[str],
    correlation_windows: list[str],
    drawdown_lookback_days: int,
) -> list[SignalValue]:
    """Calculate price signals and retain the observation IDs used for each result."""
    daily = {asset: _daily_points(points) for asset, points in prices.items()}
    results: list[SignalValue] = []

    def add(signal_type: str, asset_id: str, window: str, value: float, points: list[PricePoint]):
        results.append(
            SignalValue(
                signal_type, asset_id, window, value, [point.observation_id for point in points]
            )
        )

    for asset_id, points in daily.items():
        values = [point.value for point in points]
        for window in return_windows:
            periods = _window_days(window)
            if len(points) > periods:
                selected = points[-periods - 1 :]
                add("return", asset_id, window, period_return(values, periods), selected)
        for window in volatility_windows:
            periods = _window_days(window)
            if len(points) > periods:
                selected = points[-periods - 1 :]
                add("volatility", asset_id, window, rolling_volatility(values, periods), selected)
        if len(points) > drawdown_lookback_days:
            selected = points[-drawdown_lookback_days - 1 :]
            add(
                "drawdown",
                asset_id,
                f"{drawdown_lookback_days}d",
                max_drawdown([point.value for point in selected]),
                selected,
            )

    for asset_id, benchmark_id in (
        ("BTC", "GOLD"),
        ("BTC", "COPPER"),
        ("ETH", "GOLD"),
        ("ETH", "COPPER"),
    ):
        aligned = sorted(
            {point.day for point in daily.get(asset_id, [])}
            & {point.day for point in daily.get(benchmark_id, [])}
        )
        left = {point.day: point for point in daily.get(asset_id, [])}
        right = {point.day: point for point in daily.get(benchmark_id, [])}
        left_points = [left[day] for day in aligned]
        right_points = [right[day] for day in aligned]
        for window in return_windows:
            periods = _window_days(window)
            if len(aligned) > periods:
                selected_left, selected_right = (
                    left_points[-periods - 1 :],
                    right_points[-periods - 1 :],
                )
                add(
                    "relative_performance",
                    f"{asset_id}/{benchmark_id}",
                    window,
                    relative_performance(
                        [point.value for point in selected_left],
                        [point.value for point in selected_right],
                        periods,
                    ),
                    selected_left + selected_right,
                )

    for asset_id, benchmark_id in (("BTC", "ETH"), ("BTC", "GOLD"), ("BTC", "COPPER")):
        left = {point.day: point for point in daily.get(asset_id, [])}
        right = {point.day: point for point in daily.get(benchmark_id, [])}
        aligned = sorted(left.keys() & right.keys())
        for window in correlation_windows:
            periods = _window_days(window)
            if len(aligned) > periods:
                selected_left, selected_right = (
                    [left[day] for day in aligned[-periods - 1 :]],
                    [right[day] for day in aligned[-periods - 1 :]],
                )
                value = rolling_correlation(
                    [point.value for point in selected_left],
                    [point.value for point in selected_right],
                    periods,
                )
                if value is not None:
                    add(
                        "correlation",
                        f"{asset_id}/{benchmark_id}",
                        window,
                        value,
                        selected_left + selected_right,
                    )

    return results
