"""Brave Search engine (web API version).

Brave provides a public HTML search interface that is harder to block.
Also supports custom headers and User-Agent rotation.
"""

from __future__ import annotations

import logging
import random
from typing import Any, Dict, List, Optional

from .base import SearchEngine, SearchResult

logger = logging.getLogger(__name__)

# User-Agent pool for rotation — simulating different browsers/OS
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:129.0) Gecko/20100101 Firefox/129.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
]


class BraveEngine(SearchEngine):
    """Search via Brave Search (HTML API version)."""

    engine_name = "Brave"

    def __init__(self, *, enabled: bool = True, **kwargs):
        super().__init__(enabled=enabled, **kwargs)
        # Randomize User-Agent on initialization
        self.user_agent = random.choice(USER_AGENTS)
        self.custom_headers["Accept-Language"] = "en-US,en;q=0.9"

    async def execute(self, query: str, **kwargs: Any) -> List[SearchResult]:
        if not self.enabled:
            logger.warning("Brave engine is disabled")
            return []

        import httpx

        limit = kwargs.get("limit", self.max_results)
        results: List[SearchResult] = []
        errors = []

        # Try multiple Brave endpoints
        endpoints = [
            "https://search.brave.com/search?q={query}&offset=0&tf=&source=wde&search_source=web&format=json",
            "https://search.brave.com/search?q={query}&offset=0&tf=&source=wde",
        ]

        blocked_page = False
        for endpoint_template in endpoints:
            if not results and len(errors) < 2:
                url = endpoint_template.format(query=query.replace(" ", "+"))
                headers = self.get_headers()
                # Add header for JSON (first endpoint returns JSON with ?format=json)
                if "format=json" in url:
                    headers["Accept"] = "application/json, text/html, */*"

                try:
                    async with httpx.AsyncClient(
                        timeout=self.timeout,
                        follow_redirects=True,
                        limits=httpx.Limits(max_connections=10),
                    ) as client:
                        resp = await client.get(url, headers=headers)
                        resp.raise_for_status()

                        # Try parsing as JSON (Brave API returns JSON with ?format=json)
                        if "format=json" in url:
                            try:
                                data = resp.json()
                                results.extend(self._parse_json(data))
                                logger.info("Brave JSON result: %d results", len(results))
                                continue
                            except Exception:
                                pass

                        # If not JSON, parse HTML fallback
                        html_text = resp.text
                        if html_text and _challenge(html_text):
                            blocked_page = True
                            continue
                        if html_text and len(html_text) > 500:
                            results.extend(self._parse_html(html_text))
                            logger.info("Brave HTML result: %d results", len(results))
                except Exception as e:
                    errors.append(f"{url}: {e}")
                    logger.debug("Brave search failed on endpoint: %s", e)

        if not results and errors:
            for err in errors:
                logger.warning("Brave error: %s", err)

        if not results and blocked_page and self.use_window:
            target = "https://search.brave.com/search?q=" + query.replace(" ", "+")
            results.extend(await self.window_links(target))

        return self._limit_results(results, limit)

    def _parse_json(self, data: Dict[str, Any]) -> List[SearchResult]:
        """Parse JSON response from Brave API."""
        results = []
        
        # Answer box answers
        for item in data.get("answer_box", {}).get("answers", []):
            title = self._clean_text(item.get("answer", ""))
            url = item.get("link", "")
            if title and url:
                results.append(SearchResult(
                    title=title,
                    url=url,
                    source_engine="Brave/API",
                ))

        # Skip duplicate answers
        for _ in data.get("answer_box", {}).get("answer", []):
            pass

        # Main results (if available in other format)
        for item in data.get("results", []):
            title = self._clean_text(item.get("title", ""))
            url = item.get("link", "")
            snippet = self._clean_text(item.get("description", ""))
            if title and url:
                results.append(SearchResult(
                    title=title,
                    url=url,
                    snippet=snippet[:500],
                    source_engine="Brave/API",
                ))

        return results

    def _parse_html(self, html_text: str) -> List[SearchResult]:
        """Parse HTML response from Brave (fallback)."""
        import re
        results = []

        # Find result links
        link_pattern = re.compile(r'<a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', re.DOTALL)
        
        for m in link_pattern.finditer(html_text):
            url = m.group(1)
            inner_html = m.group(2)
            title_raw = re.sub(r"<[^>]+>", "", inner_html).strip() if inner_html else ""
            if not title_raw or len(title_raw) < 3:
                continue

            results.append(SearchResult(
                title=self._clean_text(title_raw),
                url=url,
                source_engine="Brave/HTML",
            ))

        return results[:10]


def _challenge(html: str) -> bool:
    from ..browser_window import looks_blocked

    return looks_blocked(html)
