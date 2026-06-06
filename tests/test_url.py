from __future__ import annotations

import unittest

from crawler.url import URLValidationError, is_public_ip, normalize_url, strip_url_credentials


class URLTests(unittest.TestCase):
    def test_normalize_removes_fragments_tracking_params_and_default_port(self) -> None:
        normalized = normalize_url("HTTPS://Example.COM:443/a/../b?utm_source=x&b=2&a=1#section")
        self.assertEqual(normalized.value, "https://example.com/b?a=1&b=2")
        self.assertEqual(normalized.host, "example.com")

    def test_normalize_resolves_relative_links(self) -> None:
        normalized = normalize_url("../next?z=1", base_url="https://example.com/docs/page")
        self.assertEqual(normalized.value, "https://example.com/next?z=1")

    def test_rejects_non_http_scheme(self) -> None:
        with self.assertRaises(URLValidationError):
            normalize_url("javascript:alert(1)")

    def test_strip_credentials(self) -> None:
        self.assertEqual(strip_url_credentials("https://user:pass@example.com:8443/a"), "https://example.com:8443/a")

    def test_private_ips_are_not_public(self) -> None:
        self.assertFalse(is_public_ip("127.0.0.1"))
        self.assertFalse(is_public_ip("10.0.0.1"))
        self.assertTrue(is_public_ip("93.184.216.34"))


if __name__ == "__main__":
    unittest.main()
