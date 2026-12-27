"""Improved DuckDuckGo fallback — with User-Agent rotation and proxying via alternative APIs."""

from __future__ import annotations

import logging
import random
import re
from html import unescape as html_unescape
from typing import Any, Dict, List, Optional

from .base import SearchEngine, SearchResult

logger = logging.getLogger(__name__)

DDG_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
]

# Alternative DuckDuckGo endpoints (if the main one is blocked)
DDG_ALTERNATIVES = [
    "https://html.duckduckgo.com/html/?q={query}",
    "https://lite.duckduckgo.com/lite/?q={query}",
]


class DDGFallbackEngine(SearchEngine):
    """Fallback engine based on DuckDuckGo with improved robustness."""

    engine_name = "DDG-Fallback"

    def __init__(self, *, enabled: bool = True, **kwargs):
        super().__init__(enabled=enabled, **kwargs)
        self.user_agent = random.choice(DDG_USER_AGENTS)
        # DDG works better with English queries for global results
        self.custom_headers["Accept-Language"] = "en-US,en;q=0.9"

    async def execute(self, query: str, **kwargs: Any) -> List[SearchResult]:
        if not self.enabled:
            return []

        import httpx

        limit = kwargs.get("limit", self.max_results)
        results: List[SearchResult] = []
        errors = []

        # Try alternative DuckDuckGo endpoints
        for endpoint in DDG_ALTERNATIVES:
            if not results and len(errors) < 3:
                url = endpoint.format(query=query.replace(" ", "+"))
                headers = self.get_headers()
                headers["Referer"] = "https://duckduckgo.com/"

                try:
                    async with httpx.AsyncClient(
                        timeout=self.timeout,
                        follow_redirects=True,
                        limits=httpx.Limits(max_connections=10),
                    ) as client:
                        resp = await client.get(url, headers=headers)
                        resp.raise_for_status()
                        html_text = resp.text

                        if "lite" in url and html_text:
                            results.extend(self._parse_lite_html(html_text))
                        else:
                            results.extend(self._parse_html(html_text))
                        logger.info("DDG result from %s: %d results", endpoint, len(results))
                except Exception as e:
                    errors.append(f"{endpoint}: {e}")

        if not results and errors:
            for err in errors:
                logger.warning("DDG error: %s", err)

        return self._limit_results(results, limit)

    def _parse_html(self, html_text: str) -> List[SearchResult]:
        """Parse main DDG HTML result."""
        results = []
        
        # Improved pattern to find DDG results
        result_pattern = re.compile(
            r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            re.DOTALL | re.IGNORECASE
        )
        
        # Pattern for snippet
        snippet_pattern = re.compile(
            r'class="result__snippet"[^>]*>(.*?)<',
            re.DOTALL | re.IGNORECASE
        )

        for m in result_pattern.finditer(html_text):
            href = html_unescape(m.group(1))
            title_raw = re.sub(r"<[^>]+>", "", html_unescape(m.group(2))).strip()
            
            if not title_raw or len(title_raw) < 3:
                continue

            # Extract DDG redirect URL
            if "uddg=" in href:
                um = re.search(r"uddg=([^&]+)", href)
                if um:
                    href = self._pct_decode(um.group(1))

            results.append(SearchResult(
                title=title_raw,
                url=href,
                source_engine="DDG/HTML",
            ))

        return results[:10]

    def _parse_lite_html(self, html_text: str) -> List[SearchResult]:
        """Parse DDG lite version (simpler structure)."""
        import re
        results = []
        
        # Lite version uses simple structure
        link_pattern = re.compile(
            r'<a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>',
            re.DOTALL | re.IGNORECASE
        )

        for m in link_pattern.finditer(html_text):
            url = m.group(1)
            title_raw = re.sub(r"<[^>]+>", "", m.group(2)).strip()
            
            if not title_raw or len(title_raw) < 3:
                continue
            
            results.append(SearchResult(
                title=title_raw,
                url=url,
                source_engine="DDG/Lite",
            ))

        return results[:10]

    @staticmethod
    def _pct_decode(s: str) -> str:
        """Percent-decode URL."""
        out = []
        i = 0
        while i < len(s):
            if s[i] == "%" and i + 2 < len(s):
                try:
                    out.append(chr(int(s[i + 1 : i + 3], 16)))
                    i += 3
                    continue
                except ValueError:
                    pass
            elif s[i] == "+":
                out.append(" ")
                i += 1
                continue
            out.append(s[i])
            i += 1
        return "".join(out)
