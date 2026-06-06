from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from crawler.crawler import CrawlConfig, ModernCrawler
from crawler.events import EventBus
from crawler.extractor import HTMLExtractor
from crawler.fetcher import FetchConfig, StaticFetcher
from crawler.frontier import URLFrontier
from crawler.render import PlaywrightRenderer
from crawler.storage import FileObjectStore, SQLiteCrawlStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the modern web crawler MVP.")
    parser.add_argument("--seed", action="append", required=True, help="Seed URL. Can be provided multiple times.")
    parser.add_argument("--max-pages", type=int, default=25)
    parser.add_argument("--max-depth", type=int, default=2)
    parser.add_argument("--storage-dir", default=".crawl-data")
    parser.add_argument("--render", action="store_true", help="Enable Playwright rendering for pages that need it.")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--max-bytes", type=int, default=2_000_000)
    parser.add_argument(
        "--user-agent",
        default=FetchConfig.user_agent,
        help="HTTP User-Agent header to send during static fetches.",
    )
    parser.add_argument("--ca-file", help="CA bundle path for TLS certificate verification.")
    parser.add_argument(
        "--tls-insecure",
        action="store_true",
        help="Disable TLS certificate verification for diagnostics only.",
    )
    return parser


async def run(args: argparse.Namespace) -> dict[str, int]:
    storage_dir = Path(args.storage_dir)
    event_bus = EventBus()
    crawler = ModernCrawler(
        frontier=URLFrontier(max_depth=args.max_depth),
        fetcher=StaticFetcher(
            FetchConfig(
                timeout_seconds=args.timeout,
                max_bytes=args.max_bytes,
                user_agent=args.user_agent,
                ca_file=args.ca_file,
                verify_tls=not args.tls_insecure,
            )
        ),
        extractor=HTMLExtractor(),
        store=SQLiteCrawlStore(storage_dir / "crawler.sqlite3"),
        object_store=FileObjectStore(storage_dir / "objects"),
        event_bus=event_bus,
        renderer=PlaywrightRenderer() if args.render else None,
        config=CrawlConfig(max_pages=args.max_pages, max_depth=args.max_depth, render_enabled=args.render),
    )
    crawler.seed(args.seed)
    metrics = await crawler.run()
    print(json.dumps({"metrics": metrics, "events": len(event_bus.events)}, indent=2, sort_keys=True))
    return metrics


def main() -> None:
    parser = build_parser()
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
