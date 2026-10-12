from datetime import UTC, datetime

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
