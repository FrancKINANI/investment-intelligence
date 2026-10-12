"""
Investment Intelligence System — Commodities Collector

Collects commodity price data (gold, copper, oil) from FRED as primary source.
World Bank API is a secondary option but FRED has reliable series for gold and copper.
"""

from __future__ import annotations

from typing import Any

from investment_intelligence.collectors.base import (
    BaseCollector,
    CollectorResult,
    MarketObservation,
)
from investment_intelligence.collectors.macro import FredCollector
from investment_intelligence.config import get_fred_api_key, get_settings


class CommoditiesCollector(BaseCollector):
    """Collector for commodity prices using FRED as primary source."""

    @property
    def category(self) -> str:
        return "commodity"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__("commodities_fred", config)
        # Use FRED collector internally for gold and copper
        self.fred_collector = FredCollector(
            {
                "base_url": self.config.get("fred_base_url", "https://api.stlouisfed.org/fred"),
                "series_ids": self.config.get(
                    "fred_series_ids",
                    [
                        "GOLDPMGBD228NLBM",  # Gold Price (London PM Fix) - USD/troy oz
                        "PCOPPUSDM",  # Copper Price - USD/lb
                        "DCOILWTICO",  # Crude Oil Prices: West Texas Intermediate (WTI) - USD/barrel
                        "DCOILBRENTEU",  # Crude Oil Prices: Brent - USD/barrel
                    ],
                ),
                "max_age_hours": self.config.get("max_age_hours", 48),
                "observation_lag_days": self.config.get("observation_lag_days", 1),
            }
        )
        self.base_url = self.fred_collector.base_url
        # Override the source_id for observations
        self.fred_collector.source_id = self.source_id

    def _validate_value(self, obs: MarketObservation) -> bool:
        """Validate commodity observation value."""
        if obs.asset_id == "GOLD":
            return 500 <= obs.value <= 5000  # Gold $500-5000/oz
        if obs.asset_id == "COPPER":
            return 1 <= obs.value <= 20  # Copper $1-20/lb
        if obs.asset_id in ("WTI", "BRENT"):
            return 10 <= obs.value <= 200  # Oil $10-200/barrel
        return True

    def _convert_fred_to_market(self, econ_obs) -> MarketObservation:
        """Convert EconomicObservation to MarketObservation with proper asset IDs."""
        # Map FRED series IDs to our asset IDs
        series_to_asset = {
            "GOLDPMGBD228NLBM": "GOLD",
            "PCOPPUSDM": "COPPER",
            "DCOILWTICO": "WTI",
            "DCOILBRENTEU": "BRENT",
        }
        asset_id = series_to_asset.get(econ_obs.indicator_id, econ_obs.indicator_id)

        # Convert unit
        unit_map = {
            "USD": "USD",
            "PCT": "PCT",
            "INDEX": "INDEX",
        }
        unit = unit_map.get(econ_obs.unit, econ_obs.unit)

        return MarketObservation(
            source_id=self.source_id,
            asset_id=asset_id,
            observation_ts=econ_obs.observation_ts,
            publication_ts=econ_obs.publication_ts,
            retrieval_ts=econ_obs.retrieval_ts,
            value=econ_obs.value,
            unit=unit,
            source_url=econ_obs.source_url,
            quality_status=econ_obs.quality_status,
            quality_notes=econ_obs.quality_notes,
        )

    def collect(self) -> CollectorResult:
        """Collect commodity data via FRED."""
        if not get_fred_api_key():
            return CollectorResult(
                source_id=self.source_id,
                observations=[],
                errors=["FRED_API_KEY not configured in environment"],
                success=False,
            )

        # Delegate to FRED collector
        fred_result = self.fred_collector.collect()

        # Convert observations
        market_observations = []
        for econ_obs in fred_result.observations:
            if hasattr(econ_obs, "indicator_id"):  # EconomicObservation
                market_obs = self._convert_fred_to_market(econ_obs)
                validated = self._validate_observation(market_obs)
                market_observations.append(validated)

        success = fred_result.success and len(market_observations) > 0
        return self._create_result(
            market_observations,
            fred_result.errors,
            success,
        )


class WorldBankCommoditiesCollector(BaseCollector):
    """Collector for World Bank commodity data (alternative/backup)."""

    @property
    def category(self) -> str:
        return "commodity"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__("world_bank_commodities", config)
        self.base_url = self.config.get("base_url", "https://api.worldbank.org/v2")
        # World Bank commodity codes (if available)
        # Note: World Bank "Pink Sheet" data may need different endpoint

    def _validate_value(self, obs: MarketObservation) -> bool:
        return True

    def collect(self) -> CollectorResult:
        """Collect from World Bank commodity API."""
        # World Bank commodity data is typically in their "Pink Sheet"
        # which may not have a clean API endpoint.
        # For now, return empty - FRED is more reliable for gold/copper.
        return CollectorResult(
            source_id=self.source_id,
            observations=[],
            errors=["World Bank commodity collector not fully implemented - using FRED instead"],
            success=False,
        )


def create_commodities_collector() -> CommoditiesCollector:
    """Factory function to create commodities collector from settings."""
    settings = get_settings()
    config = {
        "fred_base_url": settings.collectors.fred.base_url,
        "fred_series_ids": [
            "GOLDPMGBD228NLBM",
            "PCOPPUSDM",
            "DCOILWTICO",
            "DCOILBRENTEU",
        ],
        "max_age_hours": settings.collectors.fred.max_age_hours,
        "observation_lag_days": settings.collectors.fred.observation_lag_days,
        "timeout_seconds": settings.collection.default_timeout_seconds,
        "max_retries": settings.collection.max_retries,
    }
    return CommoditiesCollector(config)
