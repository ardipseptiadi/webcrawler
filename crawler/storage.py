from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

from crawler.models import CrawlFailure, ExtractedPage, FetchResult, URLRecord, URLState


class ObjectStore:
    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        raise NotImplementedError

    def put_text(self, key: str, data: str, content_type: str = "text/plain; charset=utf-8") -> str:
        return self.put_bytes(key, data.encode("utf-8"), content_type)


class FileObjectStore(ObjectStore):
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        safe_key = key.strip("/").replace("..", "_")
        path = self.root / safe_key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        (path.with_suffix(path.suffix + ".meta.json")).write_text(json.dumps({"content_type": content_type}, indent=2), encoding="utf-8")
        return str(path)


class CrawlStore:
    def upsert_url(self, record: URLRecord) -> None:
        raise NotImplementedError

    def record_fetch(self, result: FetchResult, raw_object_key: str) -> None:
        raise NotImplementedError

    def record_extraction(self, page: ExtractedPage, text_object_key: str) -> None:
        raise NotImplementedError

    def record_failure(self, failure: CrawlFailure) -> None:
        raise NotImplementedError


class SQLiteCrawlStore(CrawlStore):
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self._migrate()

    def upsert_url(self, record: URLRecord) -> None:
        self.connection.execute(
            """
            insert into urls(url, normalized_url, depth, priority, state, parent_url, attempts, next_fetch_at)
            values (?, ?, ?, ?, ?, ?, ?, ?)
            on conflict(normalized_url) do update set
                state=excluded.state,
                attempts=excluded.attempts,
                next_fetch_at=excluded.next_fetch_at
            """,
            (
                record.url,
                record.normalized_url,
                record.depth,
                record.priority,
                record.state.value,
                record.parent_url,
                record.attempts,
                record.next_fetch_at,
            ),
        )
        self.connection.commit()

    def record_fetch(self, result: FetchResult, raw_object_key: str) -> None:
        self.connection.execute(
            """
            insert into crawl_attempts(url, final_url, status, headers_json, elapsed_ms, raw_object_key)
            values (?, ?, ?, ?, ?, ?)
            """,
            (result.url, result.final_url, result.status, json.dumps(result.headers), result.elapsed_ms, raw_object_key),
        )
        self.connection.commit()

    def record_extraction(self, page: ExtractedPage, text_object_key: str) -> None:
        self.connection.execute(
            """
            insert into pages(
                url, final_url, title, meta_description, canonical_url, language, text_object_key,
                links_json, json_ld_json, metadata_json, content_hash, simhash, needs_render, render_reasons_json,
                tokopedia_products_json
            )
            values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            on conflict(url) do update set
                final_url=excluded.final_url,
                title=excluded.title,
                meta_description=excluded.meta_description,
                canonical_url=excluded.canonical_url,
                language=excluded.language,
                text_object_key=excluded.text_object_key,
                links_json=excluded.links_json,
                json_ld_json=excluded.json_ld_json,
                metadata_json=excluded.metadata_json,
                content_hash=excluded.content_hash,
                simhash=excluded.simhash,
                needs_render=excluded.needs_render,
                render_reasons_json=excluded.render_reasons_json,
                tokopedia_products_json=excluded.tokopedia_products_json
            """,
            (
                page.url,
                page.final_url,
                page.title,
                page.meta_description,
                page.canonical_url,
                page.language,
                text_object_key,
                json.dumps(page.links),
                json.dumps(page.json_ld),
                json.dumps(page.metadata),
                page.content_hash,
                str(page.simhash),
                int(page.needs_render),
                json.dumps(page.render_reasons),
                json.dumps([asdict(product) for product in page.tokopedia_products]),
            ),
        )
        self.connection.execute(
            "insert or ignore into content_fingerprints(content_hash, simhash, url) values (?, ?, ?)",
            (page.content_hash, str(page.simhash), page.url),
        )
        self.connection.commit()

    def record_failure(self, failure: CrawlFailure) -> None:
        self.connection.execute(
            "insert into failures(url, failure_class, message, retryable, status) values (?, ?, ?, ?, ?)",
            (failure.url, failure.failure_class.value, failure.message, int(failure.retryable), failure.status),
        )
        self.connection.commit()

    def _migrate(self) -> None:
        self.connection.executescript(
            """
            create table if not exists crawl_jobs (
                id integer primary key,
                name text,
                created_at datetime default current_timestamp
            );
            create table if not exists urls (
                normalized_url text primary key,
                url text not null,
                depth integer not null,
                priority integer not null,
                state text not null,
                parent_url text,
                attempts integer not null default 0,
                next_fetch_at real not null default 0
            );
            create table if not exists hosts (
                host text primary key,
                crawl_delay real,
                max_concurrency integer default 1,
                updated_at datetime default current_timestamp
            );
            create table if not exists robots_policies (
                host text primary key,
                policy_json text not null,
                fetched_at datetime default current_timestamp
            );
            create table if not exists crawl_attempts (
                id integer primary key,
                url text not null,
                final_url text,
                status integer,
                headers_json text,
                elapsed_ms real,
                raw_object_key text,
                created_at datetime default current_timestamp
            );
            create table if not exists pages (
                url text primary key,
                final_url text,
                title text,
                meta_description text,
                canonical_url text,
                language text,
                text_object_key text,
                links_json text,
                json_ld_json text,
                metadata_json text,
                content_hash text,
                simhash text,
                needs_render integer,
                render_reasons_json text,
                tokopedia_products_json text,
                created_at datetime default current_timestamp
            );
            create table if not exists content_fingerprints (
                content_hash text primary key,
                simhash text not null,
                url text not null
            );
            create table if not exists sitemaps (
                url text primary key,
                host text,
                discovered_at datetime default current_timestamp
            );
            create table if not exists failures (
                id integer primary key,
                url text not null,
                failure_class text not null,
                message text not null,
                retryable integer not null,
                status integer,
                created_at datetime default current_timestamp
            );
            """
        )
        self._ensure_column("pages", "tokopedia_products_json", "text")
        self.connection.commit()

    def _ensure_column(self, table: str, column: str, definition: str) -> None:
        existing = {row[1] for row in self.connection.execute(f"pragma table_info({table})").fetchall()}
        if column not in existing:
            self.connection.execute(f"alter table {table} add column {column} {definition}")


def state_payload(record: URLRecord) -> dict[str, object]:
    payload = asdict(record)
    payload["state"] = record.state.value if isinstance(record.state, URLState) else str(record.state)
    return payload
