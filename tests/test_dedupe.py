from __future__ import annotations

import unittest

from crawler.dedupe import ContentDeduper, content_hash, hamming_distance, simhash


class DedupeTests(unittest.TestCase):
    def test_exact_duplicate(self) -> None:
        deduper = ContentDeduper()
        text = "The same page content"
        exact = content_hash(text)
        fingerprint = simhash(text)
        deduper.add(exact, fingerprint)
        self.assertTrue(deduper.seen(exact, fingerprint))

    def test_hamming_distance(self) -> None:
        self.assertEqual(hamming_distance(0b1010, 0b1110), 1)


if __name__ == "__main__":
    unittest.main()

