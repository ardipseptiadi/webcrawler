from __future__ import annotations

import unittest

from crawler.extractor import HTMLExtractor
from crawler.models import FetchResult


class ExtractorTests(unittest.TestCase):
    def test_extracts_metadata_links_text_and_json_ld(self) -> None:
        html = """
        <html lang="en">
          <head>
            <title>Example</title>
            <meta name="description" content="A page">
            <link rel="canonical" href="/canonical">
            <link rel="alternate" href="/id">
            <script type="application/ld+json">{"@type":"Article","headline":"Hi"}</script>
          </head>
          <body>
            <main>Hello crawler world</main>
            <a href="/next?utm_source=x&a=1">Next</a>
          </body>
        </html>
        """
        result = FetchResult("https://example.com/page", "https://example.com/page", 200, {"content-type": "text/html"}, html.encode(), 1)
        page = HTMLExtractor().extract(result)
        self.assertEqual(page.title, "Example")
        self.assertEqual(page.meta_description, "A page")
        self.assertEqual(page.canonical_url, "https://example.com/canonical")
        self.assertIn("https://example.com/next?a=1", page.links)
        self.assertEqual(page.language, "en")
        self.assertEqual(page.json_ld[0]["headline"], "Hi")
        self.assertIn("Hello crawler world", page.text)

    def test_detects_spa_render_need(self) -> None:
        html = '<html><body><div id="root"></div><script src="/a.js"></script><script src="/b.js"></script><script src="/c.js"></script></body></html>'
        result = FetchResult("https://example.com", "https://example.com", 200, {"content-type": "text/html"}, html.encode(), 1)
        page = HTMLExtractor().extract(result)
        self.assertTrue(page.needs_render)
        self.assertIn("empty_spa_root", page.render_reasons)

    def test_extracts_tokopedia_product_cards(self) -> None:
        html = """
        <html>
          <body>
            <div data-testid="lstCL2ProductList">
              <div class="css-bk6tzz e1nlzfl2">
                <a href="https://www.tokopedia.com/intelstore-id/product-1" data-testid="lnkProductContainer">
                  <div><span>Tambah ke Wishlist</span></div>
                  <div data-testid="divProductWrapper">
                    <img src="https://img.example.com/p1.jpg" alt="Product One">
                  </div>
                  <span>Product One</span>
                  <span>Rp9.669.000</span>
                  <span>Jakarta Utara</span>
                  <span>INTEL STORE ID</span>
                </a>
              </div>
              <div class="css-bk6tzz e1nlzfl2">
                <a href="/houseofit/product-2" data-testid="lnkProductContainer">
                  <div><span>Tambah ke Wishlist</span></div>
                  <img src="https://img.example.com/p2.jpg" alt="Product Two">
                  <span>Product Two</span>
                  <span>Rp10.599.000</span>
                  <span>Jakarta Pusat</span>
                  <span>House Of IT</span>
                </a>
              </div>
            </div>
          </body>
        </html>
        """
        result = FetchResult("https://www.tokopedia.com/p/komputer-laptop/desktop-mini-pc", "https://www.tokopedia.com/p/komputer-laptop/desktop-mini-pc", 200, {"content-type": "text/html"}, html.encode(), 1)
        page = HTMLExtractor().extract(result)
        self.assertEqual(len(page.tokopedia_products), 2)
        first = page.tokopedia_products[0]
        self.assertEqual(first.title, "Product One")
        self.assertEqual(first.price_text, "Rp9.669.000")
        self.assertEqual(first.location, "Jakarta Utara")
        self.assertEqual(first.store_name, "INTEL STORE ID")
        self.assertEqual(first.product_url, "https://www.tokopedia.com/intelstore-id/product-1")
        second = page.tokopedia_products[1]
        self.assertEqual(second.product_url, "https://www.tokopedia.com/houseofit/product-2")
        self.assertEqual(second.store_name, "House Of IT")


if __name__ == "__main__":
    unittest.main()
