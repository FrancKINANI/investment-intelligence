"""
Investment Intelligence System — FRED Collector

Collects macroeconomic data from the Federal Reserve Economic Data (FRED) API.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from investment_intelligence.collectors.base import (
    BaseCollector,
    CollectorResult,
    EconomicObservation,
)
from investment_intelligence.config import get_fred_api_key, get_settings


class FredCollector(BaseCollector):
    """Collector for FRED (Federal Reserve Economic Data) series."""

    @property
    def category(self) -> str:
        return "macro"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__("fred", config)
        self.api_key = get_fred_api_key()
        self.base_url = self.config.get("base_url", "https://api.stlouisfed.org/fred")
        self.series_ids = self.config.get("series_ids", [])
        self.observation_lag_days = self.config.get("observation_lag_days", 1)

    def _validate_value(self, obs: EconomicObservation) -> bool:
        """Validate economic observation value."""
        # Basic sanity checks for known series
        if obs.indicator_id == "FEDFUNDS":
            return 0 <= obs.value <= 20  # Fed funds rate 0-20%
        if obs.indicator_id in ("DGS2", "DGS10", "DGS30"):
            return 0 <= obs.value <= 20  # Treasury yields 0-20%
        if obs.indicator_id == "T10Y2Y":
            return -5 <= obs.value <= 5  # Spread -5% to 5%
        if obs.indicator_id in ("CPIAUCSL", "CPILFESL", "PCEPI", "PCECTPI"):
            return 0 <= obs.value <= 500  # Price indices
        if obs.indicator_id == "UNRATE":
            return 0 <= obs.value <= 30  # Unemployment 0-30%
        if obs.indicator_id == "DTWEXBGS":
            return 50 <= obs.value <= 150  # Dollar index
        if obs.indicator_id == "GOLDPMGBD228NLBM":
            return 500 <= obs.value <= 5000  # Gold $500-5000/oz
        if obs.indicator_id == "PCOPPUSDM":
            return 1 <= obs.value <= 20  # Copper $1-20/lb
        return True

    def _fetch_series(
        self,
        series_id: str,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch observations for a single FRED series."""
        if not self.api_key:
            raise ValueError("FRED_API_KEY not configured")

        params = {
            "series_id": series_id,
            "api_key": self.api_key,
            "file_type": "json",
            "sort_order": "desc",
        }

        if start_date:
            params["observation_start"] = start_date
        if end_date:
            params["observation_end"] = end_date
        if limit:
            params["limit"] = limit

        url = f"{self.base_url}/series/observations"
        response = self._make_request("GET", url, params=params)
        data = response.json()

        observations = data.get("observations", [])
        # Filter out missing values (FRED uses "." for missing)
        valid_obs = [
            obs for obs in observations if obs.get("value") != "." and obs.get("value") is not None
        ]
        return valid_obs

    def _fetch_series_info(self, series_id: str) -> dict[str, Any]:
        """Fetch metadata for a series."""
        if not self.api_key:
            raise ValueError("FRED_API_KEY not configured")

        params = {
            "series_id": series_id,
            "api_key": self.api_key,
            "file_type": "json",
        }

        url = f"{self.base_url}/series"
        response = self._make_request("GET", url, params=params)
        data = response.json()
        return data.get("seriess", [{}])[0]

    def _parse_observations(
        self,
        series_id: str,
        raw_observations: list[dict[str, Any]],
    ) -> list[EconomicObservation]:
        """Parse raw FRED observations into EconomicObservation objects."""
        observations = []

        # Get series info for unit mapping
        try:
            series_info = self._fetch_series_info(series_id)
            units = series_info.get("units", "")
            units_short = series_info.get("units_short", "")
        except Exception:
            units = ""
            units_short = ""

        # Map FRED units to our standard units
        unit_map = {
            "Percent": "PCT",
            "Percent Change": "PCT_CHG",
            "Percent Change from Year Ago": "PCT_CHG_YOY",
            "Index": "INDEX",
            "Dollars": "USD",
            "U.S. Dollars": "USD",
            "Ratio": "RATIO",
            "Millions of Dollars": "USD_MILLIONS",
            "Billions of Dollars": "USD_BILLIONS",
        }
        unit = unit_map.get(units, unit_map.get(units_short, "UNKNOWN"))

        for raw in raw_observations:
            try:
                value = float(raw["value"])
                date_str = raw["date"]

                # Parse date (FRED uses YYYY-MM-DD)
                observation_ts = datetime.fromisoformat(date_str).replace(tzinfo=UTC)

                # FRED publication date is typically the same as observation date for historical data
                # For recent data, there's a lag
                publication_ts = observation_ts

                obs = EconomicObservation(
                    source_id=self.source_id,
                    indicator_id=series_id,
                    observation_ts=observation_ts,
                    publication_ts=publication_ts,
                    value=value,
                    unit=unit,
                    source_url=f"{self.base_url}/series/{series_id}",
                )
                observations.append(obs)
            except (ValueError, KeyError):
                # Skip malformed observations
                continue

        return observations

    def collect(self) -> CollectorResult:
        """Collect all configured FRED series."""
        if not self.api_key:
            return CollectorResult(
                source_id=self.source_id,
                observations=[],
                errors=["FRED_API_KEY not configured in environment"],
                success=False,
            )

        all_observations = []
        all_errors = []

        # Calculate date range: fetch last 2 years by default
        end_date = datetime.now(UTC).strftime("%Y-%m-%d")
        start_date = (datetime.now(UTC) - timedelta(days=730)).strftime("%Y-%m-%d")

        for series_id in self.series_ids:
            try:
                raw_obs = self._fetch_series(
                    series_id=series_id,
                    start_date=start_date,
                    end_date=end_date,
                    limit=1000,
                )

                if not raw_obs:
                    all_errors.append(f"No data returned for series {series_id}")
                    continue

                parsed = self._parse_observations(series_id, raw_obs)
                # These are historical releases; age alone does not make an archival point stale.
                validated = self._validate_observations(parsed, check_staleness=False)
                all_observations.extend(validated)

            except Exception as e:
                all_errors.append(f"Error collecting {series_id}: {str(e)}")

        success = len(all_errors) == 0
        return self._create_result(all_observations, all_errors, success)


def create_fred_collector() -> FredCollector:
    """Factory function to create FRED collector from settings."""
    settings = get_settings()
    config = {
        "base_url": settings.collectors.fred.base_url,
        "series_ids": settings.collectors.fred.series_ids,
        "max_age_hours": settings.collectors.fred.max_age_hours,
        "observation_lag_days": settings.collectors.fred.observation_lag_days,
        "timeout_seconds": settings.collection.default_timeout_seconds,
        "max_retries": settings.collection.max_retries,
    }
    return FredCollector(config)
