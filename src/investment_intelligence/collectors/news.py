"""Keyless RSS/Atom news collection for configurable public feeds."""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urljoin, urlparse

from investment_intelligence.collectors.base import (
    BaseCollector,
    CollectorResult,
    NewsObservation,
)
from investment_intelligence.config import get_settings


class RSSFeedCollector(BaseCollector):
    """Collect recent items from one configured RSS or Atom feed."""

    @property
    def category(self) -> str:
        return "news"

    def __init__(self, feed: dict[str, Any], config: dict[str, Any] | None = None):
        super().__init__(feed["id"], {**(config or {}), "base_url": feed["url"]})
        self.feed_id = feed["id"]
        self.feed_url = feed["url"]
        self.feed_category = feed.get("category", "news")
        self.assets = feed.get("assets", ["BTC", "ETH", "GOLD", "COPPER"])
        self.max_items = int((config or {}).get("max_items", 50))

    @staticmethod
    def _local_name(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    @classmethod
    def _child_text(cls, element: ET.Element, names: set[str]) -> str | None:
        for child in element:
            if cls._local_name(child.tag) in names:
                text = " ".join("".join(child.itertext()).split())
                if text:
                    return text
        return None

    @classmethod
    def _item_link(cls, element: ET.Element) -> str | None:
        fallback = None
        for child in element:
            if cls._local_name(child.tag) == "link":
                link = child.attrib.get("href") or " ".join("".join(child.itertext()).split())
                if link and fallback is None:
                    fallback = link
                if link and child.attrib.get("rel", "alternate") == "alternate":
                    return link
        return fallback

    @staticmethod
    def _published_at(value: str) -> datetime:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            raise ValueError("Publication date has no timezone")
        return parsed.astimezone(UTC)

    def _assets_mentioned(self, text: str) -> list[str]:
        aliases = {
            "BTC": r"\b(?:btc|bitcoin)\b",
            "ETH": r"\b(?:eth|ethereum|ether)\b",
            "GOLD": r"\b(?:gold|bullion)\b",
            "COPPER": r"\b(?:copper)\b",
        }
        lowered = text.lower()
        return [
            asset
            for asset in self.assets
            if re.search(aliases.get(asset.upper(), rf"\b{re.escape(asset.lower())}\b"), lowered)
        ]

    def _parse_feed(self, content: bytes) -> tuple[list[NewsObservation], list[str]]:
        if len(content) > 2_000_000:
            raise ValueError("Feed response exceeds 2 MB limit")
        root = ET.fromstring(content)
        items = [
            element for element in root.iter() if self._local_name(element.tag) in {"item", "entry"}
        ][: self.max_items]

        observations: list[NewsObservation] = []
        errors: list[str] = []
        for item in items:
            title = self._child_text(item, {"title"})
            link = self._item_link(item)
            guid = self._child_text(item, {"guid", "id"})
            published = self._child_text(item, {"pubdate", "published", "updated", "date"})
            summary = self._child_text(item, {"description", "summary", "encoded", "content"})
            if not title or not link or not published:
                errors.append("Skipped feed item missing title, link, or publication date")
                continue
            link = urljoin(self.feed_url, link)
            if urlparse(link).scheme not in {"http", "https"} or not urlparse(link).hostname:
                errors.append("Skipped feed item with an invalid article URL")
                continue
            try:
                published_ts = self._published_at(published)
            except (TypeError, ValueError, OverflowError):
                errors.append(f"Skipped feed item with invalid publication date: {link}")
                continue

            event_id = guid or link
            dedup = hashlib.sha256(f"{self.feed_id}|{event_id}|{link}".encode()).hexdigest()[:32]
            observations.append(
                NewsObservation(
                    source_id=self.feed_id,
                    event_id=dedup,
                    title=title[:500],
                    summary=summary[:4000] if summary else None,
                    url=link,
                    published_ts=published_ts,
                    observation_ts=published_ts,
                    publication_ts=published_ts,
                    source_url=self.feed_url,
                    category=self.feed_category,
                    assets_mentioned=self._assets_mentioned(f"{title} {summary or ''}"),
                )
            )
        return self._validate_observations(observations), errors

    def collect(self) -> CollectorResult:
        errors: list[str] = []
        try:
            response = self._make_request("GET", self.feed_url)
            observations, parse_errors = self._parse_feed(response.content)
            errors.extend(parse_errors)
        except Exception as exc:
            host = urlparse(self.feed_url).hostname or "configured feed"
            errors.append(f"Failed to collect {host}: {exc}")
            observations = []
        return self._create_result(observations, errors, success=not errors)


def create_rss_collectors() -> list[RSSFeedCollector]:
    settings = get_settings().collectors.rss
    if not settings.enabled:
        return []
    config = {
        "max_age_hours": settings.max_age_hours,
        "max_items": settings.max_items,
        "rate_limit_rpm": 30,
    }
    return [RSSFeedCollector(feed.model_dump(), config) for feed in settings.feeds]
