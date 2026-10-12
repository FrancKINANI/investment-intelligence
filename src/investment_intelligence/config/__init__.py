"""
Investment Intelligence System — Configuration Management

Loads settings from config/settings.toml and environment variables.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseConfig(BaseModel):
    path: str = "data/investment_intelligence.db"
    backup_interval_hours: int = 24
    backup_retention_days: int = 30
    wal_mode: bool = True


class CollectionConfig(BaseModel):
    default_timeout_seconds: int = 30
    max_retries: int = 3
    backoff_base_seconds: int = 2
    max_backoff_seconds: int = 60
    user_agent: str = "InvestmentIntelligence/0.1.0"


class FredCollectorConfig(BaseModel):
    enabled: bool = True
    api_key_env: str = "FRED_API_KEY"
    base_url: str = "https://api.stlouisfed.org/fred"
    series_ids: list[str] = Field(default_factory=list)
    update_frequency_hours: int = 24
    max_age_hours: int = 48
    observation_lag_days: int = 1


class CoinGeckoCollectorConfig(BaseModel):
    enabled: bool = True
    base_url: str = "https://api.coingecko.com/api/v3"
    api_key_env: str = "COINGECKO_API_KEY"
    assets: list[str] = Field(default_factory=lambda: ["bitcoin", "ethereum"])
    vs_currency: str = "usd"
    days_history: int = 365
    update_frequency_hours: int = 1
    max_age_hours: int = 4
    rate_limit_rpm: int = 50


class WorldBankCollectorConfig(BaseModel):
    enabled: bool = True
    base_url: str = "https://api.worldbank.org/v2"
    format: str = "json"
    update_frequency_hours: int = 24
    max_age_hours: int = 48


class RSSFeedConfig(BaseModel):
    id: str
    url: str
    category: str = "news"
    assets: list[str] = Field(default_factory=lambda: ["BTC", "ETH", "GOLD", "COPPER"])


class RSSCollectorsConfig(BaseModel):
    enabled: bool = True
    max_age_hours: int = 72
    max_items: int = 50
    feeds: list[RSSFeedConfig] = Field(default_factory=list)


class CollectorsConfig(BaseModel):
    fred: FredCollectorConfig = Field(default_factory=FredCollectorConfig)
    coingecko: CoinGeckoCollectorConfig = Field(default_factory=CoinGeckoCollectorConfig)
    world_bank: WorldBankCollectorConfig = Field(default_factory=WorldBankCollectorConfig)
    rss: RSSCollectorsConfig = Field(default_factory=RSSCollectorsConfig)


class AnalysisAnomalyConfig(BaseModel):
    return_zscore_threshold: float = 2.5
    volatility_change_threshold: float = 0.5
    correlation_breakdown_threshold: float = 0.3
    volume_zscore_threshold: float = 3.0
    min_observations_for_calc: int = 30


class AnalysisConfig(BaseModel):
    return_windows: list[str] = Field(
        default_factory=lambda: ["1d", "7d", "30d", "90d", "180d", "365d"]
    )
    volatility_windows: list[str] = Field(default_factory=lambda: ["20d", "60d", "120d"])
    correlation_windows: list[str] = Field(default_factory=lambda: ["60d", "120d"])
    drawdown_lookback_days: int = 252
    anomaly: AnalysisAnomalyConfig = Field(default_factory=AnalysisAnomalyConfig)


class ResearchConfig(BaseModel):
    llm_provider: str = "nvidia"
    llm_model: str = "nvidia/nemotron-3-ultra-550b-a55b"
    llm_base_url: str = "https://integrate.api.nvidia.com/v1"
    llm_timeout_seconds: int = 120
    max_context_chars: int = 15000
    verification_required: bool = True
    temperature: float = 0.1
    max_tokens: int = 4000


class AlertsConfig(BaseModel):
    deduplication_window_hours: int = 24
    cooldown_hours_level_1: int = 0
    cooldown_hours_level_2: int = 12
    cooldown_hours_level_3: int = 6
    escalation_level_2_unacknowledged_hours: int = 48
    escalation_level_3_unacknowledged_hours: int = 24


class NotificationsConfig(BaseModel):
    telegram_enabled: bool = True
    telegram_chat_id_env: str = "TELEGRAM_CHAT_ID"
    fallback_to_file: bool = True
    reports_dir: str = "reports"


class SchedulerCollectionJob(BaseModel):
    name: str
    cron: str
    collector: str


class SchedulerConfig(BaseModel):
    timezone: str = "UTC"
    collection_jobs: list[SchedulerCollectionJob] = Field(default_factory=list)
    analysis_job: dict[str, Any] = Field(default_factory=dict)
    daily_brief_job: dict[str, Any] = Field(default_factory=dict)
    weekly_deep_dive_job: dict[str, Any] = Field(default_factory=dict)


class LoggingConfig(BaseModel):
    level: str = "INFO"
    format: str = "json"
    file: str = "logs/investment_intelligence.log"
    max_size_mb: int = 50
    backup_count: int = 5


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    collection: CollectionConfig = Field(default_factory=CollectionConfig)
    collectors: CollectorsConfig = Field(default_factory=CollectorsConfig)
    analysis: AnalysisConfig = Field(default_factory=AnalysisConfig)
    research: ResearchConfig = Field(default_factory=ResearchConfig)
    alerts: AlertsConfig = Field(default_factory=AlertsConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)


# Global settings instance
_settings: Settings | None = None


def load_settings_from_toml(config_path: Path | None = None) -> Settings:
    """Load settings from TOML config file, then overlay with environment variables."""
    global _settings

    if config_path is None:
        config_path = Path(__file__).resolve().parents[3] / "config" / "settings.toml"

    # Start with defaults
    settings_dict: dict[str, Any] = {}

    # Load from TOML if exists
    if config_path.exists():
        with open(config_path, "rb") as f:
            toml_data = tomllib.load(f)
        settings_dict = toml_data

    # Create settings instance (pydantic-settings will overlay env vars)
    _settings = Settings(**settings_dict)
    return _settings


def get_settings() -> Settings:
    """Get the global settings instance, loading if necessary."""
    global _settings
    if _settings is None:
        _settings = load_settings_from_toml()
    return _settings


def reload_settings(config_path: Path | None = None) -> Settings:
    """Force reload settings from config file."""
    global _settings
    _settings = load_settings_from_toml(config_path)
    return _settings


def get_fred_api_key() -> str | None:
    """Get FRED API key from environment."""
    settings = get_settings()
    return os.getenv(settings.collectors.fred.api_key_env)


def get_coingecko_api_key() -> str | None:
    """Get CoinGecko API key from environment (optional)."""
    settings = get_settings()
    return os.getenv(settings.collectors.coingecko.api_key_env)


def get_nvidia_api_key() -> str | None:
    """Get NVIDIA API key from environment."""
    return os.getenv("NVIDIA_API_KEY")


def get_telegram_chat_id() -> str | None:
    """Get Telegram chat ID from environment."""
    settings = get_settings()
    return os.getenv(settings.notifications.telegram_chat_id_env)
