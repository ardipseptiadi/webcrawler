from __future__ import annotations

import asyncio
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from crawler.models import CrawlFailure, FailureClass, FetchResult
from crawler.url import URLValidationError, assert_public_host, normalize_url, strip_url_credentials


@dataclass(frozen=True)
class FetchConfig:
    timeout_seconds: float = 10.0
    max_bytes: int = 2_000_000
    max_redirects: int = 5
    user_agent: str = "ModernWebCrawler/0.1 (+https://example.local/crawler)"
    allowed_mime_prefixes: tuple[str, ...] = ("text/html", "application/xhtml+xml")
    allow_private_networks: bool = False
    verify_tls: bool = True
    ca_file: str | None = None


class StaticFetcher:
    def __init__(self, config: FetchConfig | None = None) -> None:
        self.config = config or FetchConfig()

    async def fetch(self, url: str) -> FetchResult | CrawlFailure:
        return await asyncio.to_thread(self._fetch_sync, url)

    def _fetch_sync(self, url: str) -> FetchResult | CrawlFailure:
        try:
            normalized = normalize_url(strip_url_credentials(url))
            if not self.config.allow_private_networks:
                assert_public_host(normalized.host)
        except URLValidationError as exc:
            return CrawlFailure(url=url, failure_class=FailureClass.SECURITY_BLOCK, message=str(exc), retryable=False)

        request = urllib.request.Request(
            normalized.value,
            headers={"User-Agent": self.config.user_agent, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1"},
            method="GET",
        )
        context = _ssl_context(self.config)
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=context),
            _LimitedRedirectHandler(self.config.max_redirects),
        )
        started = time.perf_counter()
        try:
            with opener.open(request, timeout=self.config.timeout_seconds) as response:
                headers = {key.lower(): value for key, value in response.headers.items()}
                content_type = headers.get("content-type", "").split(";")[0].lower()
                if content_type and not any(content_type.startswith(prefix) for prefix in self.config.allowed_mime_prefixes):
                    return CrawlFailure(
                        url=normalized.value,
                        failure_class=FailureClass.UNSUPPORTED_MIME,
                        message=f"unsupported MIME type: {content_type}",
                        retryable=False,
                        status=response.status,
                    )
                body = response.read(self.config.max_bytes + 1)
                if len(body) > self.config.max_bytes:
                    return CrawlFailure(
                        url=normalized.value,
                        failure_class=FailureClass.CONTENT_TOO_LARGE,
                        message="response exceeded max_bytes",
                        retryable=False,
                        status=response.status,
                    )
                return FetchResult(
                    url=normalized.value,
                    final_url=response.url,
                    status=response.status,
                    headers=headers,
                    body=body,
                    elapsed_ms=(time.perf_counter() - started) * 1000,
                    redirects=getattr(response, "redirects", []),
                )
        except urllib.error.HTTPError as exc:
            retryable = exc.code in {429, 500, 502, 503, 504}
            return CrawlFailure(
                url=normalized.value,
                failure_class=FailureClass.HTTP_STATUS,
                message=str(exc),
                retryable=retryable,
                status=exc.code,
            )
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, TimeoutError):
                return CrawlFailure(normalized.value, FailureClass.TIMEOUT, str(reason), retryable=True)
            if isinstance(reason, ssl.SSLError):
                return CrawlFailure(normalized.value, FailureClass.TLS, str(reason), retryable=True)
            return CrawlFailure(normalized.value, FailureClass.NETWORK, str(reason), retryable=True)
        except TimeoutError as exc:
            return CrawlFailure(normalized.value, FailureClass.TIMEOUT, str(exc), retryable=True)


class _LimitedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, max_redirects: int) -> None:
        self.max_redirects = max_redirects
        self.redirects: list[str] = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        self.redirects.append(newurl)
        if len(self.redirects) > self.max_redirects:
            raise urllib.error.HTTPError(req.full_url, code, "too many redirects", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _ssl_context(config: FetchConfig) -> ssl.SSLContext:
    if not config.verify_tls:
        return ssl._create_unverified_context()  # noqa: S323 - explicit diagnostic escape hatch.
    return ssl.create_default_context(cafile=config.ca_file)
