"""
Investment Intelligence System — Database Layer

SQLite persistence with SQLAlchemy ORM.
Implements the schema defined in ARCHITECTURE.md.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from investment_intelligence.config import get_settings


class Base(DeclarativeBase):
    pass


class DataSource(Base):
    __tablename__ = "data_sources"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    category = Column(String, nullable=False)  # macro, crypto, commodity, news
    base_url = Column(String)
    rate_limit_rpm = Column(Integer)
    requires_auth = Column(Integer, default=0)  # SQLite bool as int
    config_json = Column(Text)  # JSON string
    enabled = Column(Integer, default=1)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )


class MarketObservation(Base):
    __tablename__ = "market_observations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_id = Column(String, ForeignKey("data_sources.id"), nullable=False)
    asset_id = Column(String, nullable=False)
    observation_ts = Column(DateTime, nullable=False)
    publication_ts = Column(DateTime)
    retrieval_ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    value = Column(Float, nullable=False)
    unit = Column(String, nullable=False)  # USD, PCT, BPS, INDEX
    source_url = Column(String)
    quality_status = Column(
        String, default="valid", nullable=False
    )  # valid, stale, suspect, invalid
    quality_notes = Column(Text)
    # Unique constraint handled by index


class EconomicObservation(Base):
    __tablename__ = "economic_observations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_id = Column(String, ForeignKey("data_sources.id"), nullable=False)
    indicator_id = Column(String, nullable=False)
    observation_ts = Column(DateTime, nullable=False)
    publication_ts = Column(DateTime)
    retrieval_ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    value = Column(Float, nullable=False)
    unit = Column(String, nullable=False)
    source_url = Column(String)
    quality_status = Column(String, default="valid", nullable=False)
    quality_notes = Column(Text)


class NewsEvent(Base):
    __tablename__ = "news_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_id = Column(String, ForeignKey("data_sources.id"), nullable=False)
    event_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    summary = Column(Text)
    url = Column(String, nullable=False)
    published_ts = Column(DateTime, nullable=False)
    retrieval_ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    category = Column(String)
    assets_mentioned = Column(JSON)  # JSON array
    importance_score = Column(Integer, default=1)
    deduplication_hash = Column(String)
    quality_status = Column(String, default="valid", nullable=False)
    quality_notes = Column(Text)


class CalculatedSignal(Base):
    __tablename__ = "calculated_signals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    signal_type = Column(
        String, nullable=False
    )  # return, volatility, drawdown, correlation, anomaly
    asset_id = Column(String, nullable=False)
    window = Column(String, nullable=False)
    value = Column(Integer, nullable=False)  # Store as integer (basis points, etc.)
    threshold = Column(Integer)
    severity = Column(String)  # info, watch, alert
    calculation_ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    input_observation_ids = Column(JSON)  # JSON array
    config_hash = Column(String)


class ResearchReport(Base):
    __tablename__ = "research_reports"

    id = Column(Integer, primary_key=True, autoincrement=True)
    report_type = Column(
        String, nullable=False
    )  # daily_brief, investigation, weekly_deep_dive, thesis_update
    title = Column(String, nullable=False)
    content_markdown = Column(Text, nullable=False)
    generated_ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    trigger_signal_ids = Column(JSON)
    source_observation_ids = Column(JSON)
    source_references = Column(JSON)
    external_id = Column(String)
    producer = Column(String)
    status = Column(String, default="draft", nullable=False)  # draft, delivered, archived
    delivered_via = Column(String)
    delivered_ts = Column(DateTime)


class InvestmentThesis(Base):
    __tablename__ = "investment_theses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    thesis_id = Column(String, unique=True, nullable=False)  # e.g., THESIS-001
    hypothesis = Column(Text, nullable=False)
    assets = Column(JSON, nullable=False)  # JSON array
    expected_horizon = Column(String, nullable=False)  # e.g., 3m, 6m, 12m
    supporting_evidence = Column(JSON)  # JSON array of citation objects
    counterevidence = Column(JSON)
    assumptions = Column(JSON)
    invalidation_conditions = Column(JSON)
    confidence = Column(Integer, nullable=False)  # 1-100
    confidence_rationale = Column(Text)
    status = Column(
        String, default="active", nullable=False
    )  # active, strengthened, weakened, invalidated, expired, completed
    version = Column(Integer, default=1, nullable=False)
    parent_thesis_id = Column(Integer, ForeignKey("investment_theses.id"))
    created_ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    updated_ts = Column(
        DateTime,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )
    reviewed_ts = Column(DateTime)
    outcome = Column(Text)
    outcome_ts = Column(DateTime)


class ThesisEvidence(Base):
    __tablename__ = "thesis_evidence"

    id = Column(Integer, primary_key=True, autoincrement=True)
    thesis_id = Column(Integer, ForeignKey("investment_theses.id"), nullable=False)
    evidence_type = Column(String, nullable=False)  # supporting, counter, neutral
    source_type = Column(String, nullable=False)  # observation, signal, news, report
    source_id = Column(Integer, nullable=False)  # FK to respective table
    description = Column(Text, nullable=False)
    weight = Column(Integer, default=1)
    added_ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    level = Column(Integer, nullable=False)  # 1, 2, 3
    rule_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    message = Column(Text, nullable=False)
    asset_ids = Column(JSON)
    signal_ids = Column(JSON)
    triggered_ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    acknowledged_ts = Column(DateTime)
    resolved_ts = Column(DateTime)
    status = Column(
        String, default="active", nullable=False
    )  # active, acknowledged, resolved, suppressed
    dedup_key = Column(String)
    cooldown_until = Column(DateTime)


class PaperDecision(Base):
    __tablename__ = "paper_decisions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    thesis_id = Column(Integer, ForeignKey("investment_theses.id"), nullable=False)
    decision_type = Column(String, nullable=False)  # buy, sell, hold, reduce, increase
    asset_id = Column(String, nullable=False)
    target_allocation_pct = Column(Integer)  # basis points
    current_allocation_pct = Column(Integer)
    reasoning = Column(Text, nullable=False)
    entry_price_target = Column(Integer)
    stop_loss_price = Column(Integer)
    take_profit_price = Column(Integer)
    status = Column(
        String, default="proposed", nullable=False
    )  # proposed, approved, rejected, executed_paper, closed
    proposed_ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    approved_ts = Column(DateTime)
    executed_ts = Column(DateTime)
    closed_ts = Column(DateTime)
    outcome_pnl_pct = Column(Integer)  # basis points


class SystemRun(Base):
    __tablename__ = "system_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_type = Column(String, nullable=False)  # collection, analysis, research, brief, alert
    component = Column(String, nullable=False)
    started_ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    completed_ts = Column(DateTime)
    status = Column(String, nullable=False)  # running, success, partial_failure, failed
    observations_collected = Column(Integer, default=0)
    signals_calculated = Column(Integer, default=0)
    alerts_generated = Column(Integer, default=0)
    error_message = Column(Text)
    config_hash = Column(String)


# Indexes
Index("idx_market_obs_asset_ts", MarketObservation.asset_id, MarketObservation.observation_ts)
Index(
    "idx_econ_obs_indicator_ts",
    EconomicObservation.indicator_id,
    EconomicObservation.observation_ts,
)
Index("idx_signals_asset_ts", CalculatedSignal.asset_id, CalculatedSignal.calculation_ts)
Index("idx_alerts_status_ts", Alert.status, Alert.triggered_ts)
Index("idx_theses_status", InvestmentThesis.status)
Index("idx_runs_type_ts", SystemRun.run_type, SystemRun.started_ts)
Index(
    "idx_market_obs_unique",
    MarketObservation.source_id,
    MarketObservation.asset_id,
    MarketObservation.observation_ts,
    unique=True,
)
Index(
    "idx_econ_obs_unique",
    EconomicObservation.source_id,
    EconomicObservation.indicator_id,
    EconomicObservation.observation_ts,
    unique=True,
)
Index("idx_news_dedup", NewsEvent.deduplication_hash, unique=True)
Index("idx_news_published", NewsEvent.published_ts)


# Engine and session management
_engine: Engine | None = None
_session_factory: sessionmaker | None = None


def get_engine() -> Engine:
    """Get or create the database engine."""
    global _engine
    if _engine is None:
        settings = get_settings()
        db_path = Path(settings.database.path)
        db_path.parent.mkdir(parents=True, exist_ok=True)

        # Use WAL mode for better concurrency
        url = f"sqlite:///{db_path}"
        _engine = create_engine(
            url,
            echo=False,
            pool_pre_ping=True,
            connect_args={"check_same_thread": False},
        )

        # Enable WAL mode and foreign keys
        @event.listens_for(_engine, "connect")
        def set_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

    return _engine


def get_session_factory() -> sessionmaker:
    """Get or create the session factory."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _session_factory


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Provide a transactional scope around a series of operations."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_database() -> None:
    """Create tables and apply the additive migrations required by v1."""
    engine = get_engine()
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        columns = {column["name"] for column in inspect(connection).get_columns("news_events")}
        if "quality_status" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE news_events ADD COLUMN quality_status VARCHAR NOT NULL DEFAULT 'valid'"
                )
            )
        if "quality_notes" not in columns:
            connection.execute(text("ALTER TABLE news_events ADD COLUMN quality_notes TEXT"))

        report_columns = {
            column["name"] for column in inspect(connection).get_columns("research_reports")
        }
        if "source_references" not in report_columns:
            connection.execute(
                text("ALTER TABLE research_reports ADD COLUMN source_references JSON")
            )
        if "external_id" not in report_columns:
            connection.execute(text("ALTER TABLE research_reports ADD COLUMN external_id VARCHAR"))
        if "producer" not in report_columns:
            connection.execute(text("ALTER TABLE research_reports ADD COLUMN producer VARCHAR"))
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_research_report_external_id "
                "ON research_reports (external_id) WHERE external_id IS NOT NULL"
            )
        )


def drop_database() -> None:
    """Drop all tables (use with caution)."""
    Base.metadata.drop_all(get_engine())


def backup_database(backup_path: Path) -> None:
    """Create a backup of the database using SQLite's backup API."""
    import sqlite3

    settings = get_settings()
    source_path = Path(settings.database.path)

    if not source_path.exists():
        raise FileNotFoundError(f"Database not found at {source_path}")

    source_conn = sqlite3.connect(str(source_path))
    backup_conn = sqlite3.connect(str(backup_path))

    try:
        source_conn.backup(backup_conn)
    finally:
        source_conn.close()
        backup_conn.close()


def get_database_stats() -> dict[str, Any]:
    """Get database statistics for monitoring."""
    with session_scope() as session:
        stats = {}
        stats["data_sources"] = session.query(DataSource).count()
        stats["market_observations"] = session.query(MarketObservation).count()
        stats["economic_observations"] = session.query(EconomicObservation).count()
        stats["news_events"] = session.query(NewsEvent).count()
        stats["calculated_signals"] = session.query(CalculatedSignal).count()
        stats["research_reports"] = session.query(ResearchReport).count()
        stats["investment_theses"] = session.query(InvestmentThesis).count()
        stats["thesis_evidence"] = session.query(ThesisEvidence).count()
        stats["alerts"] = session.query(Alert).count()
        stats["paper_decisions"] = session.query(PaperDecision).count()
        stats["system_runs"] = session.query(SystemRun).count()

        # Get latest run for each type
        from sqlalchemy import func

        latest_runs = (
            session.query(SystemRun.run_type, func.max(SystemRun.started_ts).label("latest"))
            .group_by(SystemRun.run_type)
            .all()
        )
        stats["latest_runs"] = {run_type: str(latest) for run_type, latest in latest_runs}

        return stats


# Value conversion helpers (store as integers, present as decimals)
def to_basis_points(value: float) -> int:
    """Convert decimal value to basis points (1% = 100 bps)."""
    return int(round(value * 10000))


def from_basis_points(bps: int) -> float:
    """Convert basis points to decimal value."""
    return bps / 10000.0


def to_cents(value: float) -> int:
    """Convert dollar value to cents."""
    return int(round(value * 100))


def from_cents(cents: int) -> float:
    """Convert cents to dollars."""
    return cents / 100.0


def to_percent_bps(value: float) -> int:
    """Convert percentage (e.g., 5.25%) to basis points (525)."""
    return int(round(value * 100))


def from_percent_bps(bps: int) -> float:
    """Convert basis points to percentage."""
    return bps / 100.0
