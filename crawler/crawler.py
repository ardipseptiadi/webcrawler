from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from urllib.parse import urlsplit

from crawler.dedupe import ContentDeduper
from crawler.events import EventBus
from crawler.extractor import HTMLExtractor
from crawler.fetcher import StaticFetcher
from crawler.frontier import URLFrontier
from crawler.metrics import Metrics
from crawler.models import CrawlFailure, ExtractedPage, FailureClass, FetchResult, URLRecord, URLState
from crawler.render import NullRenderer, Renderer, RendererUnavailable
from crawler.robots import RobotsPolicy
from crawler.storage import CrawlStore, ObjectStore, state_payload


@dataclass(frozen=True)
class CrawlConfig:
    max_pages: int = 100
    max_depth: int = 2
    render_enabled: bool = False
    retry_limit: int = 2
    retry_base_delay_seconds: float = 5.0


class ModernCrawler:
    def __init__(
        self,
        *,
        frontier: URLFrontier,
        fetcher: StaticFetcher,
        extractor: HTMLExtractor,
        store: CrawlStore,
        object_store: ObjectStore,
        event_bus: EventBus | None = None,
        renderer: Renderer | None = None,
        metrics: Metrics | None = None,
        config: CrawlConfig | None = None,
        robots: dict[str, RobotsPolicy] | None = None,
    ) -> None:
        self.frontier = frontier
        self.fetcher = fetcher
        self.extractor = extractor
        self.store = store
        self.object_store = object_store
        self.event_bus = event_bus or EventBus()
        self.renderer = renderer or NullRenderer()
        self.metrics = metrics or Metrics()
        self.config = config or CrawlConfig(max_depth=frontier.max_depth)
        self.robots = robots or {}
        self.deduper = ContentDeduper()

    def seed(self, urls: list[str], priority: int = 100) -> None:
        for url in urls:
            record = self.frontier.add(url, priority=priority)
            if record:
                self.store.upsert_url(record)
                self.event_bus.publish("url.discovered", state_payload(record))

    async def run(self) -> dict[str, int]:
        processed = 0
        idle_rounds = 0
        while processed < self.config.max_pages:
            record = self.frontier.next()
            if record is None:
                idle_rounds += 1
                if idle_rounds > 3:
                    break
                await asyncio.sleep(0.1)
                continue
            idle_rounds = 0
            self.store.upsert_url(record)
            self.event_bus.publish("url.scheduled", state_payload(record))
            await self._process(record)
            self.frontier.complete(record)
            processed += 1
        return self.metrics.snapshot()

    async def _process(self, record: URLRecord) -> None:
        policy = self._policy_for(record.normalized_url)
        if not policy.allowed(record.normalized_url):
            self.frontier.update_state(record.normalized_url, URLState.BLOCKED_BY_ROBOTS)
            failure = CrawlFailure(record.normalized_url, failure_class=FailureClass.ROBOTS, message="blocked by robots.txt", retryable=False)
            self.store.record_failure(failure)
            self.metrics.inc("robots_blocked")
            self.event_bus.publish("page.failed", {"url": record.normalized_url, "failure_class": "robots"})
            return

        fetched = await self.fetcher.fetch(record.normalized_url)
        if isinstance(fetched, CrawlFailure):
            self._handle_failure(record, fetched)
            return

        self.metrics.inc("urls_fetched")
        raw_key = self._object_key("raw", fetched.final_url, "html")
        self.object_store.put_bytes(raw_key, fetched.body, fetched.headers.get("content-type", "text/html"))
        self.store.record_fetch(fetched, raw_key)
        self.event_bus.publish("page.fetched", {"url": fetched.url, "status": fetched.status, "raw_object_key": raw_key})

        page = self.extractor.extract(fetched)
        if page.needs_render and self.config.render_enabled:
            self.event_bus.publish("page.render_requested", {"url": page.final_url, "reasons": page.render_reasons})
            page = await self._render_and_extract(fetched, page)

        self._accept_page(record, page)

    async def _render_and_extract(self, fetched: FetchResult, static_page: ExtractedPage) -> ExtractedPage:
        try:
            rendered = await self.renderer.render(static_page.final_url)
        except RendererUnavailable as exc:
            self.metrics.inc("render_unavailable")
            self.event_bus.publish("page.failed", {"url": static_page.final_url, "failure_class": "render_unavailable", "message": str(exc)})
            return static_page

        self.metrics.inc("urls_rendered")
        render_key = self._object_key("rendered", rendered.url, "html")
        self.object_store.put_text(render_key, rendered.html, "text/html; charset=utf-8")
        self.event_bus.publish("page.rendered", {"url": rendered.url, "elapsed_ms": rendered.elapsed_ms, "object_key": render_key})
        rendered_fetch = FetchResult(
            url=fetched.url,
            final_url=rendered.url,
            status=fetched.status,
            headers=fetched.headers,
            body=rendered.html.encode("utf-8"),
            elapsed_ms=rendered.elapsed_ms,
            redirects=fetched.redirects,
        )
        return self.extractor.extract(rendered_fetch, html=rendered.html)

    def _accept_page(self, record: URLRecord, page: ExtractedPage) -> None:
        if self.deduper.seen(page.content_hash, page.simhash):
            self.frontier.update_state(record.normalized_url, URLState.DUPLICATE)
            self.metrics.inc("duplicates")
            return

        self.deduper.add(page.content_hash, page.simhash)
        text_key = self._object_key("text", page.final_url, "txt")
        self.object_store.put_text(text_key, page.text)
        self.store.record_extraction(page, text_key)
        self.frontier.update_state(record.normalized_url, URLState.RENDERED if page.needs_render else URLState.FETCHED)
        self.metrics.inc("pages_extracted")
        self.event_bus.publish("page.extracted", {"url": page.final_url, "links": len(page.links), "needs_render": page.needs_render})
        self.event_bus.publish("page.index_ready", {"url": page.final_url, "content_hash": page.content_hash, "text_object_key": text_key})

        for link in page.links:
            child = self.frontier.add(link, base_url=page.final_url, depth=record.depth + 1, priority=max(0, record.priority - 1), parent_url=page.final_url)
            if child:
                self.store.upsert_url(child)
                self.event_bus.publish("url.discovered", state_payload(child))

    def _handle_failure(self, record: URLRecord, failure: CrawlFailure) -> None:
        self.store.record_failure(failure)
        self.metrics.inc(f"failures_{failure.failure_class.value}")
        if failure.retryable and record.attempts < self.config.retry_limit:
            delay = self.config.retry_base_delay_seconds * (2 ** record.attempts)
            retry = self.frontier.retry(record, delay)
            self.store.upsert_url(retry)
        else:
            self.frontier.update_state(record.normalized_url, URLState.FAILED)
        self.event_bus.publish(
            "page.failed",
            {"url": failure.url, "failure_class": failure.failure_class.value, "message": failure.message, "retryable": failure.retryable},
        )

    def _policy_for(self, url: str) -> RobotsPolicy:
        host = urlsplit(url).hostname or ""
        policy = self.robots.get(host, RobotsPolicy())
        self.frontier.set_host_delay(host, policy.crawl_delay)
        return policy

    @staticmethod
    def _object_key(prefix: str, url: str, extension: str) -> str:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return f"{prefix}/{digest[:2]}/{digest}.{extension}"
