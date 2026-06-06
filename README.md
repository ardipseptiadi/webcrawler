# Modern Web Crawler

Python distributed-MVP crawler implementation for modern web technology. It uses a static-first crawl pipeline and selectively escalates JavaScript-heavy pages to a renderer abstraction.

The default implementation is intentionally runnable with the Python standard library. Production infrastructure boundaries are present as interfaces so Kafka/Redpanda, PostgreSQL, Redis, S3-compatible storage, and Playwright workers can be swapped in without changing the crawl flow.

## Features

- URL frontier with priority, depth, host politeness, dedupe, and retry scheduling.
- URL normalization with tracking-parameter filtering and credential stripping.
- SSRF protections for private, loopback, link-local, multicast, and reserved IPs.
- Robots.txt policy parsing with crawl-delay and sitemap discovery.
- Static HTTP fetcher with redirect, response-size, timeout, and MIME controls.
- HTML extractor for title, meta description, canonical, alternates, JSON-LD, links, text, language, and render-need signals.
- Selective render escalation for SPA/framework/low-content pages.
- Optional Playwright renderer adapter.
- Filesystem object storage and SQLite crawl metadata store for local MVP runs.
- In-process event bus that mirrors production topics.
- Metrics counters for fetch/render/extract/failure/dedupe behavior.
- Unit and integration tests using local HTTP fixtures.

## Quick Start

```bash
python -m crawler.cli --seed https://example.com --max-pages 10 --storage-dir .crawl-data
```

Run tests:

```bash
python -m unittest discover -s tests
```

Read crawl data in a browser:

```bash
python -m crawler.viewer --db .crawl-data/crawler.sqlite3 --objects .crawl-data/objects
```

Then open `http://127.0.0.1:8765`. The overview page shows pages, failures, URL states, and extracted text. The Advanced SQL page accepts read-only queries.

Export Tokopedia product cards:

```bash
python -m crawler.exporter --db .crawl-data/crawler.sqlite3 --output tokopedia-products.jsonl --format jsonl
```

Use `--format csv` for spreadsheet-friendly output or `--page-url` to export a single crawled page.

Optional JavaScript rendering:

```bash
pip install -e ".[render]"
python -m playwright install chromium
python -m crawler.cli --seed https://example.com --render --max-pages 10
```

## Production Adapter Map

- `crawler.events.EventBus`: replace with Kafka/Redpanda producer/consumer.
- `crawler.storage.CrawlStore`: replace SQLite with PostgreSQL.
- `crawler.storage.ObjectStore`: replace filesystem objects with S3-compatible storage.
- `crawler.frontier.URLFrontier`: replace in-memory queues with Redis sorted sets plus durable DB state.
- `crawler.render.PlaywrightRenderer`: deploy in isolated browser-worker containers.
