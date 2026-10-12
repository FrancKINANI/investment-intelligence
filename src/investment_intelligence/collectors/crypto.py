"""
Investment Intelligence System — CoinGecko Collector

Collects cryptocurrency price and volume data from CoinGecko API.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from investment_intelligence.collectors.base import (
    BaseCollector,
    CollectorResult,
    MarketObservation,
)
from investment_intelligence.config import get_coingecko_api_key, get_settings


class CoinGeckoCollector(BaseCollector):
    """Collector for CoinGecko cryptocurrency data."""

    @property
    def category(self) -> str:
        return "crypto"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__("coingecko", config)
        self.api_key = get_coingecko_api_key()
        self.base_url = self.config.get("base_url", "https://api.coingecko.com/api/v3")
        self.assets = self.config.get("assets", ["bitcoin", "ethereum"])
        self.vs_currency = self.config.get("vs_currency", "usd")
        self.days_history = self.config.get("days_history", 365)

    def _validate_value(self, obs: MarketObservation) -> bool:
        """Validate market observation value."""
        # Basic sanity checks for known assets
        if obs.asset_id == "BTC":
            return 1000 <= obs.value <= 500000  # BTC $1K-$500K
        if obs.asset_id == "ETH":
            return 100 <= obs.value <= 50000  # ETH $100-$50K
        return True

    @staticmethod
    def _asset_id(coin_id: str) -> str:
        return {"bitcoin": "BTC", "ethereum": "ETH"}.get(coin_id.lower(), coin_id.upper())

    def _get_headers(self) -> dict[str, str]:
        """Get request headers including API key if available."""
        headers = {}
        if self.api_key:
            headers["x-cg-pro-api-key"] = self.api_key
        return headers

    def _fetch_coin_market_chart(
        self,
        coin_id: str,
        days: int,
    ) -> dict[str, Any]:
        """Fetch market chart data for a coin."""
        params = {
            "vs_currency": self.vs_currency,
            "days": days,
            "interval": "daily" if days > 90 else "hourly",
        }

        url = f"{self.base_url}/coins/{coin_id}/market_chart"
        response = self._make_request("GET", url, params=params, headers=self._get_headers())
        return response.json()

    def _fetch_current_price(self, coin_ids: list[str]) -> dict[str, Any]:
        """Fetch current prices for multiple coins."""
        params = {
            "ids": ",".join(coin_ids),
            "vs_currencies": self.vs_currency,
            "include_24hr_vol": "true",
            "include_24hr_change": "true",
            "include_market_cap": "true",
        }

        url = f"{self.base_url}/simple/price"
        response = self._make_request("GET", url, params=params, headers=self._get_headers())
        return response.json()

    def _parse_market_chart(
        self,
        coin_id: str,
        data: dict[str, Any],
    ) -> list[MarketObservation]:
        """Parse market chart data into observations."""
        observations = []
        asset_id = self._asset_id(coin_id)

        prices = data.get("prices", [])  # [timestamp_ms, price]
        volumes = data.get("total_volumes", [])  # [timestamp_ms, volume]
        market_caps = data.get("market_caps", [])  # [timestamp_ms, market_cap]

        # Create lookup maps for volumes and market caps
        volume_map = {int(v[0]): v[1] for v in volumes}
        market_cap_map = {int(m[0]): m[1] for m in market_caps}

        for price_point in prices:
            try:
                timestamp_ms = int(price_point[0])
                price = float(price_point[1])

                # Convert to datetime (CoinGecko uses UTC milliseconds)
                observation_ts = datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC)

                # Get corresponding volume and market cap
                volume = volume_map.get(timestamp_ms)
                market_cap = market_cap_map.get(timestamp_ms)

                # Price observation
                price_obs = MarketObservation(
                    source_id=self.source_id,
                    asset_id=asset_id,
                    observation_ts=observation_ts,
                    value=price,
                    unit="USD",
                    source_url=f"{self.base_url}/coins/{coin_id}/market_chart",
                )
                observations.append(price_obs)

                # Volume observation (if available)
                if volume is not None:
                    volume_obs = MarketObservation(
                        source_id=self.source_id,
                        asset_id=f"{asset_id}_VOLUME",
                        observation_ts=observation_ts,
                        value=volume,
                        unit="USD",
                        source_url=f"{self.base_url}/coins/{coin_id}/market_chart",
                    )
                    observations.append(volume_obs)

                # Market cap observation (if available)
                if market_cap is not None:
                    mc_obs = MarketObservation(
                        source_id=self.source_id,
                        asset_id=f"{asset_id}_MARKET_CAP",
                        observation_ts=observation_ts,
                        value=market_cap,
                        unit="USD",
                        source_url=f"{self.base_url}/coins/{coin_id}/market_chart",
                    )
                    observations.append(mc_obs)

            except (ValueError, IndexError, KeyError):
                continue

        return observations

    def _parse_current_price(self, data: dict[str, Any]) -> list[MarketObservation]:
        """Parse current price data into observations."""
        observations = []
        now = datetime.now(UTC)

        for coin_id, values in data.items():
            asset_id = self._asset_id(coin_id)

            price = values.get(self.vs_currency)
            volume_24h = values.get(f"{self.vs_currency}_24h_vol")
            change_24h = values.get(f"{self.vs_currency}_24h_change")
            market_cap = values.get(f"{self.vs_currency}_market_cap")

            if price is not None:
                price_obs = MarketObservation(
                    source_id=self.source_id,
                    asset_id=asset_id,
                    observation_ts=now,
                    publication_ts=now,
                    value=float(price),
                    unit="USD",
                    source_url=f"{self.base_url}/simple/price",
                )
                observations.append(price_obs)

            if volume_24h is not None:
                vol_obs = MarketObservation(
                    source_id=self.source_id,
                    asset_id=f"{asset_id}_VOLUME_24H",
                    observation_ts=now,
                    publication_ts=now,
                    value=float(volume_24h),
                    unit="USD",
                    source_url=f"{self.base_url}/simple/price",
                )
                observations.append(vol_obs)

            if change_24h is not None:
                change_obs = MarketObservation(
                    source_id=self.source_id,
                    asset_id=f"{asset_id}_CHANGE_24H",
                    observation_ts=now,
                    publication_ts=now,
                    value=float(change_24h),
                    unit="PCT",
                    source_url=f"{self.base_url}/simple/price",
                )
                observations.append(change_obs)

            if market_cap is not None:
                mc_obs = MarketObservation(
                    source_id=self.source_id,
                    asset_id=f"{asset_id}_MARKET_CAP",
                    observation_ts=now,
                    publication_ts=now,
                    value=float(market_cap),
                    unit="USD",
                    source_url=f"{self.base_url}/simple/price",
                )
                observations.append(mc_obs)

        return observations

    def collect(self) -> CollectorResult:
        """Collect data for all configured assets."""
        all_observations = []
        all_errors = []

        # Fetch historical market charts for each asset
        for coin_id in self.assets:
            try:
                data = self._fetch_coin_market_chart(coin_id, self.days_history)
                parsed = self._parse_market_chart(coin_id, data)
                # Historical points are expected to be old; freshness applies to the latest quote.
                validated = self._validate_observations(parsed, check_staleness=False)
                all_observations.extend(validated)
            except Exception as e:
                all_errors.append(f"Error fetching market chart for {coin_id}: {str(e)}")

        # Fetch current prices (more recent than historical endpoint)
        try:
            current_data = self._fetch_current_price(self.assets)
            current_parsed = self._parse_current_price(current_data)
            current_validated = self._validate_observations(current_parsed)
            all_observations.extend(current_validated)
        except Exception as e:
            all_errors.append(f"Error fetching current prices: {str(e)}")

        success = len(all_errors) == 0
        return self._create_result(all_observations, all_errors, success)


def create_coingecko_collector() -> CoinGeckoCollector:
    """Factory function to create CoinGecko collector from settings."""
    settings = get_settings()
    config = {
        "base_url": settings.collectors.coingecko.base_url,
        "assets": settings.collectors.coingecko.assets,
        "vs_currency": settings.collectors.coingecko.vs_currency,
        "days_history": settings.collectors.coingecko.days_history,
        "max_age_hours": settings.collectors.coingecko.max_age_hours,
        "rate_limit_rpm": settings.collectors.coingecko.rate_limit_rpm,
        "timeout_seconds": settings.collection.default_timeout_seconds,
        "max_retries": settings.collection.max_retries,
    }
    return CoinGeckoCollector(config)
