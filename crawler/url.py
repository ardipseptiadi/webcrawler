from __future__ import annotations

import ipaddress
import posixpath
import socket
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit


TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "igshid",
    "mc_cid",
    "mc_eid",
    "mkt_tok",
    "msclkid",
    "oly_anon_id",
    "oly_enc_id",
    "utm_campaign",
    "utm_content",
    "utm_medium",
    "utm_source",
    "utm_term",
}


@dataclass(frozen=True)
class NormalizedURL:
    original: str
    value: str
    host: str
    scheme: str


class URLValidationError(ValueError):
    pass


def normalize_url(url: str, base_url: str | None = None) -> NormalizedURL:
    joined = urljoin(base_url, url) if base_url else url
    parsed = urlsplit(joined.strip())
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise URLValidationError(f"unsupported URL scheme: {parsed.scheme!r}")
    if not parsed.hostname:
        raise URLValidationError("URL is missing a host")

    host = parsed.hostname.rstrip(".").lower()
    port = parsed.port
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"

    raw_path = unquote(parsed.path or "/")
    normalized_path = posixpath.normpath(raw_path)
    if raw_path.endswith("/") and not normalized_path.endswith("/"):
        normalized_path += "/"
    if not normalized_path.startswith("/"):
        normalized_path = f"/{normalized_path}"
    path = quote(normalized_path, safe="/:@")
    query_pairs = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in TRACKING_PARAMS
    ]
    query = urlencode(sorted(query_pairs), doseq=True)
    value = urlunsplit((scheme, netloc, path, query, ""))
    return NormalizedURL(original=url, value=value, host=host, scheme=scheme)


def strip_url_credentials(url: str) -> str:
    parsed = urlsplit(url)
    if not parsed.hostname:
        return url
    host = parsed.hostname
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urlunsplit((parsed.scheme, host, parsed.path, parsed.query, parsed.fragment))


def is_public_ip(ip: str) -> bool:
    address = ipaddress.ip_address(ip)
    return not (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


def assert_public_host(host: str) -> None:
    try:
        addresses = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise URLValidationError(f"DNS resolution failed for {host}") from exc

    ips = {item[4][0] for item in addresses}
    blocked = [ip for ip in ips if not is_public_ip(ip)]
    if blocked:
        raise URLValidationError(f"host resolves to blocked address: {blocked[0]}")
