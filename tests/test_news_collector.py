from investment_intelligence.collectors.news import RSSFeedCollector


def collector():
    return RSSFeedCollector(
        {"id": "test_feed", "url": "https://example.test/rss", "category": "crypto"}
    )


def test_parses_rss_items_and_tags_asset_mentions():
    xml = b"""<rss version="2.0"><channel><item>
      <title>Bitcoin and gold rise</title><link>https://example.test/story</link>
      <guid>story-1</guid><pubDate>Mon, 12 Oct 2026 10:00:00 GMT</pubDate>
      <description>BTC and bullion update</description>
    </item></channel></rss>"""
    observations, errors = collector()._parse_feed(xml)
    assert errors == []
    assert len(observations) == 1
    assert observations[0].event_id
    assert observations[0].assets_mentioned == ["BTC", "GOLD"]
    assert observations[0].title == "Bitcoin and gold rise"


def test_parses_atom_alternate_link_and_rejects_missing_dates():
    xml = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <title>Ethereum update</title><link rel="self" href="https://example.test/api/1"/>
      <link rel="alternate" href="/story/1"/><id>entry-1</id>
      <updated>2026-10-12T10:00:00Z</updated><summary>ETH market update</summary>
    </entry><entry><title>No date</title><link href="https://example.test/2"/></entry></feed>"""
    observations, errors = collector()._parse_feed(xml)
    assert len(observations) == 1
    assert observations[0].url == "https://example.test/story/1"
    assert observations[0].assets_mentioned == ["ETH"]
    assert len(errors) == 1
