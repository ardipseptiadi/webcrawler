from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from crawler.exporter import ExportConfig, TokopediaExporter
from crawler.models import ExtractedPage, TokopediaProduct
from crawler.storage import FileObjectStore, SQLiteCrawlStore


class ExporterTests(unittest.TestCase):
    def test_exports_tokopedia_products_to_jsonl_and_csv(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db = root / "crawler.sqlite3"
            objects = FileObjectStore(root / "objects")
            store = SQLiteCrawlStore(db)
            store.record_extraction(
                ExtractedPage(
                    url="https://www.tokopedia.com/p/komputer-laptop/desktop-mini-pc",
                    final_url="https://www.tokopedia.com/p/komputer-laptop/desktop-mini-pc",
                    title="Tokopedia Mini PC",
                    meta_description=None,
                    canonical_url=None,
                    alternate_urls=[],
                    language="id",
                    text="some text",
                    links=[],
                    json_ld=[],
                    metadata={},
                    needs_render=False,
                    render_reasons=[],
                    content_hash="hash",
                    simhash=1,
                    tokopedia_products=[
                        TokopediaProduct(
                            product_url="https://www.tokopedia.com/intelstore-id/product-1",
                            title="Product One",
                            price_text="Rp9.669.000",
                            image_url="https://img.example.com/p1.jpg",
                            image_alt="Product One",
                            store_name="INTEL STORE ID",
                            location="Jakarta Utara",
                            raw_text=["Product One", "Rp9.669.000"],
                        )
                    ],
                ),
                objects.put_text("text/page.txt", "some text"),
            )

            exporter = TokopediaExporter(db)
            jsonl_path = root / "tokopedia.jsonl"
            csv_path = root / "tokopedia.csv"

            stats_jsonl = exporter.export(ExportConfig(db_path=db, output_path=jsonl_path, format="jsonl"))
            stats_csv = exporter.export(ExportConfig(db_path=db, output_path=csv_path, format="csv"))

            self.assertEqual(stats_jsonl["products_exported"], 1)
            self.assertEqual(stats_csv["products_exported"], 1)

            jsonl_lines = jsonl_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(jsonl_lines), 1)
            exported = json.loads(jsonl_lines[0])
            self.assertEqual(exported["title"], "Product One")
            self.assertEqual(exported["price_text"], "Rp9.669.000")
            self.assertEqual(exported["page_url"], "https://www.tokopedia.com/p/komputer-laptop/desktop-mini-pc")

            csv_text = csv_path.read_text(encoding="utf-8")
            self.assertIn("page_url,page_title,page_language,page_created_at,product_url,title,price_text", csv_text)
            self.assertIn("Product One", csv_text)


if __name__ == "__main__":
    unittest.main()

