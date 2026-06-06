from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from urllib.parse import urljoin

from crawler.dedupe import content_hash, simhash
from crawler.models import ExtractedPage, FetchResult, TokopediaProduct
from crawler.url import normalize_url


FRAMEWORK_MARKERS = (
    "__NEXT_DATA__",
    "data-reactroot",
    "ng-version",
    "window.__NUXT__",
    "sveltekit",
    "remix-run",
    "astro-island",
    "vite",
)


class HTMLExtractor:
    def extract(self, result: FetchResult, html: str | None = None) -> ExtractedPage:
        source = html if html is not None else result.text
        parser = _ExtractorParser(result.final_url)
        parser.feed(source)
        text = " ".join(parser.text_parts)
        exact_hash = content_hash(text or source)
        fingerprint = simhash(text or source)
        links = _normalize_links(parser.links, result.final_url)
        tokopedia_products = _extract_tokopedia_products(source, result.final_url)
        render_reasons = _render_reasons(source, text, links, parser.script_count, parser.empty_spa_roots)
        return ExtractedPage(
            url=result.url,
            final_url=result.final_url,
            title=parser.title.strip() if parser.title else None,
            meta_description=parser.meta_description,
            canonical_url=_first_normalized(parser.canonical_url, result.final_url),
            alternate_urls=_normalize_links(parser.alternate_urls, result.final_url),
            language=parser.language,
            text=text,
            links=links,
            json_ld=parser.json_ld,
            metadata=parser.metadata,
            needs_render=bool(render_reasons),
            render_reasons=render_reasons,
            content_hash=exact_hash,
            simhash=fingerprint,
            tokopedia_products=tokopedia_products,
        )


class _ExtractorParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.links: list[str] = []
        self.alternate_urls: list[str] = []
        self.canonical_url: str | None = None
        self.meta_description: str | None = None
        self.metadata: dict[str, str] = {}
        self.json_ld: list[dict[str, object]] = []
        self.text_parts: list[str] = []
        self.title = ""
        self.language: str | None = None
        self.script_count = 0
        self.empty_spa_roots = 0
        self._in_title = False
        self._in_script_json_ld = False
        self._script_buffer: list[str] = []
        self._skip_text_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {key.lower(): value or "" for key, value in attrs}
        tag = tag.lower()
        if tag == "html":
            self.language = attrs_dict.get("lang") or self.language
        if tag == "title":
            self._in_title = True
        if tag in {"script", "style", "noscript", "template"}:
            self._skip_text_depth += 1
        if tag == "script":
            self.script_count += 1
            self._in_script_json_ld = attrs_dict.get("type", "").lower() == "application/ld+json"
            self._script_buffer = []
        if tag == "a" and attrs_dict.get("href"):
            self.links.append(attrs_dict["href"])
        if tag == "link":
            rel = attrs_dict.get("rel", "").lower()
            href = attrs_dict.get("href")
            if href and "canonical" in rel:
                self.canonical_url = href
            if href and ("alternate" in rel or "next" in rel or "prev" in rel):
                self.alternate_urls.append(href)
                self.links.append(href)
        if tag == "meta":
            name = attrs_dict.get("name") or attrs_dict.get("property")
            content = attrs_dict.get("content")
            if name and content:
                self.metadata[name.lower()] = content
                if name.lower() == "description":
                    self.meta_description = content
        if tag in {"div", "main"}:
            element_id = attrs_dict.get("id", "")
            if element_id in {"root", "__next", "app"}:
                self.empty_spa_roots += 1

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        if tag in {"script", "style", "noscript", "template"}:
            self._skip_text_depth = max(0, self._skip_text_depth - 1)
        if tag == "script" and self._in_script_json_ld:
            self._parse_json_ld()
            self._in_script_json_ld = False

    def handle_data(self, data: str) -> None:
        if self._in_script_json_ld:
            self._script_buffer.append(data)
            return
        if self._in_title:
            self.title += data
        if self._skip_text_depth:
            return
        cleaned = " ".join(data.split())
        if cleaned and not _looks_like_noise(cleaned):
            self.text_parts.append(cleaned)

    def _parse_json_ld(self) -> None:
        raw = "".join(self._script_buffer).strip()
        if not raw:
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return
        if isinstance(payload, dict):
            self.json_ld.append(payload)
        elif isinstance(payload, list):
            self.json_ld.extend(item for item in payload if isinstance(item, dict))


def _normalize_links(links: list[str], base_url: str) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for link in links:
        try:
            item = normalize_url(link, base_url=base_url).value
        except ValueError:
            continue
        if item not in seen:
            normalized.append(item)
            seen.add(item)
    return normalized


def _first_normalized(url: str | None, base_url: str) -> str | None:
    if not url:
        return None
    normalized = _normalize_links([urljoin(base_url, url)], base_url)
    return normalized[0] if normalized else None


def _render_reasons(source: str, text: str, links: list[str], script_count: int, empty_spa_roots: int) -> list[str]:
    reasons: list[str] = []
    text_tokens = re.findall(r"\w+", text)
    if len(text_tokens) < 25 and script_count >= 3:
        reasons.append("low_text_density")
    if len(links) < 2 and script_count >= 3:
        reasons.append("low_link_density")
    if empty_spa_roots and len(text_tokens) < 60:
        reasons.append("empty_spa_root")
    lowered = source.lower()
    for marker in FRAMEWORK_MARKERS:
        if marker.lower() in lowered:
            reasons.append(f"framework_marker:{marker}")
            break
    if script_count > 15 and len(text_tokens) < 100:
        reasons.append("heavy_script_ratio")
    return reasons


class _TokopediaCategoryParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.products: list[TokopediaProduct] = []
        self._root_depth = 0
        self._current: dict[str, object] | None = None
        self._tag_stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {key.lower(): value or "" for key, value in attrs}
        tag = tag.lower()
        self._tag_stack.append(tag)

        if tag == "div" and attrs_dict.get("data-testid") == "lstCL2ProductList":
            self._root_depth = 1
            return

        if self._root_depth > 0:
            if tag == "div":
                self._root_depth += 1
            if tag == "a" and attrs_dict.get("data-testid") == "lnkProductContainer":
                self._current = {
                    "href": attrs_dict.get("href", ""),
                    "texts": [],
                    "image_url": None,
                    "image_alt": None,
                }
                return

            if self._current is not None and tag == "img":
                current = self._current
                if not current.get("image_url") and attrs_dict.get("src"):
                    current["image_url"] = attrs_dict.get("src")
                    current["image_alt"] = attrs_dict.get("alt")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._tag_stack:
            self._tag_stack.pop()

        if self._root_depth > 0 and tag == "div":
            self._root_depth = max(0, self._root_depth - 1)

        if self._current is not None and tag == "a":
            self._finalize_current()

    def handle_data(self, data: str) -> None:
        if not self._current or self._root_depth <= 0:
            return
        cleaned = " ".join(data.split())
        if cleaned and cleaned != "Tambah ke Wishlist" and not _looks_like_noise(cleaned):
            texts = self._current.setdefault("texts", [])
            if isinstance(texts, list):
                texts.append(cleaned)

    def _finalize_current(self) -> None:
        current = self._current
        self._current = None
        if not current:
            return
        texts = [text for text in current.get("texts", []) if isinstance(text, str)]
        product_url = _safe_normalized_url(current.get("href", ""), self.base_url)
        if not product_url:
            return
        price = next((text for text in texts if text.startswith("Rp")), None)
        title = None
        if texts:
            for text in texts:
                if text.startswith("Rp"):
                    break
                title = text
                break
        if not title and current.get("image_alt"):
            title = str(current["image_alt"])
        price_index = next((index for index, text in enumerate(texts) if text.startswith("Rp")), -1)
        location = None
        store_name = None
        if price_index >= 0:
            trailing = [text for text in texts[price_index + 1 :] if text]
            if len(trailing) >= 2:
                location, store_name = trailing[-2], trailing[-1]
            elif len(trailing) == 1:
                location = trailing[0]
        product = TokopediaProduct(
            product_url=product_url,
            title=title,
            price_text=price,
            image_url=current.get("image_url"),
            image_alt=current.get("image_alt"),
            store_name=store_name,
            location=location,
            raw_text=texts,
        )
        self.products.append(product)


def _extract_tokopedia_products(source: str, base_url: str) -> list[TokopediaProduct]:
    lowered = source.lower()
    if "data-testid=\"lstcl2productlist\"" not in lowered and "data-testid='lstcl2productlist'" not in lowered:
        return []
    parser = _TokopediaCategoryParser(base_url)
    parser.feed(source)
    return parser.products


def _safe_normalized_url(url: str, base_url: str) -> str | None:
    try:
        return normalize_url(url, base_url=base_url).value
    except ValueError:
        return None


def _looks_like_noise(text: str) -> bool:
    if text.startswith(".css-"):
        return True
    if text.startswith("background:") or text.startswith("position:") or text.startswith("color:"):
        return True
    if "{" in text and "}" in text:
        return True
    if text.startswith("var("):
        return True
    return False
