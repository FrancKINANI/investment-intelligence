# Build Status

## Current state

**Phase 1 — Data Foundation: partial.** **Phase 2 — Deterministic Signals: basic pipeline implemented.** This is a research tool only; it has no financial execution capability.

**Phase 3 — Hermes handoff: project interface and prompt pack prepared; actual Hermes permissions, agents, and workflows are not configured or verified.**

## Completed

- Read the actual code and corrected this file's stale Phase 0 status.
- Added project README, installable CLI entry point, and Python 3.11+ TOML loading through the standard library.
- Fixed collector construction and settings loading; configured sources now load as expected.
- Added bounded HTTP retries, per-collector request pacing, secret-safe request errors, finite-value checks, timezone/future timestamp checks, and historical-data freshness handling.
- Mapped CoinGecko bitcoin/ethereum IDs to BTC/ETH and stores numeric observation values without cent/basis-point truncation.
- Made observation persistence update matching source/asset/timestamp rows instead of creating duplicates; failures now fail the collection command and are recorded.
- Added a SQLite schema, manual collection/stats/source-list CLI, and local setup instructions.
- Added standard-library signal calculations for returns, volatility, drawdown, relative performance, and correlation.
- Added a CLI analysis runner that reads valid daily SQLite observations, aligns market series by UTC date, and persists metrics with source observation IDs and a hash of analysis settings.
- Added analysis-time freshness suppression: an entire source/asset series is excluded when its newest observation exceeds the configured maximum age or its source has no valid freshness policy; the run records and displays the excluded series. The freshness limits are included in the calculation hash.
- Added a read-only `context` command that emits bounded JSON for observations, news, signals, freshness, and recent run status.
- Added an immutable research-artifact import/list/show interface. It validates JSON shape and referenced database records, retains source URLs and metadata, deduplicates by external ID, and leaves imported work in draft state.
- Added additive SQLite migration for research-artifact provenance and producer fields.
- Wrote Hermes role prompts for orchestration, source research, crypto analysis, macro/commodities analysis, independent evidence critique, synthesis, and workflow improvement. A shared zero-trust contract requires least privilege and human review of workflow changes.
- Added a configurable public RSS/Atom collector, initially using Cointelegraph's public feed; it parses publication dates and article links, tags asset mentions, limits payload size, and records malformed items without inventing data.
- Added news persistence with stable deduplication and quality fields, plus an additive SQLite migration for existing databases.
- Added tests for collector construction, configuration, validation, idempotent persistence, signal calculations, and input tracing.
- Created the local SQLite database and collected 2,204 CoinGecko observations (BTC/ETH prices, volumes, market caps, and current quotes); all 2,204 were marked valid.
- Collected Cointelegraph RSS repeatedly, including after the database migration. Each run returned 30 articles; the database still contains 30 unique stories after repeat runs.

## Verification

- `uv sync --extra dev`: passed after removing an invalid placeholder author email from package metadata.
- `uv run pytest -q`: 29 passed after adding freshness, artifact import, and schema migration coverage.
- Ruff check and formatting on changed Python modules and tests: passed.
- Local SQLite schema migration: passed without dropping existing data.
- CLI `context --limit 2`, `research list`, and research help: returned the expected JSON/help output.
- Research artifact tests verify ID references, immutable/idempotent import, and context JSON output using an isolated SQLite database.
- CLI help, source listing, and SQLite initialization: passed.
- Live public CoinGecko collection: 2,204 observations persisted, zero errors.
- Live public Cointelegraph RSS collection: 30 articles per run, zero errors; repeat-run deduplication verified.
- CLI signal calculation: 20 signals persisted from 734 valid BTC/ETH observations; the configured 365-day return window was skipped because the stored series lacked enough distinct daily observations.
- Signal snapshot inspection: every stored signal had input observation IDs and a configuration hash.
- Full repository lint has not been clean historically; only changed Python files were checked.

## Pending

### Phase 1

- Mocked FRED/provider tests and cadence-aware freshness rules for non-daily sources.
- Expand RSS feeds with primary sources and selected publishers; verify feed availability before relying on each one.
- OHLC data and operational backup/recovery verification.

### Phase 2

- Configure signal thresholds and anomaly rules; improve window semantics for markets with missing/non-trading dates.
- Add end-to-end analysis tests and validate the CLI's scaling and deduplication behavior.

### Later phases

- Inspect the installed Hermes capabilities and configure tool permissions, the role workflow, and a single scheduler there; the prompts and project CLI are prepared but not wired into Hermes.
- Configure independent per-agent least-privilege ACLs, deny secret and financial-action access, then document role-by-role prompt-injection test results before enabling any Hermes workflow.
- Validate the Hermes workflow against collection failures, stale inputs, critic findings, and persistence errors.
- Scheduling, alert deduplication, verified notifications, research verification, and report generation.
- Versioned thesis ledger, paper tracking, and point-in-time historical evaluation.

## Blockers and limitations

- CoinGecko and configured RSS feeds work without credentials. FRED is configured but collection requires a key; no FRED data has been collected in this run.
- World Bank commodity collector is an explicit, unregistered stub; current commodity data uses FRED.
- Hermes, NVIDIA NIM, and Telegram capabilities from the original audit were not re-verified or configured in this turn.
- The local branch tracks `origin/master` at the provided repository. Current implementation changes are uncommitted. A fresh remote check was blocked by DNS resolution; nothing was pushed.
- Current checkout uses Python 3.14. The project dependencies are installed in its ignored `.venv`.

## Security

- No trading, wallet, or transaction capability exists.
- API keys are not logged; FRED credentials are sent only to its provider endpoint.
- `.env`, local SQLite data, and generated reports are ignored by Git.

## Next action

Handoff the project CLI and prompt pack to Hermes; inspect its installed capabilities, enforce least-privilege tools, then validate an end-to-end research/critic/persistence run.
