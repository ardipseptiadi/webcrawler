from __future__ import annotations

from dataclasses import dataclass, field
try:
    from enum import StrEnum
except ImportError:  # Python 3.10 compatibility for local development.
    from enum import Enum

    class StrEnum(str, Enum):
        pass
from typing import Any


class URLState(StrEnum):
    DISCOVERED = "discovered"
    QUEUED = "queued"
    FETCHING = "fetching"
    FETCHED = "fetched"
    RENDERED = "rendered"
    FAILED = "failed"
    BLOCKED_BY_ROBOTS = "blocked_by_robots"
    DUPLICATE = "duplicate"
    RETRY_SCHEDULED = "retry_scheduled"


class FailureClass(StrEnum):
    DNS = "dns"
    TLS = "tls"
    TIMEOUT = "timeout"
    HTTP_STATUS = "http_status"
    ROBOTS = "robots"
    RENDER_TIMEOUT = "render_timeout"
    EXTRACTION_ERROR = "extraction_error"
    CONTENT_TOO_LARGE = "content_too_large"
    INVALID_URL = "invalid_url"
    SECURITY_BLOCK = "security_block"
    UNSUPPORTED_MIME = "unsupported_mime"
    NETWORK = "network"


@dataclass(frozen=True)
class URLRecord:
    url: str
    normalized_url: str
    depth: int = 0
    priority: int = 0
    state: URLState = URLState.DISCOVERED
    parent_url: str | None = None
    attempts: int = 0
    next_fetch_at: float = 0.0


@dataclass(frozen=True)
class FetchResult:
    url: str
    final_url: str
    status: int
    headers: dict[str, str]
    body: bytes
    elapsed_ms: float
    redirects: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        charset = "utf-8"
        content_type = self.headers.get("content-type", "")
        for part in content_type.split(";"):
            part = part.strip()
            if part.lower().startswith("charset="):
                charset = part.split("=", 1)[1].strip()
        return self.body.decode(charset, errors="replace")


@dataclass(frozen=True)
class TokopediaProduct:
    product_url: str
    title: str | None
    price_text: str | None
    image_url: str | None
    image_alt: str | None
    store_name: str | None
    location: str | None
    raw_text: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ExtractedPage:
    url: str
    final_url: str
    title: str | None
    meta_description: str | None
    canonical_url: str | None
    alternate_urls: list[str]
    language: str | None
    text: str
    links: list[str]
    json_ld: list[dict[str, Any]]
    metadata: dict[str, str]
    needs_render: bool
    render_reasons: list[str]
    content_hash: str
    simhash: int
    tokopedia_products: list[TokopediaProduct] = field(default_factory=list)


@dataclass(frozen=True)
class RenderResult:
    url: str
    html: str
    links: list[str]
    elapsed_ms: float


@dataclass(frozen=True)
class CrawlFailure:
    url: str
    failure_class: FailureClass
    message: str
    retryable: bool
    status: int | None = None
