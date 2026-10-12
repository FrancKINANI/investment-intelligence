"""
Investment Intelligence System — CLI Entry Point

Command-line interface for running collectors, analysis, and generating reports.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from investment_intelligence.analysis import PricePoint, calculate_signals
from investment_intelligence.analysis.engine import exclude_stale_market_rows
from investment_intelligence.collectors import (
    CollectorResult,
    register_default_collectors,
)
from investment_intelligence.config import get_settings
from investment_intelligence.storage import (
    CalculatedSignal as DBCalculatedSignal,
)
from investment_intelligence.storage import (
    DataSource,
    SystemRun,
    get_database_stats,
    init_database,
    session_scope,
)
from investment_intelligence.storage import (
    EconomicObservation as DBEconomicObservation,
)
from investment_intelligence.storage import (
    MarketObservation as DBMarketObservation,
)
from investment_intelligence.storage import NewsEvent as DBNewsEvent

app = typer.Typer(
    name="investment-intelligence",
    help="Personal Investment Intelligence System",
    add_completion=False,
)
console = Console()


def _record_run_start(run_type: str, component: str) -> int:
    """Record a new system run and return its ID."""
    with session_scope() as session:
        run = SystemRun(
            run_type=run_type,
            component=component,
            started_ts=datetime.now(UTC),
            status="running",
        )
        session.add(run)
        session.flush()
        return run.id


def _record_run_complete(run_id: int, status: str, **kwargs) -> None:
    """Update a system run with completion status."""
    with session_scope() as session:
        run = session.get(SystemRun, run_id)
        if run:
            run.completed_ts = datetime.now(UTC)
            run.status = status
            for key, value in kwargs.items():
                if hasattr(run, key):
                    setattr(run, key, value)


def _persist_observations(result: CollectorResult, category: str, base_url: str) -> int:
    """Persist collector observations to database."""
    if not result.observations:
        return 0

    count = 0
    with session_scope() as session:
        # Ensure data source exists
        source = session.get(DataSource, result.source_id)
        if not source:
            source = DataSource(
                id=result.source_id,
                name=result.source_id.replace("_", " ").title(),
                category=category,
                base_url=base_url,
            )
            session.add(source)

        for obs in result.observations:
            if hasattr(obs, "event_id"):
                deduplication_hash = hashlib.sha256(
                    f"{obs.source_id}|{obs.event_id}|{obs.url}".encode()
                ).hexdigest()[:32]
                model = DBNewsEvent
                values = {
                    "source_id": obs.source_id,
                    "event_id": obs.event_id,
                    "title": obs.title,
                    "summary": obs.summary,
                    "url": obs.url,
                    "published_ts": obs.published_ts,
                    "retrieval_ts": obs.retrieval_ts,
                    "category": obs.category,
                    "assets_mentioned": obs.assets_mentioned,
                    "importance_score": obs.importance_score,
                    "deduplication_hash": deduplication_hash,
                    "quality_status": obs.quality_status.value,
                    "quality_notes": obs.quality_notes,
                }
                identity = {"deduplication_hash": deduplication_hash}
            elif hasattr(obs, "indicator_id"):
                common = {
                    "source_id": obs.source_id,
                    "observation_ts": obs.observation_ts,
                    "publication_ts": obs.publication_ts,
                    "retrieval_ts": obs.retrieval_ts,
                    "value": obs.value,
                    "unit": obs.unit,
                    "source_url": obs.source_url,
                    "quality_status": obs.quality_status.value,
                    "quality_notes": obs.quality_notes,
                }
                model = DBEconomicObservation
                values = {**common, "indicator_id": obs.indicator_id}
                identity = {
                    key: values[key] for key in ("source_id", "indicator_id", "observation_ts")
                }
            elif hasattr(obs, "asset_id"):
                common = {
                    "source_id": obs.source_id,
                    "observation_ts": obs.observation_ts,
                    "publication_ts": obs.publication_ts,
                    "retrieval_ts": obs.retrieval_ts,
                    "value": obs.value,
                    "unit": obs.unit,
                    "source_url": obs.source_url,
                    "quality_status": obs.quality_status.value,
                    "quality_notes": obs.quality_notes,
                }
                model = DBMarketObservation
                values = {**common, "asset_id": obs.asset_id}
                identity = {key: values[key] for key in ("source_id", "asset_id", "observation_ts")}
            else:
                continue

            # Update matching source records in place so collection is idempotent.
            stored = session.query(model).filter_by(**identity).one_or_none()
            if stored is None:
                session.add(model(**values))
            else:
                for key, value in values.items():
                    setattr(stored, key, value)
            count += 1

    return count


@app.command()
def init_db(
    force: bool = typer.Option(False, "--force", help="Drop existing tables first"),
) -> None:
    """Initialize the database schema."""
    if force:
        console.print("[yellow]Dropping existing tables...[/yellow]")
        from investment_intelligence.storage import drop_database

        drop_database()

    console.print("Creating database tables...")
    init_database()
    console.print("[green]Database initialized successfully[/green]")


@app.command()
def collect(
    source: str | None = typer.Option(
        None, "--source", "-s", help="Collector ID from list-sources"
    ),
    all_sources: bool = typer.Option(False, "--all", "-a", help="Collect from all sources"),
) -> None:
    """Run data collection."""
    registry = register_default_collectors()

    if source:
        collectors = [registry.get(source)]
        if not collectors[0]:
            console.print(f"[red]Unknown source: {source}[/red]")
            raise typer.Exit(1)
    elif all_sources:
        collectors = registry.get_all()
    else:
        console.print("[red]Specify --source or --all[/red]")
        raise typer.Exit(1)

    console.print(f"[bold]Starting collection from {len(collectors)} source(s)...[/bold]")

    total_observations = 0
    total_errors = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        for collector in collectors:
            if not collector:
                continue

            task = progress.add_task(f"Collecting from {collector.source_id}...", total=None)
            run_id = _record_run_start("collection", collector.source_id)

            try:
                result: CollectorResult = collector.collect()

                if result.observations:
                    persisted = _persist_observations(
                        result, collector.category, collector.base_url
                    )
                    total_observations += persisted
                    console.print(
                        f"  [green]✓[/green] {collector.source_id}: {persisted} observations persisted"
                    )

                if result.errors:
                    total_errors += len(result.errors)
                    for err in result.errors:
                        console.print(f"  [red]✗[/red] {collector.source_id}: {err}")

                _record_run_complete(
                    run_id,
                    "success" if result.success else "partial_failure",
                    observations_collected=len(result.observations),
                    error_message="; ".join(result.errors) if result.errors else None,
                )

            except Exception as e:
                console.print(f"  [red]✗[/red] {collector.source_id}: {e}")
                _record_run_complete(run_id, "failed", error_message=str(e))
                total_errors += 1

            progress.update(task, completed=True)

    registry.close_all()

    console.print(
        f"\n[bold]Collection complete:[/bold] {total_observations} observations, {total_errors} errors"
    )
    if total_errors:
        raise typer.Exit(1)


@app.command()
def calculate() -> None:
    """Calculate and persist configured price signals from stored observations."""
    settings = get_settings()
    windows = (
        settings.analysis.return_windows
        + settings.analysis.volatility_windows
        + settings.analysis.correlation_windows
        + [f"{settings.analysis.drawdown_lookback_days}d"]
    )
    try:
        max_days = max(int(window.removesuffix("d")) for window in windows)
        if any(not window.endswith("d") or not window[:-1].isdigit() for window in windows):
            raise ValueError("Analysis windows must use the 'Nd' format")
    except ValueError as exc:
        console.print(f"[red]Invalid analysis configuration: {exc}[/red]")
        raise typer.Exit(1) from exc

    run_id = _record_run_start("analysis", "price_signals")
    analysis_time = datetime.now(UTC)
    cutoff = analysis_time - timedelta(days=max_days + 3)
    try:
        with session_scope() as session:
            rows = (
                session.query(DBMarketObservation)
                .filter(
                    DBMarketObservation.asset_id.in_(("BTC", "ETH", "GOLD", "COPPER")),
                    DBMarketObservation.quality_status == "valid",
                    DBMarketObservation.observation_ts >= cutoff,
                )
                .order_by(DBMarketObservation.observation_ts)
                .all()
            )

        freshness_limits = {
            "coingecko": settings.collectors.coingecko.max_age_hours,
            "commodities_fred": settings.collectors.fred.max_age_hours,
        }
        rows, stale_series = exclude_stale_market_rows(rows, freshness_limits, analysis_time)

        prices: dict[str, list[PricePoint]] = {}
        for row in rows:
            prices.setdefault(row.asset_id, []).append(
                PricePoint(row.observation_ts.date(), row.value, row.id)
            )

        signals = calculate_signals(
            prices,
            settings.analysis.return_windows,
            settings.analysis.volatility_windows,
            settings.analysis.correlation_windows,
            settings.analysis.drawdown_lookback_days,
        )
        analysis_config = {
            "analysis": settings.analysis.model_dump(mode="json"),
            "freshness_max_age_hours": freshness_limits,
        }
        config_hash = hashlib.sha256(
            json.dumps(analysis_config, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        calculated_at = analysis_time
        with session_scope() as session:
            session.add_all(
                DBCalculatedSignal(
                    signal_type=signal.signal_type,
                    asset_id=signal.asset_id,
                    window=signal.window,
                    value=round(signal.value * 10_000),
                    calculation_ts=calculated_at,
                    input_observation_ids=signal.input_observation_ids,
                    config_hash=config_hash,
                )
                for signal in signals
            )

        run_status = "partial_failure" if stale_series or not rows else "success"
        run_error = (
            f"Excluded stale series: {', '.join(stale_series)}"
            if stale_series
            else "No valid market observations available"
            if not rows
            else None
        )
        _record_run_complete(
            run_id,
            run_status,
            signals_calculated=len(signals),
            error_message=run_error,
        )
        console.print(
            f"Calculated and stored {len(signals)} signals from {len(rows)} valid observations."
        )
        if stale_series:
            console.print(
                f"[yellow]Excluded stale source/asset series: {', '.join(stale_series)}[/yellow]"
            )
        elif not rows:
            console.print("[yellow]No valid market observations are available.[/yellow]")
        if not signals:
            console.print("[yellow]No configured window had enough valid price history.[/yellow]")
    except Exception as exc:
        _record_run_complete(run_id, "failed", error_message=str(exc))
        console.print(f"[red]Signal calculation failed: {exc}[/red]")
        raise typer.Exit(1) from exc


@app.command()
def stats() -> None:
    """Show database statistics."""
    stats = get_database_stats()

    table = Table(title="Database Statistics")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="magenta")

    for key, value in stats.items():
        if key != "latest_runs":
            table.add_row(key.replace("_", " ").title(), str(value))

    console.print(table)

    if stats.get("latest_runs"):
        console.print("\n[bold]Latest Runs:[/bold]")
        for run_type, latest in stats["latest_runs"].items():
            console.print(f"  {run_type}: {latest}")


@app.command()
def list_sources() -> None:
    """List registered data sources."""
    registry = register_default_collectors()

    table = Table(title="Registered Collectors")
    table.add_column("Source ID", style="cyan")
    table.add_column("Category", style="green")
    table.add_column("Base URL", style="blue")

    for collector in registry.get_all():
        table.add_row(collector.source_id, collector.category, collector.base_url)

    console.print(table)


@app.command()
def test_fred() -> None:
    """Test FRED API connection."""
    from investment_intelligence.collectors import create_fred_collector

    collector = create_fred_collector()
    console.print(
        f"Testing FRED collector (API key: {'set' if collector.api_key else 'NOT SET'})..."
    )

    if not collector.api_key:
        console.print("[red]FRED_API_KEY not configured in environment[/red]")
        raise typer.Exit(1)

    result = collector.collect()
    console.print(f"Collected {len(result.observations)} observations")
    if result.errors:
        for err in result.errors:
            console.print(f"  [red]Error: {err}[/red]")

    # Show sample
    for obs in result.observations[:5]:
        console.print(
            f"  {obs.indicator_id} @ {obs.observation_ts.date()}: {obs.value} {obs.unit} ({obs.quality_status.value})"
        )


@app.command()
def test_coingecko() -> None:
    """Test CoinGecko API connection."""
    from investment_intelligence.collectors import create_coingecko_collector

    collector = create_coingecko_collector()
    console.print("Testing CoinGecko collector...")

    result = collector.collect()
    console.print(f"Collected {len(result.observations)} observations")
    if result.errors:
        for err in result.errors:
            console.print(f"  [red]Error: {err}[/red]")

    # Show sample
    for obs in result.observations[:5]:
        console.print(
            f"  {obs.asset_id} @ {obs.observation_ts}: {obs.value} {obs.unit} ({obs.quality_status.value})"
        )


@app.command()
def test_commodities() -> None:
    """Test Commodities collector."""
    from investment_intelligence.collectors import create_commodities_collector

    collector = create_commodities_collector()
    console.print("Testing Commodities collector...")

    result = collector.collect()
    console.print(f"Collected {len(result.observations)} observations")
    if result.errors:
        for err in result.errors:
            console.print(f"  [red]Error: {err}[/red]")

    for obs in result.observations[:5]:
        console.print(
            f"  {obs.asset_id} @ {obs.observation_ts.date()}: {obs.value} {obs.unit} ({obs.quality_status.value})"
        )


if __name__ == "__main__":
    app()
