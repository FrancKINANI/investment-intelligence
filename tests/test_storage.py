import json
from datetime import UTC, datetime

import pytest
import typer
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from investment_intelligence import cli, storage
from investment_intelligence.collectors import CollectorResult, MarketObservation, NewsObservation
from investment_intelligence.storage import database


def test_observation_persistence_is_idempotent(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    monkeypatch.setattr(database, "_engine", engine)
    monkeypatch.setattr(database, "_session_factory", None)
    storage.Base.metadata.create_all(engine)

    timestamp = datetime(2026, 10, 12, tzinfo=UTC)
    first = MarketObservation(
        source_id="coingecko",
        asset_id="BTC",
        observation_ts=timestamp,
        value=50_000.125,
        unit="USD",
    )
    result = CollectorResult(source_id="coingecko", observations=[first])
    assert cli._persist_observations(result, "crypto", "https://example.test") == 1

    corrected = MarketObservation(
        source_id="coingecko",
        asset_id="BTC",
        observation_ts=timestamp,
        value=50_001.375,
        unit="USD",
    )
    result = CollectorResult(source_id="coingecko", observations=[corrected])
    assert cli._persist_observations(result, "crypto", "https://example.test") == 1

    with storage.session_scope() as session:
        rows = session.query(storage.MarketObservation).all()
        assert len(rows) == 1
        assert rows[0].value == corrected.value
        assert rows[0].source_url is None

    article = NewsObservation(
        source_id="cointelegraph",
        event_id="article-1",
        observation_ts=timestamp,
        published_ts=timestamp,
        title="BTC article",
        summary="first version",
        url="https://example.test/article",
    )
    news_result = CollectorResult(source_id="cointelegraph", observations=[article])
    assert cli._persist_observations(news_result, "news", "https://example.test/rss") == 1
    article.summary = "updated version"
    assert cli._persist_observations(news_result, "news", "https://example.test/rss") == 1
    with storage.session_scope() as session:
        news = session.query(storage.NewsEvent).all()
        assert len(news) == 1
        assert news[0].summary == "updated version"

    engine.dispose()


def test_init_database_adds_missing_news_quality_columns(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    monkeypatch.setattr(database, "_engine", engine)
    monkeypatch.setattr(database, "_session_factory", None)
    with engine.begin() as connection:
        connection.execute(
            text("""CREATE TABLE news_events (
                id INTEGER PRIMARY KEY, source_id TEXT NOT NULL, event_id TEXT NOT NULL,
                title TEXT NOT NULL, summary TEXT, url TEXT NOT NULL, published_ts DATETIME NOT NULL,
                retrieval_ts DATETIME NOT NULL, category TEXT, assets_mentioned JSON,
                importance_score INTEGER, deduplication_hash TEXT
            )""")
        )

    database.init_database()
    columns = {column["name"] for column in inspect(engine).get_columns("news_events")}
    assert {"quality_status", "quality_notes"} <= columns
    engine.dispose()


def test_research_artifact_import_is_immutable_and_idempotent(monkeypatch, tmp_path, capsys):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    monkeypatch.setattr(database, "_engine", engine)
    monkeypatch.setattr(database, "_session_factory", None)
    storage.Base.metadata.create_all(engine)

    market = storage.MarketObservation(
        source_id="coingecko",
        asset_id="BTC",
        observation_ts=datetime(2026, 10, 12, tzinfo=UTC),
        retrieval_ts=datetime(2026, 10, 12, tzinfo=UTC),
        value=50_000,
        unit="USD",
    )
    with storage.session_scope() as session:
        session.add(market)
        session.flush()
        market_id = market.id

    path = tmp_path / "research.json"
    artifact = {
        "external_id": "hermes:run-1:critic",
        "producer": "independent_critic",
        "report_type": "critic_review",
        "title": "Evidence review",
        "content_markdown": "One stored observation supports the price claim.",
        "sources": [{"kind": "market_observation", "id": market_id}],
    }
    path.write_text(json.dumps(artifact), encoding="utf-8")

    cli.research_import(str(path))
    first = json.loads(capsys.readouterr().out)
    assert first["ok"] and first["created"]

    cli.research_import(str(path))
    second = json.loads(capsys.readouterr().out)
    assert second["report_id"] == first["report_id"]
    assert second["created"] is False

    artifact["content_markdown"] = "Changed conclusions must be a new artifact."
    path.write_text(json.dumps(artifact), encoding="utf-8")
    with pytest.raises(typer.BadParameter, match="use a new id"):
        cli.research_import(str(path))

    with storage.session_scope() as session:
        stored = session.get(storage.ResearchReport, first["report_id"])
        assert stored.content_markdown == "One stored observation supports the price claim."
        assert stored.status == "draft"
        assert stored.source_observation_ids == [market_id]
    engine.dispose()


def test_context_command_emits_machine_readable_json(monkeypatch, capsys):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    monkeypatch.setattr(database, "_engine", engine)
    monkeypatch.setattr(database, "_session_factory", None)
    storage.Base.metadata.create_all(engine)

    cli.context(limit=5)
    payload = json.loads(capsys.readouterr().out)
    assert payload["market_observations"] == []
    assert payload["news_events"] == []
    assert payload["signals"] == []
    assert payload["recent_runs"] == []
    assert "as_of" in payload
    engine.dispose()


def test_init_database_adds_research_provenance_columns(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    monkeypatch.setattr(database, "_engine", engine)
    monkeypatch.setattr(database, "_session_factory", None)
    with engine.begin() as connection:
        connection.execute(
            text(
                """CREATE TABLE research_reports (
                    id INTEGER PRIMARY KEY, report_type VARCHAR NOT NULL, title VARCHAR NOT NULL,
                    content_markdown TEXT NOT NULL, generated_ts DATETIME NOT NULL,
                    trigger_signal_ids JSON, source_observation_ids JSON, status VARCHAR NOT NULL,
                    delivered_via VARCHAR, delivered_ts DATETIME
                )"""
            )
        )

    database.init_database()
    columns = {column["name"] for column in inspect(engine).get_columns("research_reports")}
    assert {"source_references", "external_id", "producer"} <= columns
    engine.dispose()
