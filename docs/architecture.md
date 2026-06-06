# Distributed Modern Web Crawler Architecture

## Runtime Shape

The local MVP runs as one process, but the package boundaries match the intended distributed deployment:

- `URLFrontier` owns URL state, priority, depth limits, host politeness, and retry scheduling.
- `StaticFetcher` performs static-first HTTP fetches with SSRF protections and response limits.
- `HTMLExtractor` extracts crawlable content, metadata, links, structured data, and render-need signals.
- `Renderer` is an optional browser-worker boundary. `PlaywrightRenderer` is provided for JavaScript rendering.
- `CrawlStore` persists crawl metadata. The local implementation uses SQLite; production should use PostgreSQL.
- `ObjectStore` persists raw HTML, rendered DOM, and extracted text. The local implementation uses files; production should use S3-compatible storage.
- `EventBus` records the same topics a Kafka/Redpanda deployment would publish.

## Pipeline

1. Seeds are normalized and written to the frontier.
2. The scheduler pops eligible URLs by priority while respecting host delay and concurrency.
3. Robots policy is checked before fetch.
4. Static HTML is fetched first.
5. Raw content is stored and emitted as `page.fetched`.
6. HTML is extracted.
7. If render signals are present and rendering is enabled, the page is escalated to the renderer.
8. Content hashes and simhashes dedupe exact and near-duplicate pages.
9. New links are normalized and re-enqueued until depth/page limits are reached.
10. Extracted pages are emitted as `page.index_ready`.

## Render Escalation Signals

Rendering is selective. The extractor requests render when raw HTML shows signals such as:

- Low text density with many scripts.
- Low link density with many scripts.
- Empty SPA roots such as `#root`, `#__next`, or `#app`.
- Framework markers for React/Next.js, Vue/Nuxt, Angular, SvelteKit, Remix, Astro, and Vite.
- Heavy script ratio with little readable content.

## Production Replacement Points

- Replace `EventBus` with Kafka or Redpanda topics.
- Replace `SQLiteCrawlStore` with PostgreSQL tables matching the migration names.
- Replace `FileObjectStore` with S3, GCS, or MinIO.
- Replace in-memory `URLFrontier` with Redis sorted sets plus durable URL state in PostgreSQL.
- Run `PlaywrightRenderer` in isolated containers with CPU, memory, network, and browser permission limits.

## Security Defaults

- Private, loopback, link-local, multicast, reserved, and unspecified IPs are blocked by default.
- URL credentials are stripped before fetch.
- Redirect count, response size, timeout, and MIME type are bounded.
- Browser rendering is disabled by default and must be explicitly enabled.

