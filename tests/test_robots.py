from __future__ import annotations

import unittest

from crawler.robots import parse_robots


class RobotsTests(unittest.TestCase):
    def test_parse_disallow_allow_delay_and_sitemap(self) -> None:
        policy = parse_robots(
            """
            User-agent: *
            Disallow: /private
            Allow: /private/public
            Crawl-delay: 2.5
            Sitemap: https://example.com/sitemap.xml
            """
        )
        self.assertFalse(policy.allowed("https://example.com/private/a"))
        self.assertTrue(policy.allowed("https://example.com/private/public/a"))
        self.assertEqual(policy.crawl_delay, 2.5)
        self.assertEqual(policy.sitemaps, ("https://example.com/sitemap.xml",))


if __name__ == "__main__":
    unittest.main()

