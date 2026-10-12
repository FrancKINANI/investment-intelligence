"""
Investment Intelligence System — Collectors Package
"""

from investment_intelligence.collectors.base import (
    AuthenticationError,
    BaseCollector,
    BaseObservation,
    CollectorError,
    CollectorRegistry,
    CollectorResult,
    DataQualityError,
    EconomicObservation,
    MarketObservation,
    NewsObservation,
    ObservationType,
    QualityStatus,
    RateLimitError,
    collector_registry,
)
from investment_intelligence.collectors.commodities import (
    CommoditiesCollector,
    WorldBankCommoditiesCollector,
    create_commodities_collector,
)
from investment_intelligence.collectors.crypto import CoinGeckoCollector, create_coingecko_collector
from investment_intelligence.collectors.macro import FredCollector, create_fred_collector
from investment_intelligence.collectors.news import RSSFeedCollector, create_rss_collectors

__all__ = [
    # Base
    "BaseCollector",
    "BaseObservation",
    "MarketObservation",
    "EconomicObservation",
    "NewsObservation",
    "CollectorResult",
    "CollectorError",
    "RateLimitError",
    "AuthenticationError",
    "DataQualityError",
    "QualityStatus",
    "ObservationType",
    "CollectorRegistry",
    "collector_registry",
    # Concrete collectors
    "FredCollector",
    "create_fred_collector",
    "CoinGeckoCollector",
    "create_coingecko_collector",
    "CommoditiesCollector",
    "WorldBankCommoditiesCollector",
    "create_commodities_collector",
    "RSSFeedCollector",
    "create_rss_collectors",
]


def register_default_collectors() -> CollectorRegistry:
    """Register all default collectors from configuration."""
    registry = CollectorRegistry()

    # Register collectors
    registry.register(create_fred_collector())
    registry.register(create_coingecko_collector())
    registry.register(create_commodities_collector())
    for collector in create_rss_collectors():
        registry.register(collector)

    # Also register World Bank as backup (will return empty but not fail)
    # registry.register(WorldBankCommoditiesCollector())

    return registry
