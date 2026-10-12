# ARCHITECTURE.md

## Investment Intelligence System — Implemented Architecture

This document records the actual implemented architecture and any deviations from the Chief Architect Specification.

**Status note (2026-10-12):** This document contains the target design below; many sections describe planned behavior, not working features. The implemented scope is a partial Phase 1 foundation plus a basic Phase 2 deterministic signal pipeline and a Hermes-facing JSON context/research-draft interface: CoinGecko and Cointelegraph RSS collection, analysis-time freshness suppression, FRED collector code (not live-verified), SQLite persistence, and reproducible calculations. Hermes permissions, agents, scheduling, and notification delivery are not configured here. See `BUILD_STATUS.md` and `HERMES_INTEGRATION.md` for verified status and handoff.

---

## 1. System Overview

**Purpose:** Proactive investment intelligence system for cryptocurrency, macroeconomics, gold, copper, and selected commodities.

**Horizon:** Medium-term (several weeks to months)

**User:** Individual investor, crypto-native, fiat-skeptic, capital-preservation focus

**Core Principle:** Research and decision support only — **no autonomous trading**

---

## 2. Environment & Runtime

| Component | Detail |
|-----------|--------|
| OS | Omarchy (Arch-based) Linux 7.2.5 |
| Python | 3.14.7 (Hermes-isolated at `~/.hermes/tools/python-3.14.7+...`) |
| Node | 26.7.0 (Hermes-isolated) |
| SQLite | 3.53.1 |
| RAM | 15 GiB total, ~9 GiB available |
| Disk | 237 GB, 176 GB free |
| LLM Provider | NVIDIA NIM (`nvidia/nemotron-3-ultra-550b-a55b` via `https://integrate.api.nvidia.com/v1`) |
| API Key | `NVIDIA_API_KEY` in `~/.hermes/.env` |
| Orchestration | Hermes Agent v0.21.5+ |
| Notification | Telegram (home channel) |
| Google Workspace | Authenticated (Gmail, Calendar, Drive, Sheets, Docs, Contacts) |

---

## 3. Repository Structure (Target)

```
investment-intelligence/
├── README.md
├── pyproject.toml
├── .env.example
├── .gitignore
├── BUILD_STATUS.md
├── ARCHITECTURE.md
├── config/
│   ├── settings.toml
│   └── alert_rules.toml
├── src/
│   └── investment_intelligence/
│       ├── __init__.py
│       ├── collectors/
│       │   ├── __init__.py
│       │   ├── base.py
│       │   ├── crypto.py
│       │   ├── macro.py
│       │   └── commodities.py
│       ├── analysis/
│       │   ├── __init__.py
│       │   ├── signals.py
│       │   └── anomaly.py
│       ├── research/
│       │   ├── __init__.py
│       │   ├── prompts.py
│       │   └── verification.py
│       ├── storage/
│       │   ├── __init__.py
│       │   ├── database.py
│       │   └── models.py
│       ├── monitoring/
│       │   ├── __init__.py
│       │   ├── scheduler.py
│       │   └── alerts.py
│       └── cli.py
├── tests/
│   ├── __init__.py
│   ├── test_collectors.py
│   ├── test_validation.py
│   ├── test_signals.py
│   └── test_database.py
├── reports/
└── data/
    └── investment_intelligence.db
```

---

## 4. Intended Data Flow (Partially Implemented)

```
External Sources (FRED, CoinGecko, World Bank, etc.)
         │
         ▼
   Data Collectors (independent, retry+bounds, rate-limited)
         │
         ▼
Validation & Normalization (schema checks, timestamps, units, dedup)
         │
         ▼
Persistent Storage (SQLite: observations, signals, theses, alerts, runs)
         │
         ▼
Deterministic Signal Engine (returns, vol, drawdown, correlation, anomaly)
         │
         ▼
Event Classification (Level 1/2/3 alerts)
         │
         ▼
Hermes Research Workflow (structured prompts, evidence verification)
         │
         ▼
Research Reports + Notifications (Telegram)
         │
         ▼
Human Review → Thesis Updates → Outcome Tracking
```

---

## 5. Component Responsibilities

### 5.1 Hermes Orchestration
**Status: handoff interface prepared; Hermes workflow not implemented in this repository.** The CLI exposes a read-only JSON research context and an importer for immutable sourced draft reports. Hermes scheduling, agent permissions, research execution, briefs, notifications, and job-level deduplication must be configured and verified in Hermes.

### 5.2 Data Collectors
The current collectors implement:
- `collect()` → list of normalized observations
- Source metadata: source_id, observation_ts, publication_ts, retrieval_ts, asset_id, value, unit, source_url, quality_status
- Retry with exponential backoff, timeout, rate limiting
- Clear error reporting, no fabricated values on failure

**Initial Collectors:**
1. **FRED Macro** — Collector code exists for configured series; collection requires `FRED_API_KEY` and has not been live-verified.
2. **CoinGecko Crypto** — BTC/ETH prices, volume, and market cap collected without a key; OHLC bars are not implemented.
3. **World Bank Commodities** — Documented stub only; not registered. Gold and copper are configured through FRED.
4. **News/Events** — Cointelegraph public RSS feed is implemented; asset mentions use keywords. Additional primary feeds and verification remain future work.

### 5.3 Validation & Normalization
- Schema validation (required fields, types, ranges)
- Timestamp consistency (observation vs publication vs retrieval)
- Unit normalization (USD, %, basis points)
- Duplicate detection (source_id + asset_id + observation_ts)
- Stale data detection (configurable max age per source)
- Suspicious change detection (e.g., >50% single-day price move)

### 5.4 Deterministic Analysis Engine (Planned)
Pure Python, reproducible from stored observations + config:
- Returns: daily, weekly, monthly, quarterly, yearly
- Rolling volatility: 20d, 60d, 120d windows
- Drawdowns: peak-to-trough, current drawdown
- Relative performance: asset vs asset, asset vs basket
- Rolling correlations: 60d, 120d windows
- Volume anomalies: z-score vs 60d history
- Configurable thresholds (percentile-based, volatility-normalized)

### 5.5 Research & Interpretation (Planned)
- Inputs: structured signals + verified source excerpts
- Outputs: research reports with required sections
- Verification: every material claim traced to source
- Uncertainty: explicit, not suppressed
- No causation from correlation

### 5.6 Persistent Thesis Tracking (Schema Only)
- Structured records: ID, hypothesis, assets, horizon, evidence, counterevidence, assumptions, invalidation conditions, confidence, status, versions, outcome
- Statuses: Active, Strengthened, Weakened, Invalidated, Expired, Completed
- Immutable history — revisions create new versions

---

## 6. Database Schema (SQLite)

### Core Tables

```sql
-- Data source registry
CREATE TABLE data_sources (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,  -- 'macro', 'crypto', 'commodity', 'news'
    base_url TEXT,
    rate_limit_rpm INTEGER,
    requires_auth BOOLEAN DEFAULT 0,
    config_json TEXT,  -- additional provider-specific config
    enabled BOOLEAN DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Raw market observations
CREATE TABLE market_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL REFERENCES data_sources(id),
    asset_id TEXT NOT NULL,  -- e.g., 'BTC', 'ETH', 'GOLD', 'COPPER', 'DXY', 'US10Y'
    observation_ts TEXT NOT NULL,  -- UTC ISO8601, when the value refers to
    publication_ts TEXT,           -- when source published it (if known)
    retrieval_ts TEXT NOT NULL DEFAULT (datetime('now')),  -- when we fetched it
    value REAL NOT NULL,
    unit TEXT NOT NULL,  -- 'USD', 'PCT', 'BPS', 'INDEX'
    source_url TEXT,
    quality_status TEXT NOT NULL DEFAULT 'valid',  -- 'valid', 'stale', 'suspect', 'invalid'
    quality_notes TEXT,
    UNIQUE(source_id, asset_id, observation_ts)
);

-- Economic observations (similar structure, separate for clarity)
CREATE TABLE economic_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL REFERENCES data_sources(id),
    indicator_id TEXT NOT NULL,  -- e.g., 'FEDFUNDS', 'CPIAUCSL', 'DGS10'
    observation_ts TEXT NOT NULL,
    publication_ts TEXT,
    retrieval_ts TEXT NOT NULL DEFAULT (datetime('now')),
    value REAL NOT NULL,
    unit TEXT NOT NULL,
    source_url TEXT,
    quality_status TEXT NOT NULL DEFAULT 'valid',
    quality_notes TEXT,
    UNIQUE(source_id, indicator_id, observation_ts)
);

-- News and official events
CREATE TABLE news_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL REFERENCES data_sources(id),
    event_id TEXT NOT NULL,  -- source-specific identifier
    title TEXT NOT NULL,
    summary TEXT,
    url TEXT NOT NULL,
    published_ts TEXT NOT NULL,
    retrieval_ts TEXT NOT NULL DEFAULT (datetime('now')),
    category TEXT,  -- 'central_bank', 'regulatory', 'macro_release', 'commodity_report', 'exchange_incident'
    assets_mentioned TEXT,  -- JSON array of asset IDs
    importance_score INTEGER DEFAULT 1,  -- 1-5
    deduplication_hash TEXT,  -- for syndicated content dedup
    UNIQUE(source_id, event_id)
);

-- Calculated signals
CREATE TABLE calculated_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_type TEXT NOT NULL,  -- 'return', 'volatility', 'drawdown', 'correlation', 'anomaly'
    asset_id TEXT NOT NULL,
    window TEXT NOT NULL,  -- e.g., '1d', '7d', '30d', '60d', '120d'
    value REAL NOT NULL,
    threshold REAL,  -- if anomaly, the threshold that was crossed
    severity TEXT,  -- 'info', 'watch', 'alert'
    calculation_ts TEXT NOT NULL DEFAULT (datetime('now')),
    input_observation_ids TEXT,  -- JSON array of market_observations ids used
    config_hash TEXT,  -- hash of config used for reproducibility
    UNIQUE(signal_type, asset_id, window, calculation_ts)
);

-- Research reports
CREATE TABLE research_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_type TEXT NOT NULL,  -- 'daily_brief', 'investigation', 'weekly_deep_dive', 'thesis_update'
    title TEXT NOT NULL,
    content_markdown TEXT NOT NULL,
    generated_ts TEXT NOT NULL DEFAULT (datetime('now')),
    trigger_signal_ids TEXT,  -- JSON array of calculated_signals ids
    source_observation_ids TEXT,  -- JSON array of observations cited
    source_references TEXT,  -- JSON array of URL and typed database references
    external_id TEXT,  -- immutable idempotency key for imported Hermes artifacts
    producer TEXT,  -- agent/workflow role that produced this draft
    status TEXT NOT NULL DEFAULT 'draft',  -- 'draft', 'delivered', 'archived'
    delivered_via TEXT,  -- 'telegram', 'file'
    delivered_ts TEXT
);

-- Investment theses
CREATE TABLE investment_theses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thesis_id TEXT NOT NULL UNIQUE,  -- human-readable ID like 'THESIS-001'
    hypothesis TEXT NOT NULL,
    assets TEXT NOT NULL,  -- JSON array
    expected_horizon TEXT NOT NULL,  -- e.g., '3m', '6m', '12m'
    supporting_evidence TEXT,  -- JSON array of citation objects
    counterevidence TEXT,      -- JSON array
    assumptions TEXT,          -- JSON array
    invalidation_conditions TEXT,  -- JSON array
    confidence INTEGER NOT NULL,  -- 1-100
    confidence_rationale TEXT,
    status TEXT NOT NULL DEFAULT 'active',  -- 'active', 'strengthened', 'weakened', 'invalidated', 'expired', 'completed'
    version INTEGER NOT NULL DEFAULT 1,
    parent_thesis_id INTEGER REFERENCES investment_theses(id),  -- for version chain
    created_ts TEXT NOT NULL DEFAULT (datetime('now')),
    updated_ts TEXT NOT NULL DEFAULT (datetime('now')),
    reviewed_ts TEXT,
    outcome TEXT,  -- final outcome when completed/expired
    outcome_ts TEXT
);

-- Thesis evidence (detailed, queryable)
CREATE TABLE thesis_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thesis_id INTEGER NOT NULL REFERENCES investment_theses(id),
    evidence_type TEXT NOT NULL,  -- 'supporting', 'counter', 'neutral'
    source_type TEXT NOT NULL,  -- 'observation', 'signal', 'news', 'report'
    source_id INTEGER NOT NULL,  -- FK to respective table
    description TEXT NOT NULL,
    weight INTEGER DEFAULT 1,  -- 1-5 importance
    added_ts TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Alerts
CREATE TABLE alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level INTEGER NOT NULL,  -- 1, 2, 3
    rule_id TEXT NOT NULL,  -- references alert_rules.toml
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    asset_ids TEXT,  -- JSON array
    signal_ids TEXT,  -- JSON array of calculated_signals
    triggered_ts TEXT NOT NULL DEFAULT (datetime('now')),
    acknowledged_ts TEXT,
    resolved_ts TEXT,
    status TEXT NOT NULL DEFAULT 'active',  -- 'active', 'acknowledged', 'resolved', 'suppressed'
    dedup_key TEXT,  -- for deduplication
    cooldown_until TEXT  -- prevent re-alert
);

-- Paper decisions (hypothetical)
CREATE TABLE paper_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thesis_id INTEGER NOT NULL REFERENCES investment_theses(id),
    decision_type TEXT NOT NULL,  -- 'buy', 'sell', 'hold', 'reduce', 'increase'
    asset_id TEXT NOT NULL,
    target_allocation_pct REAL,  -- target portfolio percentage
    current_allocation_pct REAL,
    reasoning TEXT NOT NULL,
    entry_price_target REAL,
    stop_loss_price REAL,
    take_profit_price REAL,
    status TEXT NOT NULL DEFAULT 'proposed',  -- 'proposed', 'approved', 'rejected', 'executed_paper', 'closed'
    proposed_ts TEXT NOT NULL DEFAULT (datetime('now')),
    approved_ts TEXT,
    executed_ts TEXT,
    closed_ts TEXT,
    outcome_pnl_pct REAL  -- paper P&L when closed
);

-- System runs (audit trail)
CREATE TABLE system_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_type TEXT NOT NULL,  -- 'collection', 'analysis', 'research', 'brief', 'alert'
    component TEXT NOT NULL,  -- e.g., 'fred_collector', 'signal_engine', 'daily_brief'
    started_ts TEXT NOT NULL,
    completed_ts TEXT,
    status TEXT NOT NULL,  -- 'running', 'success', 'partial_failure', 'failed'
    observations_collected INTEGER DEFAULT 0,
    signals_calculated INTEGER DEFAULT 0,
    alerts_generated INTEGER DEFAULT 0,
    error_message TEXT,
    config_hash TEXT
);

-- Indexes for common queries
CREATE INDEX idx_market_obs_asset_ts ON market_observations(asset_id, observation_ts);
CREATE INDEX idx_econ_obs_indicator_ts ON economic_observations(indicator_id, observation_ts);
CREATE INDEX idx_signals_asset_ts ON calculated_signals(asset_id, calculation_ts);
CREATE INDEX idx_alerts_status_ts ON alerts(status, triggered_ts);
CREATE INDEX idx_theses_status ON investment_theses(status);
CREATE INDEX idx_runs_type_ts ON system_runs(run_type, started_ts);
```

---

## 7. Configuration Files

### `config/settings.toml`
```toml
[database]
path = "data/investment_intelligence.db"
backup_interval_hours = 24
backup_retention_days = 30

[collection]
# Global collection settings
default_timeout_seconds = 30
max_retries = 3
backoff_base_seconds = 2
max_backoff_seconds = 60

[collectors.fred]
enabled = true
api_key_env = "FRED_API_KEY"
base_url = "https://api.stlouisfed.org/fred"
series_ids = [
    "FEDFUNDS",      # Effective Federal Funds Rate
    "DGS2",          # 2-Year Treasury Constant Maturity Rate
    "DGS10",         # 10-Year Treasury Constant Maturity Rate
    "DGS30",         # 30-Year Treasury Constant Maturity Rate
    "T10Y2Y",        # 10-Year minus 2-Year Treasury Spread
    "CPIAUCSL",      # CPI All Urban Consumers
    "CPILFESL",      # Core CPI
    "PCEPI",         # PCE Price Index
    "PCECTPI",       # Core PCE
    "UNRATE",        # Unemployment Rate
    "DTWEXBGS",      # Broad Dollar Index
    "FINANCIAL_STRESS_INDEX",  # If available
]
update_frequency_hours = 24
max_age_hours = 48

[collectors.coingecko]
enabled = true
base_url = "https://api.coingecko.com/api/v3"
assets = ["bitcoin", "ethereum"]
vs_currency = "usd"
days_history = 365
update_frequency_hours = 1
max_age_hours = 4
rate_limit_rpm = 50

[collectors.world_bank]
enabled = true
base_url = "https://api.worldbank.org/v2"
indicators = [
    "GOLD",      # Gold price (if available)
    "COPPER",    # Copper price (if available)
]
# Alternative: use FRED for gold (GOLDPMGBD228NLBM) and copper (PCOPPUSDM)
update_frequency_hours = 24
max_age_hours = 48

[analysis]
# Signal calculation windows
return_windows = ["1d", "7d", "30d", "90d", "180d", "365d"]
volatility_windows = ["20d", "60d", "120d"]
correlation_windows = ["60d", "120d"]
drawdown_lookback_days = 252

# Anomaly thresholds (percentile-based, volatility-normalized)
anomaly = {
    return_zscore_threshold = 2.5,
    volatility_change_threshold = 0.5,  # 50% change in rolling vol
    correlation_breakdown_threshold = 0.3,
    volume_zscore_threshold = 3.0,
}

[research]
llm_provider = "nvidia"
llm_model = "nvidia/nemotron-3-ultra-550b-a55b"
llm_base_url = "https://integrate.api.nvidia.com/v1"
llm_timeout_seconds = 120
max_context_chars = 15000
verification_required = true

[alerts]
# Level 1: Observation - daily digest only
# Level 2: Investigation - trigger research
# Level 3: Risk - immediate notification
deduplication_window_hours = 24
cooldown_hours = {
    level_1 = 0,
    level_2 = 12,
    level_3 = 6,
}
escalation = {
    level_2_unacknowledged_hours = 48,  # escalate to level 3
    level_3_unacknowledged_hours = 24,
}

[notifications]
telegram_enabled = true
telegram_chat_id_env = "TELEGRAM_CHAT_ID"  # if needed
fallback_to_file = true
reports_dir = "reports"

[scheduler]
timezone = "UTC"
collection_jobs = [
    { name = "fred_macro", cron = "0 6 * * *", collector = "fred" },
    { name = "crypto_prices", cron = "0 * * * *", collector = "coingecko" },
    { name = "commodities", cron = "0 7 * * *", collector = "world_bank" },
]
analysis_job = { name = "signal_calculation", cron = "15 6 * * *" }
daily_brief_job = { name = "daily_brief", cron = "30 6 * * *" }
weekly_deep_dive_job = { name = "weekly_deep_dive", cron = "30 6 * * 1" }  # Monday
```

### `config/alert_rules.toml`
```toml
# Alert rule definitions referenced by alert engine

[[rules]]
id = "macro_rate_change"
name = "Significant Policy Rate Change"
level = 2
description = "Fed funds rate or 10Y yield changes >25bps in a week"
condition = "abs(weekly_change_bps) > 25"
assets = ["DGS10", "FEDFUNDS"]
cooldown_hours = 24

[[rules]]
id = "crypto_volatility_spike"
name = "Crypto Volatility Spike"
level = 2
description = "30-day rolling volatility increases >50% week-over-week"
condition = "vol_30d_change_pct > 50"
assets = ["BTC", "ETH"]
cooldown_hours = 12

[[rules]]
id = "crypto_drawdown_deep"
name = "Deep Crypto Drawdown"
level = 3
description = "BTC or ETH drawdown from 1-year high exceeds 30%"
condition = "drawdown_pct > 30"
assets = ["BTC", "ETH"]
cooldown_hours = 24

[[rules]]
id = "copper_gold_ratio_shift"
name = "Copper/Gold Ratio Regime Shift"
level = 2
description = "Copper/Gold ratio crosses 200-day moving average with volume confirmation"
condition = "ratio_crosses_ma200 AND volume_above_avg"
assets = ["COPPER", "GOLD"]
cooldown_hours = 48

[[rules]]
id = "yield_curve_inversion"
name = "Yield Curve Inversion"
level = 3
description = "2s10s spread inverts (goes negative)"
condition = "T10Y2Y < 0"
assets = ["T10Y2Y"]
cooldown_hours = 168  # weekly

[[rules]]
id = "dollar_strength_extreme"
name = "Extreme Dollar Strength"
level = 2
description = "DXY exceeds 95th percentile of 5-year range"
condition = "dxy_percentile_5y > 95"
assets = ["DTWEXBGS"]
cooldown_hours = 72

[[rules]]
id = "data_quality_degraded"
name = "Data Source Degraded"
level = 3
description = "Critical data source returning stale or invalid data"
condition = "stale_hours > max_age_hours OR quality_status != 'valid'"
assets = []
cooldown_hours = 6
```

---

## 8. Deviations from Specification

| Spec Section | Deviation | Rationale |
|--------------|-----------|-----------|
| Part III.6 | Using SQLite instead of considering vector DB | Spec says "Do not build a vector database into version one unless a concrete retrieval requirement demonstrates that SQLite and ordinary text search are insufficient" — SQLite FTS5 is sufficient for v1 |
| Part IV.8 | Starting with CoinGecko (free) instead of CCXT | CCXT requires exchange API keys; CoinGecko free tier sufficient for price/volume OHLCV |
| Part IV.8 | World Bank commodity API for gold/copper | Need to verify availability; FRED has GOLDPMGBD228NLBM and PCOPPUSDM as fallback |
| Part V.10 | Added `system_runs` table for audit trail | Operational visibility |
| Part V.10 | Added `config_hash` to signals for reproducibility | Explicit requirement for reproducible calculations |
| Part IX.20 | Phase 0 audit was documented, then a partial Phase 1 implementation was started | Build status is now tracked in `BUILD_STATUS.md`; implementation remains incomplete |
| Part III.6 | Market and economic observation values use SQLite floating-point columns | Preserves provider values across USD, percentages, indices, and ratios without a lossy unit-agnostic integer conversion; signal values remain scaled integers |

---

## 9. Risk Register

| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| FRED API key not available | Medium | High | Use public FRED series without key (limited); request key if needed |
| World Bank commodity API unavailable | Medium | Medium | Fallback to FRED gold/copper series |
| CoinGecko rate limits too restrictive | Low | Medium | Implement caching, respect limits, consider paid tier later |
| NVIDIA NIM API changes/quota | Low | High | Monitor usage; have fallback to OpenRouter (configured in Hermes) |
| SQLite concurrent access issues | Low | Low | Single-writer design; WAL mode enabled |
| Hermes cron job overlaps | Medium | Medium | Use single scheduler, job locking, idempotent runs |
| Telegram delivery failures | Low | Medium | Fallback to local file storage, retry logic |

---

## 10. Next Steps

1. Complete remaining Phase 1 work: provider-mocked tests, additional primary sources, OHLC support, and backup/recovery checks.
2. Complete Phase 2: configurable signal thresholds, anomaly rules, non-daily cadence handling, and end-to-end evaluation.
3. In Hermes, inspect the installed capabilities and enforce least-privilege permissions before enabling the prompts and CLI workflow.
4. Validate Hermes collection, independent criticism, synthesis, persistence, scheduling, and alert behavior against failures and hostile source content.
5. Add point-in-time evaluation and thesis/paper tracking in later phases.

## 11. Verified Implementation Snapshot (2026-10-12)

- CoinGecko returned and persisted 2,204 valid BTC/ETH observations in the local SQLite database.
- Cointelegraph's public RSS feed was collected successfully in repeated runs: each returned 30 items, and the database retained exactly 30 unique news records.
- RSS item provenance, publication times, configured category, keyword asset matches, and quality status are persisted. Existing databases receive additive news-quality columns during initialization.
- The local CLI initializes the schema and lists configured sources.
- FRED and commodity collectors are implemented, but no live FRED collection was verified; an API key is required.
- Deterministic returns, sample volatility, maximum drawdown, relative performance, and Pearson correlation are calculated from valid daily observations and persisted with input IDs and a configuration hash.
- The first run persisted 20 signals from BTC/ETH history. 365-day returns were skipped because the collected history did not span enough distinct daily observations; gold/copper signals await FRED data.
- The CLI exposes bounded JSON context with freshness and recent run status, plus import/list/show commands for immutable sourced research drafts.
- The Hermes prompt pack includes source research, crypto and macro analysis, independent evidence criticism, synthesis, and workflow improvement roles under a shared zero-trust policy.
- Automated tests: 29 passed. Ruff passed on changed Python files. The local database schema migration and JSON context/research-list commands succeeded.
- The local branch tracks `origin/master` at the provided repository. The current implementation changes are uncommitted; network DNS prevented a fresh remote check, and nothing was pushed.

---

*Status corrected: 2026-10-12 — partial Phase 1, basic Phase 2, and Hermes handoff prepared; see `BUILD_STATUS.md`.*
