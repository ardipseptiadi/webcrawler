from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from crawler.models import RenderResult


@dataclass(frozen=True)
class RenderConfig:
    timeout_ms: int = 10_000
    wait_until: str = "networkidle"
    max_scrolls: int = 2
    block_resource_types: tuple[str, ...] = ("font", "image", "media")


class RendererUnavailable(RuntimeError):
    pass


class Renderer:
    async def render(self, url: str) -> RenderResult:
        raise NotImplementedError


class NullRenderer(Renderer):
    async def render(self, url: str) -> RenderResult:
        raise RendererUnavailable("JavaScript renderer is not enabled")


class PlaywrightRenderer(Renderer):
    def __init__(self, config: RenderConfig | None = None) -> None:
        self.config = config or RenderConfig()

    async def render(self, url: str) -> RenderResult:
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RendererUnavailable("install crawler[render] and Playwright browsers to enable rendering") from exc

        started = time.perf_counter()
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            context = await browser.new_context(java_script_enabled=True)
            await context.grant_permissions([])
            page = await context.new_page()

            async def route_handler(route):  # type: ignore[no-untyped-def]
                if route.request.resource_type in self.config.block_resource_types:
                    await route.abort()
                else:
                    await route.continue_()

            await page.route("**/*", route_handler)
            await page.goto(url, wait_until=self.config.wait_until, timeout=self.config.timeout_ms)
            for _ in range(self.config.max_scrolls):
                await page.mouse.wheel(0, 10_000)
                await asyncio.sleep(0.25)
            html = await page.content()
            links = await page.eval_on_selector_all("a[href]", "els => els.map(a => a.href)")
            await browser.close()
        return RenderResult(url=url, html=html, links=list(dict.fromkeys(links)), elapsed_ms=(time.perf_counter() - started) * 1000)

