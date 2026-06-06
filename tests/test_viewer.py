from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from crawler.models import ExtractedPage
from crawler.storage import FileObjectStore, SQLiteCrawlStore
from crawler.viewer import CrawlDataReader, render_home


class ViewerTests(unittest.TestCase):
    def test_reader_summary_and_read_only_query(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = SQLiteCrawlStore(root / "crawler.sqlite3")
            object_store = FileObjectStore(root / "objects")
            text_key = object_store.put_text("text/aa/page.txt", "hello extracted text")
            store.record_extraction(
                ExtractedPage(
                    url="https://example.com/",
                    final_url="https://example.com/",
                    title="Example",
                    meta_description="Example page",
                    canonical_url="https://example.com/",
                    alternate_urls=[],
                    language="en",
                    text="hello extracted text",
                    links=["https://example.com/next"],
                    json_ld=[],
                    metadata={"description": "Example page"},
                    needs_render=False,
                    render_reasons=[],
                    content_hash="abc",
                    simhash=123,
                ),
                text_key,
            )

            reader = CrawlDataReader(root / "crawler.sqlite3", root / "objects")
            self.assertEqual(reader.summary()["pages"], 1)
            columns, rows = reader.run_query("select title from pages")
            self.assertEqual(columns, ["title"])
            self.assertEqual(rows[0]["title"], "Example")
            self.assertIn("hello extracted text", reader.read_object_text(text_key))

            with self.assertRaises(ValueError):
                reader.run_query("delete from pages")

    def test_render_home_contains_advanced_link(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            SQLiteCrawlStore(root / "crawler.sqlite3")
            html = render_home(CrawlDataReader(root / "crawler.sqlite3", root / "objects"))
            self.assertIn("Advanced SQL", html)
            self.assertIn("Recent Pages", html)


if __name__ == "__main__":
    unittest.main()

