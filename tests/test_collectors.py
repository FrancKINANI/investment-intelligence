from datetime import UTC, datetime, timedelta

from investment_intelligence.collectors.base import QualityStatus
from investment_intelligence.collectors.crypto import CoinGeckoCollector


def test_collector_base_url_is_configurable():
    collector = CoinGeckoCollector({"base_url": "https://example.test/api"})
    try:
        assert collector.base_url == "https://example.test/api"
    finally:
        collector.close()


def test_coingecko_uses_common_asset_tickers():
    assert CoinGeckoCollector._asset_id("bitcoin") == "BTC"
    assert CoinGeckoCollector._asset_id("ethereum") == "ETH"


def test_historical_observations_are_not_marked_stale():
    collector = CoinGeckoCollector()
    try:
        old = datetime.now(UTC) - timedelta(days=30)
        obs = collector._parse_market_chart(
            "bitcoin", {"prices": [[old.timestamp() * 1000, 50000]]}
        )[0]
        assert (
            collector._validate_observations([obs], check_staleness=False)[0].quality_status
            == QualityStatus.VALID
        )
    finally:
        collector.close()


def test_non_finite_values_are_invalid():
    collector = CoinGeckoCollector()
    try:
        obs = collector._parse_current_price({"bitcoin": {"usd": float("nan")}})[0]
        assert collector._validate_observations([obs])[0].quality_status == QualityStatus.INVALID
    finally:
        collector.close()
