"""
Investment Intelligence System — Test Configuration
"""

from datetime import UTC

import pytest

from investment_intelligence.collectors.base import (
    CollectorResult,
    EconomicObservation,
    MarketObservation,
    ObservationType,
    QualityStatus,
)
from investment_intelligence.config import get_settings, load_settings_from_toml


def test_settings_load():
    """Test that settings load from TOML."""
    settings = load_settings_from_toml()
    assert settings is not None
    assert settings.database.path == "data/investment_intelligence.db"
    assert len(settings.collectors.fred.series_ids) > 0
    assert "bitcoin" in settings.collectors.coingecko.assets


def test_fred_series_ids():
    """Test FRED series IDs are configured."""
    settings = get_settings()
    series_ids = settings.collectors.fred.series_ids
    assert "FEDFUNDS" in series_ids
    assert "DGS10" in series_ids
    assert "CPIAUCSL" in series_ids
    assert "GOLDPMGBD228NLBM" in series_ids
    assert "PCOPPUSDM" in series_ids


def test_public_rss_feed_is_configured_without_api_key():
    settings = load_settings_from_toml()
    assert settings.collectors.rss.enabled
    assert settings.collectors.rss.feeds[0].id == "cointelegraph"
    assert settings.collectors.rss.feeds[0].url == "https://cointelegraph.com/rss"


def test_quality_status_enum():
    """Test QualityStatus enum values."""
    assert QualityStatus.VALID == "valid"
    assert QualityStatus.STALE == "stale"
    assert QualityStatus.SUSPECT == "suspect"
    assert QualityStatus.INVALID == "invalid"


def test_observation_type_enum():
    """Test ObservationType enum values."""
    assert ObservationType.MARKET == "market"
    assert ObservationType.ECONOMIC == "economic"
    assert ObservationType.NEWS == "news"


def test_market_observation_creation():
    """Test MarketObservation dataclass."""
    from datetime import datetime

    obs = MarketObservation(
        source_id="test",
        asset_id="BTC",
        observation_ts=datetime.now(UTC),
        value=50000.0,
        unit="USD",
    )
    assert obs.asset_id == "BTC"
    assert obs.value == 50000.0
    assert obs.unit == "USD"
    assert obs.quality_status == QualityStatus.VALID


def test_economic_observation_creation():
    """Test EconomicObservation dataclass."""
    from datetime import datetime

    obs = EconomicObservation(
        source_id="test",
        indicator_id="DGS10",
        observation_ts=datetime.now(UTC),
        value=4.5,
        unit="PCT",
    )
    assert obs.indicator_id == "DGS10"
    assert obs.value == 4.5
    assert obs.unit == "PCT"


def test_collector_result():
    """Test CollectorResult dataclass."""
    from datetime import datetime

    obs = MarketObservation(
        source_id="test",
        asset_id="BTC",
        observation_ts=datetime.now(UTC),
        value=50000.0,
        unit="USD",
    )

    result = CollectorResult(
        source_id="test",
        observations=[obs],
    )
    assert result.observation_count == 1
    assert result.success is True
    assert result.duration_seconds >= 0


def test_value_conversion_helpers():
    """Test basis points conversion helpers."""
    from investment_intelligence.storage import (
        from_basis_points,
        from_cents,
        from_percent_bps,
        to_basis_points,
        to_cents,
        to_percent_bps,
    )

    # Basis points
    assert to_basis_points(0.01) == 100  # 1% = 100 bps
    assert from_basis_points(100) == 0.01
    assert to_basis_points(0.0525) == 525  # 5.25% = 525 bps
    assert from_basis_points(525) == 0.0525

    # Cents
    assert to_cents(100.50) == 10050
    assert from_cents(10050) == 100.50

    # Percent bps
    assert to_percent_bps(5.25) == 525
    assert from_percent_bps(525) == 5.25


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
