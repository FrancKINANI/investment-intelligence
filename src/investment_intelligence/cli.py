"""
Investment Intelligence System — CLI Entry Point

Command-line interface for running collectors, analysis, and generating reports.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

import typer
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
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
from investment_intelligence.storage import ResearchReport as DBResearchReport

app = typer.Typer(
    name="investment-intelligence",
    help="Personal Investment Intelligence System",
    add_completion=False,
)
console = Console()
research_app = typer.Typer(help="Store and retrieve sourced Hermes research artifacts")
app.add_typer(research_app, name="research")


class URLSourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["url"]
    url: HttpUrl
    title: str = Field(min_length=1, max_length=500)
    publisher: str = Field(min_length=1, max_length=200)
    published_at: str | None = Field(default=None, max_length=100)
    retrieved_at: str = Field(min_length=1, max_length=100)


class RecordSourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[
        "market_observation",
        "economic_observation",
        "news_event",
        "signal",
        "research_report",
    ]
    id: int = Field(gt=0)


SourceReference = Annotated[URLSourceReference | RecordSourceReference, Field(discriminator="kind")]


class ResearchArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_id: str | None = Field(default=None, min_length=1, max_length=200)
    producer: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,63}$")
    report_type: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    title: str = Field(min_length=1, max_length=300)
    content_markdown: str = Field(min_length=1, max_length=100_000)
    sources: list[SourceReference] = Field(min_length=1, max_length=100)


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
def context(
    limit: int = typer.Option(100, min=1, max=1000, help="Maximum records per collection"),
) -> None:
    """Print a JSON research context with data, provenance, and freshness state."""
    settings = get_settings()
    as_of = datetime.now(UTC)
    freshness_limits = {
        "coingecko": settings.collectors.coingecko.max_age_hours,
        "commodities_fred": settings.collectors.fred.max_age_hours,
    }
    cutoff = as_of - timedelta(days=400)
    with session_scope() as session:
        market_rows = (
            session.query(DBMarketObservation)
            .filter(
                DBMarketObservation.asset_id.in_(("BTC", "ETH", "GOLD", "COPPER")),
                DBMarketObservation.observation_ts >= cutoff,
            )
            .order_by(DBMarketObservation.observation_ts.desc())
            .limit(limit)
            .all()
        )
        economic_rows = (
            session.query(DBEconomicObservation)
            .order_by(DBEconomicObservation.observation_ts.desc())
            .limit(limit)
            .all()
        )
        news_rows = (
            session.query(DBNewsEvent).order_by(DBNewsEvent.published_ts.desc()).limit(limit).all()
        )
        signal_rows = (
            session.query(DBCalculatedSignal)
            .order_by(DBCalculatedSignal.calculation_ts.desc())
            .limit(limit)
            .all()
        )
        run_rows = session.query(SystemRun).order_by(SystemRun.started_ts.desc()).limit(20).all()

    _, stale_series = exclude_stale_market_rows(market_rows, freshness_limits, as_of)
    stale_keys = {tuple(item.split(":", maxsplit=1)) for item in stale_series}

    def iso(value: datetime | None) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    result = {
        "as_of": iso(as_of),
        "freshness_limits_hours": freshness_limits,
        "stale_source_asset_series": stale_series,
        "market_observations": [
            {
                "id": row.id,
                "source_id": row.source_id,
                "asset_id": row.asset_id,
                "observation_ts": iso(row.observation_ts),
                "retrieval_ts": iso(row.retrieval_ts),
                "value": row.value,
                "unit": row.unit,
                "source_url": row.source_url,
                "quality_status": (
                    "stale"
                    if row.quality_status == "valid" and (row.source_id, row.asset_id) in stale_keys
                    else row.quality_status
                ),
                "quality_notes": row.quality_notes,
            }
            for row in market_rows
        ],
        "economic_observations": [
            {
                "id": row.id,
                "source_id": row.source_id,
                "indicator_id": row.indicator_id,
                "observation_ts": iso(row.observation_ts),
                "retrieval_ts": iso(row.retrieval_ts),
                "value": row.value,
                "unit": row.unit,
                "source_url": row.source_url,
                "quality_status": row.quality_status,
                "quality_notes": row.quality_notes,
            }
            for row in economic_rows
        ],
        "news_events": [
            {
                "id": row.id,
                "source_id": row.source_id,
                "title": row.title,
                "summary": row.summary,
                "url": row.url,
                "published_ts": iso(row.published_ts),
                "retrieval_ts": iso(row.retrieval_ts),
                "category": row.category,
                "assets_mentioned": row.assets_mentioned,
                "quality_status": row.quality_status,
            }
            for row in news_rows
        ],
        "signals": [
            {
                "id": row.id,
                "signal_type": row.signal_type,
                "asset_id": row.asset_id,
                "window": row.window,
                "value": row.value / 10_000,
                "severity": row.severity,
                "calculation_ts": iso(row.calculation_ts),
                "input_observation_ids": row.input_observation_ids,
                "config_hash": row.config_hash,
            }
            for row in signal_rows
        ],
        "recent_runs": [
            {
                "id": row.id,
                "run_type": row.run_type,
                "component": row.component,
                "started_ts": iso(row.started_ts),
                "completed_ts": iso(row.completed_ts),
                "status": row.status,
                "observations_collected": row.observations_collected,
                "signals_calculated": row.signals_calculated,
                "error_message": row.error_message,
            }
            for row in run_rows
        ],
    }
    typer.echo(json.dumps(result, ensure_ascii=False, separators=(",", ":")))


def _read_artifact_input(path: str) -> str:
    if path == "-":
        raw = sys.stdin.read(1_000_001)
    else:
        input_path = Path(path)
        if input_path.stat().st_size > 1_000_000:
            raise typer.BadParameter("Research artifact exceeds the 1 MB limit")
        raw = input_path.read_text(encoding="utf-8")
    if len(raw.encode("utf-8")) > 1_000_000:
        raise typer.BadParameter("Research artifact exceeds the 1 MB limit")
    return raw


@research_app.command("import")
def research_import(
    path: str = typer.Argument(help="JSON artifact file, or '-' to read JSON from stdin"),
) -> None:
    """Validate and persist a sourced Hermes research artifact as an immutable draft."""
    try:
        artifact = ResearchArtifact.model_validate_json(_read_artifact_input(path))
    except Exception as exc:
        raise typer.BadParameter(f"Invalid research artifact: {exc}") from exc

    payload = artifact.model_dump(mode="json")
    canonical_payload = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    external_id = artifact.external_id or hashlib.sha256(canonical_payload.encode()).hexdigest()
    source_references = [source.model_dump(mode="json") for source in artifact.sources]
    observation_ids = [
        source.id
        for source in artifact.sources
        if isinstance(source, RecordSourceReference)
        and source.kind in ("market_observation", "economic_observation")
    ]
    signal_ids = [
        source.id
        for source in artifact.sources
        if isinstance(source, RecordSourceReference) and source.kind == "signal"
    ]
    models = {
        "market_observation": DBMarketObservation,
        "economic_observation": DBEconomicObservation,
        "news_event": DBNewsEvent,
        "signal": DBCalculatedSignal,
        "research_report": DBResearchReport,
    }

    with session_scope() as session:
        for source in artifact.sources:
            if isinstance(source, RecordSourceReference):
                if session.get(models[source.kind], source.id) is None:
                    raise typer.BadParameter(f"Unknown {source.kind} record id: {source.id}")
        existing = session.query(DBResearchReport).filter_by(external_id=external_id).one_or_none()
        if existing:
            same_artifact = (
                existing.producer == artifact.producer
                and existing.report_type == artifact.report_type
                and existing.title == artifact.title
                and existing.content_markdown == artifact.content_markdown
                and (existing.source_references or []) == source_references
            )
            if not same_artifact:
                raise typer.BadParameter(
                    "This external_id already identifies different content; use a new id "
                    "to preserve the previous artifact."
                )
            report_id = existing.id
            created = False
        else:
            report = DBResearchReport(
                external_id=external_id,
                producer=artifact.producer,
                report_type=artifact.report_type,
                title=artifact.title,
                content_markdown=artifact.content_markdown,
                source_references=source_references,
                source_observation_ids=observation_ids,
                trigger_signal_ids=signal_ids,
                status="draft",
            )
            session.add(report)
            session.flush()
            report_id = report.id
            created = True

    typer.echo(
        json.dumps(
            {"ok": True, "report_id": report_id, "external_id": external_id, "created": created},
            separators=(",", ":"),
        )
    )


@research_app.command("list")
def research_list(
    limit: int = typer.Option(50, min=1, max=500),
) -> None:
    """List stored research artifacts as JSON."""
    with session_scope() as session:
        reports = (
            session.query(DBResearchReport)
            .order_by(DBResearchReport.generated_ts.desc())
            .limit(limit)
            .all()
        )
        result = [
            {
                "report_id": report.id,
                "external_id": report.external_id,
                "producer": report.producer,
                "report_type": report.report_type,
                "title": report.title,
                "generated_ts": report.generated_ts.isoformat(),
                "status": report.status,
                "sources": report.source_references or [],
            }
            for report in reports
        ]
    typer.echo(json.dumps({"reports": result}, ensure_ascii=False, separators=(",", ":")))


@research_app.command("show")
def research_show(report_id: int) -> None:
    """Show a stored research artifact as JSON."""
    with session_scope() as session:
        report = session.get(DBResearchReport, report_id)
        if report is None:
            raise typer.BadParameter(f"Unknown report id: {report_id}")
        result = {
            "report_id": report.id,
            "external_id": report.external_id,
            "producer": report.producer,
            "report_type": report.report_type,
            "title": report.title,
            "content_markdown": report.content_markdown,
            "generated_ts": report.generated_ts.isoformat(),
            "status": report.status,
            "sources": report.source_references or [],
            "source_observation_ids": report.source_observation_ids or [],
            "trigger_signal_ids": report.trigger_signal_ids or [],
        }
    typer.echo(json.dumps(result, ensure_ascii=False, separators=(",", ":")))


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
