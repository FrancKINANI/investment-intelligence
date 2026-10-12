"""
Investment Intelligence System — Base Collector Framework

Abstract base class and common utilities for all data collectors.
"""

from __future__ import annotations

import hashlib
import math
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any
from urllib.parse import urlparse

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from investment_intelligence.config import get_settings


class QualityStatus(str, Enum):  # noqa: UP042 -- preserve the existing enum string behavior
    VALID = "valid"
    STALE = "stale"
    SUSPECT = "suspect"
    INVALID = "invalid"


class ObservationType(str, Enum):  # noqa: UP042 -- preserve the existing enum string behavior
    MARKET = "market"
    ECONOMIC = "economic"
    NEWS = "news"


@dataclass(kw_only=True)
class BaseObservation:
    """Base observation with common fields."""

    source_id: str
    observation_ts: datetime
    retrieval_ts: datetime = field(default_factory=lambda: datetime.now(UTC))
    publication_ts: datetime | None = None
    source_url: str | None = None
    quality_status: QualityStatus = QualityStatus.VALID
    quality_notes: str | None = None


@dataclass
class MarketObservation(BaseObservation):
    """Market price/volume observation."""

    asset_id: str
    value: float
    unit: str  # USD, PCT, BPS, INDEX
    observation_type: ObservationType = ObservationType.MARKET


@dataclass
class EconomicObservation(BaseObservation):
    """Economic indicator observation."""

    indicator_id: str
    value: float
    unit: str
    observation_type: ObservationType = ObservationType.ECONOMIC


@dataclass
class NewsObservation(BaseObservation):
    """News/event observation."""

    event_id: str
    title: str
    summary: str | None
    url: str
    published_ts: datetime
    category: str | None = None
    assets_mentioned: list[str] = field(default_factory=list)
    importance_score: int = 1
    observation_type: ObservationType = ObservationType.NEWS


@dataclass
class CollectorResult:
    """Result of a collection run."""

    source_id: str
    observations: list[BaseObservation]
    errors: list[str] = field(default_factory=list)
    started_ts: datetime = field(default_factory=lambda: datetime.now(UTC))
    completed_ts: datetime = field(default_factory=lambda: datetime.now(UTC))
    success: bool = True

    @property
    def duration_seconds(self) -> float:
        return (self.completed_ts - self.started_ts).total_seconds()

    @property
    def observation_count(self) -> int:
        return len(self.observations)


class CollectorError(Exception):
    """Base exception for collector errors."""

    pass


class RateLimitError(CollectorError):
    """Rate limit exceeded."""

    pass


class AuthenticationError(CollectorError):
    """Authentication failed."""

    pass


class DataQualityError(CollectorError):
    """Data quality check failed."""

    pass


class BaseCollector(ABC):
    """
    Abstract base class for all data collectors.

    Each collector implements:
    - collect(): Main entry point, returns CollectorResult
    - _fetch(): Low-level data fetching with retries
    - _parse(): Parse raw response into observations
    - _validate(): Validate observations before returning
    """

    def __init__(self, source_id: str, config: dict[str, Any] | None = None):
        self.source_id = source_id
        self.config = config or {}
        self.settings = get_settings()
        self.base_url = self.config.get("base_url", "")
        self._client: httpx.Client | None = None
        self._last_request_at: float | None = None

    @property
    @abstractmethod
    def category(self) -> str:
        """Category: macro, crypto, commodity, news"""
        pass

    @property
    def timeout_seconds(self) -> int:
        return self.config.get("timeout_seconds", self.settings.collection.default_timeout_seconds)

    @property
    def max_retries(self) -> int:
        return self.config.get("max_retries", self.settings.collection.max_retries)

    @property
    def rate_limit_rpm(self) -> int:
        return self.config.get("rate_limit_rpm", 60)

    def _get_client(self) -> httpx.Client:
        """Get or create HTTP client with connection pooling."""
        if self._client is None or self._client.is_closed:
            limits = httpx.Limits(max_connections=10, max_keepalive_connections=5)
            self._client = httpx.Client(
                timeout=httpx.Timeout(self.timeout_seconds),
                limits=limits,
                headers={"User-Agent": self.settings.collection.user_agent},
            )
        return self._client

    def close(self) -> None:
        """Close HTTP client."""
        if self._client and not self._client.is_closed:
            self._client.close()
            self._client = None

    def __enter__(self) -> BaseCollector:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def _make_request(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """Make HTTP request with retry logic."""
        client = self._get_client()

        @retry(
            retry=retry_if_exception_type(
                (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError, RateLimitError)
            ),
            wait=wait_exponential(
                multiplier=self.settings.collection.backoff_base_seconds,
                max=self.settings.collection.max_backoff_seconds,
            ),
            stop=stop_after_attempt(self.max_retries),
            reraise=True,
        )
        def _request():
            if self.rate_limit_rpm > 0:
                interval = 60 / self.rate_limit_rpm
                if self._last_request_at is not None:
                    delay = interval - (time.monotonic() - self._last_request_at)
                    if delay > 0:
                        time.sleep(delay)
                self._last_request_at = time.monotonic()

            response = client.request(
                method=method,
                url=url,
                params=params,
                headers=headers,
                json=json_body,
            )

            # Retry rate limits with bounded backoff; never include request parameters in errors.
            if response.status_code == 429:
                raise RateLimitError(f"Rate limited by {urlparse(url).hostname}")

            # Handle auth errors
            if response.status_code in (401, 403):
                raise AuthenticationError(f"Authentication failed: {response.status_code}")

            if response.is_error:
                raise CollectorError(
                    f"HTTP {response.status_code} from {urlparse(url).hostname}{urlparse(url).path}"
                )
            return response

        try:
            return _request()
        except (httpx.RequestError, httpx.HTTPStatusError) as exc:
            parsed_url = urlparse(url)
            raise CollectorError(
                f"{type(exc).__name__} for {parsed_url.hostname}{parsed_url.path}"
            ) from None

    def _generate_dedup_hash(self, *parts: str) -> str:
        """Generate deterministic hash for deduplication."""
        content = "|".join(parts)
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    def _validate_observation(
        self, obs: BaseObservation, *, check_staleness: bool = True
    ) -> BaseObservation:
        """Validate a single observation, updating quality status if needed."""
        # Check for missing required fields
        if obs.observation_ts is None:
            obs.quality_status = QualityStatus.INVALID
            obs.quality_notes = "Missing observation timestamp"
            return obs

        if isinstance(obs, (MarketObservation, EconomicObservation)) and not math.isfinite(
            obs.value
        ):
            obs.quality_status = QualityStatus.INVALID
            obs.quality_notes = "Observation value must be finite"
            return obs

        now = datetime.now(UTC)
        if obs.observation_ts.tzinfo is None:
            obs.quality_status = QualityStatus.INVALID
            obs.quality_notes = "Observation timestamp must include a timezone"
            return obs
        if obs.observation_ts > now:
            obs.quality_status = QualityStatus.INVALID
            obs.quality_notes = "Observation timestamp is in the future"
            return obs

        # Check staleness
        if check_staleness:
            max_age_hours = self.config.get("max_age_hours", 48)
            age_hours = (now - obs.observation_ts).total_seconds() / 3600
            if age_hours > max_age_hours:
                obs.quality_status = QualityStatus.STALE
                obs.quality_notes = f"Observation age {age_hours:.1f}h exceeds max {max_age_hours}h"

        # Check for suspicious values (to be overridden by subclasses)
        if not self._validate_value(obs):
            obs.quality_status = QualityStatus.SUSPECT
            obs.quality_notes = (obs.quality_notes or "") + "; Suspicious value"

        return obs

    def _validate_value(self, obs: BaseObservation) -> bool:
        """Validate observation value. Override in subclasses."""
        return True

    def _validate_observations(
        self, observations: list[BaseObservation], *, check_staleness: bool = True
    ) -> list[BaseObservation]:
        """Validate all observations."""
        return [
            self._validate_observation(obs, check_staleness=check_staleness) for obs in observations
        ]

    @abstractmethod
    def collect(self) -> CollectorResult:
        """Main collection method. Must be implemented by subclasses."""
        pass

    def _create_result(
        self,
        observations: list[BaseObservation],
        errors: list[str] | None = None,
        success: bool = True,
    ) -> CollectorResult:
        """Create a CollectorResult with timing."""
        return CollectorResult(
            source_id=self.source_id,
            observations=observations,
            errors=errors or [],
            completed_ts=datetime.now(UTC),
            success=success,
        )


class CollectorRegistry:
    """Registry for managing collectors."""

    def __init__(self):
        self._collectors: dict[str, BaseCollector] = {}

    def register(self, collector: BaseCollector) -> None:
        self._collectors[collector.source_id] = collector

    def get(self, source_id: str) -> BaseCollector | None:
        return self._collectors.get(source_id)

    def get_all(self) -> list[BaseCollector]:
        return list(self._collectors.values())

    def get_by_category(self, category: str) -> list[BaseCollector]:
        return [c for c in self._collectors.values() if c.category == category]

    def collect_all(self) -> dict[str, CollectorResult]:
        """Run all registered collectors."""
        results = {}
        for collector in self._collectors.values():
            try:
                results[collector.source_id] = collector.collect()
            except Exception as e:
                results[collector.source_id] = CollectorResult(
                    source_id=collector.source_id,
                    observations=[],
                    errors=[str(e)],
                    success=False,
                )
        return results

    def close_all(self) -> None:
        for collector in self._collectors.values():
            collector.close()


# Global registry
collector_registry = CollectorRegistry()
