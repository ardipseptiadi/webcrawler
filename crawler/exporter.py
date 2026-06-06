from __future__ import annotations

import argparse
import csv
import io
import json
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO


@dataclass(frozen=True)
class ExportConfig:
    db_path: Path
    output_path: Path | None = None
    format: str = "jsonl"
    page_url: str | None = None
    limit: int | None = None


@dataclass(frozen=True)
class ExportedTokopediaProduct:
    page_url: str
    page_title: str | None
    page_language: str | None
    page_created_at: str | None
    product_url: str
    title: str | None
    price_text: str | None
    image_url: str | None
    image_alt: str | None
    store_name: str | None
    location: str | None
    source_text: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_url": self.page_url,
            "page_title": self.page_title,
            "page_language": self.page_language,
            "page_created_at": self.page_created_at,
            "product_url": self.product_url,
            "title": self.title,
            "price_text": self.price_text,
            "image_url": self.image_url,
            "image_alt": self.image_alt,
            "store_name": self.store_name,
            "location": self.location,
            "source_text": self.source_text,
        }


class TokopediaExporter:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def connect(self) -> sqlite3.Connection:
        uri = f"file:{self.db_path.resolve()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
        connection.row_factory = sqlite3.Row
        return connection

    def iter_products(self, page_url: str | None = None, limit: int | None = None):
        sql = """
            select url, title, language, created_at, tokopedia_products_json
            from pages
            where tokopedia_products_json is not null
              and tokopedia_products_json <> '[]'
        """
        params: list[Any] = []
        if page_url:
            sql += " and url = ?"
            params.append(page_url)
        sql += " order by created_at desc"
        if limit is not None:
            sql += " limit ?"
            params.append(limit)

        with self.connect() as connection:
            for row in connection.execute(sql, params):
                products = _json_list_of_dicts(row["tokopedia_products_json"])
                for product in products:
                    yield ExportedTokopediaProduct(
                        page_url=row["url"],
                        page_title=row["title"],
                        page_language=row["language"],
                        page_created_at=row["created_at"],
                        product_url=str(product.get("product_url", "")),
                        title=_string_or_none(product.get("title")),
                        price_text=_string_or_none(product.get("price_text")),
                        image_url=_string_or_none(product.get("image_url")),
                        image_alt=_string_or_none(product.get("image_alt")),
                        store_name=_string_or_none(product.get("store_name")),
                        location=_string_or_none(product.get("location")),
                        source_text=[str(item) for item in product.get("raw_text", []) if item is not None],
                    )

    def export(self, config: ExportConfig) -> dict[str, int]:
        products = list(self.iter_products(page_url=config.page_url, limit=config.limit))
        if config.format == "jsonl":
            payload = "\n".join(json.dumps(item.to_dict(), ensure_ascii=False) for item in products) + ("\n" if products else "")
        elif config.format == "json":
            payload = json.dumps([item.to_dict() for item in products], ensure_ascii=False, indent=2) + "\n"
        elif config.format == "csv":
            output = io.StringIO()
            fieldnames = list(_csv_fieldnames())
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            for item in products:
                writer.writerow(item.to_dict())
            payload = output.getvalue()
        else:
            raise ValueError(f"unsupported export format: {config.format}")

        self._write_payload(payload, config.output_path)
        return {"products_exported": len(products)}

    @staticmethod
    def _write_payload(payload: str, output_path: Path | None) -> None:
        if output_path is None:
            sys.stdout.write(payload)
            return
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(payload, encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Export Tokopedia product cards from crawl SQLite data.")
    parser.add_argument("--db", default=".crawl-data/crawler.sqlite3", help="Path to crawler.sqlite3.")
    parser.add_argument("--output", help="Write export to a file instead of stdout.")
    parser.add_argument("--format", choices=("jsonl", "json", "csv"), default="jsonl")
    parser.add_argument("--page-url", help="Export a single page URL instead of all Tokopedia pages.")
    parser.add_argument("--limit", type=int, help="Limit the number of source pages exported.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    exporter = TokopediaExporter(Path(args.db))
    stats = exporter.export(
        ExportConfig(
            db_path=Path(args.db),
            output_path=Path(args.output) if args.output else None,
            format=args.format,
            page_url=args.page_url,
            limit=args.limit,
        )
    )
    if args.output:
        print(json.dumps(stats, indent=2, sort_keys=True))


def _json_list_of_dicts(raw: str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _csv_fieldnames() -> tuple[str, ...]:
    return (
        "page_url",
        "page_title",
        "page_language",
        "page_created_at",
        "product_url",
        "title",
        "price_text",
        "image_url",
        "image_alt",
        "store_name",
        "location",
        "source_text",
    )


if __name__ == "__main__":
    main()
