from datetime import date, timedelta

import pytest

from investment_intelligence.analysis import (
    PricePoint,
    calculate_signals,
    daily_returns,
    max_drawdown,
    period_return,
    relative_performance,
    rolling_correlation,
    rolling_volatility,
)


def test_period_return_and_adjacent_returns():
    assert daily_returns([100, 110, 99]) == pytest.approx([0.1, -0.1])
    assert period_return([100, 110, 99], 2) == pytest.approx(-0.01)


def test_rolling_volatility_uses_sample_standard_deviation():
    assert rolling_volatility([100, 110, 99], 2) == pytest.approx(0.1 * 2**0.5)


def test_max_drawdown_tracks_peak_to_trough():
    assert max_drawdown([100, 120, 90, 110, 80]) == pytest.approx(-1 / 3)


def test_relative_performance_is_return_difference():
    assert relative_performance([100, 120], [100, 110], 1) == pytest.approx(0.1)


def test_rolling_correlation_uses_paired_returns():
    assert rolling_correlation([100, 110, 100, 120], [50, 55, 50, 60], 3) == pytest.approx(1)
    assert rolling_correlation([100, 100, 100], [10, 12, 11], 2) is None


def test_bad_prices_and_short_windows_are_rejected():
    with pytest.raises(ValueError):
        period_return([100, 0], 1)
    with pytest.raises(ValueError):
        rolling_volatility([100, 101], 2)


def test_signal_engine_aligns_series_and_traces_observations():
    start = date(2026, 1, 1)
    btc = [
        PricePoint(start + timedelta(days=i), value, i + 1)
        for i, value in enumerate([100, 110, 120])
    ]
    gold = [
        PricePoint(start + timedelta(days=i), value, i + 11)
        for i, value in enumerate([100, 105, 110])
    ]
    signals = calculate_signals({"BTC": btc, "GOLD": gold}, ["1d", "2d"], ["2d"], ["2d"], 2)
    relative = next(signal for signal in signals if signal.signal_type == "relative_performance")
    assert relative.asset_id == "BTC/GOLD"
    assert relative.value == pytest.approx(120 / 110 - 110 / 105)
    assert relative.input_observation_ids == [2, 3, 12, 13]
