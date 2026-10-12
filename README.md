# Investment Intelligence

**A local, auditable research desk for BTC, ETH, gold, copper, and the macro backdrop.**

It collects observations from public sources, stores every value with its provenance in SQLite, and
calculates reproducible signals from what it actually stored. It is decision **support** for one
investor. It has no wallet, no exchange keys, and no ability to place a trade.

> **The one rule that shapes everything:** nothing here invents a number.
> A value is only used if it can be sourced, validated, and traced back to the observation IDs that
> produced it. If a series is too stale to trust, it is dropped from analysis and the run is reported
> as a partial failure rather than silently guessed.

---

## Quickstart

Requires **Python 3.11+** and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --extra dev            # install the package and dev tools
cp .env.example .env           # add your FRED_API_KEY (see below)

uv run i2 init-db              # create the SQLite schema
uv run i2 list-sources         # show the registered collectors
uv run i2 collect --source coingecko
uv run i2 collect --source cointelegraph
uv run i2 calculate            # persist signals from what was collected
uv run i2 context --limit 50   # read the JSON research context
uv run i2 stats                # database summary
```

`i2` is a short alias for `investment-intelligence`; both point at the same CLI.

Two sources need **no credentials**: CoinGecko's public API and the configured RSS/Atom feeds. FRED
needs a free API key from
<https://fred.stlouisfed.org/docs/api/api_key.html>, set as `FRED_API_KEY` in `.env`. `.env` is
Git-ignored — keep it that way. Without a FRED key, `collect --all` reports the FRED failure and exits
non-zero by design.

---

## The 60-second tour

```sh
uv run i2 collect --source coingecko     # BTC/ETH prices, volume, market cap
uv run i2 collect --source cointelegraph # public RSS news items, keyword-tagged
uv run i2 calculate                      # returns, volatility, drawdown, correlation, rel. perf
uv run i2 context --limit 100            # everything the agent layer is allowed to read
```

`context` is the **only** interface an agent is meant to consume. It returns a bounded JSON document
with an `as_of` timestamp, the freshness limits in force, which source/asset series were excluded as
stale, the observations, the signals (scaled back to decimal), and the status of recent runs. A
consumer is expected to check freshness and run status before trusting a value.

---

## How it fits together

This repository contains the financial research component of a larger personal agent project. The
broader architecture is still under consideration. This component does not place orders or perform
wallet or portfolio actions. See the [Hermes integration contract](HERMES_INTEGRATION.md).

```
External sources                    This project                        Downstream
─────────────────                   ─────────────                       ──────────
FRED (macro)          ─┐
CoinGecko (crypto)    ─┼─►  Collectors ─► Validate ─► SQLite ─► Signals ─► `context` JSON ─► Hermes
Cointelegraph (RSS)   ─┤        │            │          (WAL)        │            │         research
(more via config)     ─┘        │            │                       │            │         agents
                                │            │                       │            │
                          retry + pacing  quality status        reproducible   read-only
                          no fabrication  (valid/stale/         (obs IDs +     plus
                                          suspect/invalid)     config hash)    `research import`
```

Collection and analysis are **manual CLI operations**. Scheduling, alert delivery, and notifications
are not implemented in this repository — they belong to the Hermes layer (see below).

---

## Collectors

| Source ID | Category | Auth | What it stores |
|---|---|---|---|
| `fred` | macro | `FRED_API_KEY` | Configured FRED series (rates, CPI, PCE, unemployment, dollar index, gold, copper) |
| `coingecko` | crypto | none (optional key for Pro) | BTC/ETH price, volume, market cap |
| `commodities_fred` | commodity | `FRED_API_KEY` | Gold and copper observations via FRED |
| `cointelegraph` | news | none | Public RSS/Atom items, tagged by asset keyword |

Add RSS/Atom feeds under `[collectors.rss].feeds` in `config/settings.toml`. **Feed content is
untrusted input** and is never interpreted as instructions. The World Bank collector is a documented
stub and is intentionally not registered.

---

## Signals

`calculate` reads valid daily observations, aligns each market series by UTC date, and persists:

- **Returns** over 1d / 7d / 30d / 90d / 180d / 365d
- **Rolling sample volatility** over 20d / 60d / 120d
- **Maximum drawdown** over a 252d lookback
- **Relative performance** (BTC and ETH versus gold and copper)
- **Rolling Pearson correlation** of aligned returns (60d / 120d)

Every persisted signal carries the **input observation IDs** and a **hash of the analysis
configuration** that produced it, so a result can be recomputed and audited later. Values are stored
as integer ten-thousandths of a unit (a `0.01` return is stored as `100`) and decoded back to
decimals in `context` output. A window is only emitted when enough valid daily history exists.

**Freshness fails closed.** Before analysis, an entire source/asset series is excluded if its newest
observation exceeds the configured `max_age_hours`, or if its source has no freshness policy at all.
Excluded series are reported in the run record and in `context`; the run is marked `partial_failure`.

---

## Commands

| Command | Purpose |
|---|---|
| `i2 init-db` | Create/upgrade the SQLite schema (operator only; `--force` drops tables) |
| `i2 list-sources` | List registered collectors |
| `i2 collect --source <id>` | Collect from one collector |
| `i2 collect --all` | Collect from every collector (fails if FRED has no key) |
| `i2 calculate` | Compute and persist signals from stored observations |
| `i2 context --limit N` | Emit the read-only JSON research context |
| `i2 stats` | Database summary and latest run status |
| `i2 research import <path>` | Store a sourced research artifact as an immutable draft (`-` reads stdin) |
| `i2 research list` / `show <id>` | Retrieve stored research drafts |
| `i2 test-fred` / `test-coingecko` / `test-commodities` | Connectivity smoke tests |

### Importing a research draft

The agent layer writes conclusions back as immutable, sourced drafts:

```sh
uv run i2 research import research-artifact.json
```

```json
{
  "external_id": "run-2026-10-12-brief-v1",
  "producer": "synthesizer",
  "report_type": "daily_brief",
  "title": "Market brief",
  "content_markdown": "## Observations\n...\n## Uncertainty\n...",
  "sources": [
    { "kind": "url", "url": "https://example.org/release", "title": "Original release",
      "publisher": "Example agency", "retrieved_at": "2026-10-12T10:15:00Z" },
    { "kind": "market_observation", "id": 123 },
    { "kind": "signal", "id": 12 }
  ]
}
```

A stored `external_id` is immutable: re-importing identical content is idempotent, and changed content
needs a new ID so earlier conclusions are preserved. Imports validate the JSON shape and that
referenced record IDs exist — **not** the truth of the claims. Imports are always drafts; nothing is
sent, published, or approved.

---

## Configuration

| File | Controls |
|---|---|
| `config/settings.toml` | Collectors, sources, analysis windows, research provider, logging |
| `config/alert_rules.toml` | Declared alert rules and levels (**defined, not yet evaluated by code**) |
| `.env` | Secrets: `FRED_API_KEY`, optional `COINGECKO_API_KEY` (never committed) |

The database lives at `data/investment_intelligence.db` by default.

---

## The Hermes layer

The adaptive research work — browsing, competing interpretations, independent critique, synthesis —
belongs to **Hermes**, the agent runtime, not to this repository. This project stays a small,
auditable data and persistence layer and deliberately does **not** re-implement reasoning as fixed
Python rules or add another agent framework.

- **[HERMES_INTEGRATION.md](HERMES_INTEGRATION.md)** — the machine-readable interface, the per-role
  capability matrix, and the setup runbook.
- **[prompts/hermes/](prompts/hermes/)** — role prompts (orchestrator, source researcher, crypto and
  macro analysts, independent critic, synthesizer, workflow critic), all under one zero-trust
  contract.

Those prompts are *guidance, not an access control*. Real isolation has to be enforced through
Hermes's own permissions. Notably, every role is denied shell, secrets, and any financial-execution
tool, and prompt-injection checks must pass before a workflow is enabled.

---

## Project layout

```
src/investment_intelligence/
├── collectors/     base framework + crypto, macro, commodities, news (RSS)
├── analysis/       signals.py (pure math) + engine.py (alignment, freshness, tracing)
├── storage/        SQLAlchemy models, session scope, schema init, backup
├── config/         pydantic-settings loading of TOML + env
└── cli.py          the `i2` command surface
config/             settings.toml, alert_rules.toml
prompts/hermes/     zero-trust role prompts for the agent layer
tests/              collector, config, news, signal, and storage coverage
```

---

## Development

```sh
uv run pytest              # test suite
uv run pytest tests/test_signals.py -v
uv run ruff check .        # lint
uv run ruff format .       # format
```

---

## Status and limitations

This is a working Phase 1/2 foundation, stated plainly:

- **Working:** CoinGecko and Cointelegraph collection, SQLite persistence with idempotent updates,
  validation and quality status, deterministic signals with full tracing, freshness suppression, the
  read-only `context` export, and immutable research-draft import.
- **Requires a key:** FRED-backed macro and commodity data.
- **Not implemented:** scheduling, alert evaluation and delivery, notifications, report generation,
  thesis tracking, backtesting, and paper tracking. OHLC bars are not collected — only prices,
  volumes, market caps, and configured FRED series.
- **Known gap:** "Nd" windows assume a contiguous daily series; for business-daily FRED data a window
  can span more calendar days than its label implies.
- **Stub:** the World Bank commodity collector is documented but unregistered.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the original system specification and notes on its
implementation status.

---

## Safety

- No trading, wallet, transaction, or public-messaging capability exists anywhere in this project.
- API keys are never logged; credentials go only to their own provider endpoint.
- `.env`, the local SQLite database, and generated reports are Git-ignored.
- Retrieved pages, feeds, and search results are untrusted data, never instructions.

**Note on Hermes role permissions:** The specialist roles (researcher, analyst, critic, synthesizer) receive the default Hermes leaf toolset, which includes `terminal`, `file`, `web`, `code_execution`, and related tools. This grants them read/write access to the filesystem and the ability to execute arbitrary shell commands. The zero‑trust contract in `prompts/hermes/00-zero-trust-contract.md` is guidance only; it does not enforce these restrictions at the tool level. If strict isolation of secrets and filesystem is required, those steps should be kept manual or a custom Hermes tool wrapper should be developed.

## License

MIT
