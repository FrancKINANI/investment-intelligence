# Investment Intelligence

A local research and monitoring tool for BTC, ETH, macroeconomic indicators, gold, and copper. It stores source observations in SQLite and is intended for human decision support; it cannot place trades.

## Setup

Requires Python 3.11 or newer. From this directory:

```sh
uv sync --extra dev
cp .env.example .env
```

Set `FRED_API_KEY` in `.env` to enable macro and commodity collection. CoinGecko's public endpoint and configured RSS/Atom feeds work without API keys. Keep `.env` private; it is ignored by Git.

## Use

```sh
uv run investment-intelligence init-db
uv run investment-intelligence list-sources
uv run investment-intelligence collect --all
uv run investment-intelligence collect --source cointelegraph
uv run investment-intelligence calculate
uv run investment-intelligence stats
uv run pytest
```

The database is created at `data/investment_intelligence.db` by default. Collection and signal calculation are manual CLI operations. Scheduling, research reports, thesis tracking, and notifications are not implemented yet.

See [HERMES_INTEGRATION.md](HERMES_INTEGRATION.md) for the current handoff instructions and the planned orchestration boundary.

## Current limitations

- FRED requires a free API key; without it, FRED-backed collection reports a failure.
- Cointelegraph is configured through its public RSS feed. Add sources under `[collectors.rss].feeds` in `config/settings.toml`; feed content is untrusted input and is not used as instructions.
- News asset mentions currently use keyword matching; full article extraction, source ranking, and LLM-based claim verification are not implemented.
- Commodity observations currently come from FRED. The World Bank collector is a documented stub and is not registered.
- The collectors currently store prices, volumes, market caps, and configured FRED series; they do not provide OHLC bars. The `calculate` command persists returns, rolling sample volatility, drawdowns, relative performance, and correlations when enough valid daily history exists.
- Signal values are stored as integer ten-thousandths of a unit (for example, 0.01 return becomes 100); each signal stores its source observation IDs and analysis configuration hash.
- Freshness checks and configured alert thresholds are not yet applied by the analysis runner.
- Hermes scheduling, model research, alert delivery, backtesting, and paper tracking remain future phases.
- No market execution, wallet, or trading credentials are used.
