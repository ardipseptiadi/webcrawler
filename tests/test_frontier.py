from __future__ import annotations

import unittest

from crawler.frontier import URLFrontier


class FrontierTests(unittest.TestCase):
    def test_dedupes_and_orders_by_priority(self) -> None:
        frontier = URLFrontier(default_delay_seconds=0, max_depth=2)
        frontier.add("https://example.com/a", priority=1)
        frontier.add("https://example.com/b", priority=5)
        frontier.add("https://example.com/a#fragment", priority=10)

        first = frontier.next(now=100)
        self.assertIsNotNone(first)
        self.assertEqual(first.normalized_url, "https://example.com/b")
        self.assertEqual(len(frontier.records), 2)

    def test_max_depth(self) -> None:
        frontier = URLFrontier(max_depth=1)
        self.assertIsNone(frontier.add("https://example.com/deep", depth=2))


if __name__ == "__main__":
    unittest.main()

