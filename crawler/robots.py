from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class RobotsPolicy:
    user_agent: str = "*"
    disallow: tuple[str, ...] = ()
    allow: tuple[str, ...] = ()
    crawl_delay: float | None = None
    sitemaps: tuple[str, ...] = field(default_factory=tuple)

    def allowed(self, url: str) -> bool:
        path = urlsplit(url).path or "/"
        matched_allow = max((rule for rule in self.allow if path.startswith(rule)), key=len, default="")
        matched_disallow = max((rule for rule in self.disallow if rule and path.startswith(rule)), key=len, default="")
        return len(matched_allow) >= len(matched_disallow)


def parse_robots(text: str, user_agent: str = "*") -> RobotsPolicy:
    groups: list[dict[str, list[str]]] = []
    current: dict[str, list[str]] = {}
    sitemaps: list[str] = []

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = [part.strip() for part in line.split(":", 1)]
        key = key.lower()
        if key == "sitemap":
            sitemaps.append(value)
            continue
        if key == "user-agent":
            if current and "user-agent" in current and any(k != "user-agent" for k in current):
                groups.append(current)
                current = {}
            current.setdefault("user-agent", []).append(value.lower())
            continue
        current.setdefault(key, []).append(value)

    if current:
        groups.append(current)

    selected = _select_group(groups, user_agent.lower())
    crawl_delay = None
    if selected.get("crawl-delay"):
        try:
            crawl_delay = float(selected["crawl-delay"][0])
        except ValueError:
            crawl_delay = None

    return RobotsPolicy(
        user_agent=user_agent,
        disallow=tuple(selected.get("disallow", [])),
        allow=tuple(selected.get("allow", [])),
        crawl_delay=crawl_delay,
        sitemaps=tuple(sitemaps),
    )


def _select_group(groups: list[dict[str, list[str]]], user_agent: str) -> dict[str, list[str]]:
    wildcard: dict[str, list[str]] = {}
    for group in groups:
        agents = group.get("user-agent", [])
        if user_agent in agents:
            return group
        if "*" in agents:
            wildcard = group
    return wildcard

