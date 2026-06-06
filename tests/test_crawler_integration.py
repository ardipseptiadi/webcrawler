from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from crawler.crawler import CrawlConfig, ModernCrawler
from crawler.events import EventBus
from crawler.extractor import HTMLExtractor
from crawler.frontier import URLFrontier
from crawler.models import FetchResult
from crawler.storage import FileObjectStore, SQLiteCrawlStore


class FixtureFetcher:
    async def fetch(self, url: str) -> FetchResult:
        if url == "https://fixture.test/":
            body = b"""
            <html><head><title>Home</title></head>
            <body><main>Welcome to the local crawl fixture with enough text for extraction.</main>
            <a href="/next">Next</a></body></html>
            """
            return FetchResult(url, url, 200, {"content-type": "text/html; charset=utf-8"}, body, 1)
        body = b"<html><body><main>Second unique page content for crawler integration.</main></body></html>"
        return FetchResult(url, url, 200, {"content-type": "text/html"}, body, 1)


class CrawlerIntegrationTests(unittest.TestCase):
    def test_local_crawl_discovers_and_extracts_pages(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            event_bus = EventBus()
            crawler = ModernCrawler(
                frontier=URLFrontier(default_delay_seconds=0, max_depth=1),
                fetcher=FixtureFetcher(),  # type: ignore[arg-type]
                extractor=HTMLExtractor(),
                store=SQLiteCrawlStore(root / "crawler.sqlite3"),
                object_store=FileObjectStore(root / "objects"),
                event_bus=event_bus,
                config=CrawlConfig(max_pages=2, max_depth=1),
            )
            crawler.seed(["https://fixture.test/"])
            metrics = asyncio.run(crawler.run())

            self.assertEqual(metrics["urls_fetched"], 2)
            self.assertEqual(metrics["pages_extracted"], 2)
            topics = [event.topic for event in event_bus.events]
            self.assertIn("page.index_ready", topics)


if __name__ == "__main__":
    unittest.main()
