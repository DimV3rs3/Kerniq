"""Base class for search engines."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SearchResult:
    """Single search result."""
    title: str
    url: str
    snippet: str = ""
    source_engine: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "source_engine": self.source_engine,
            "extra": self.extra,
        }


class SearchEngine:
    """Base class for all search engines.

    Each specific engine (SearXNG, Brave, Yandex) implements execute().
    Engines can have custom User-Agent strings, headers, and timeouts.
    """

    engine_name: str = "base"

    def __init__(
        self,
        *,
        enabled: bool = True,
        max_results: int = 10,
        timeout: float = 25.0,
        user_agent: Optional[str] = None,
        custom_headers: Optional[Dict[str, str]] = None,
        use_window: bool = True,
        window_delay: float = 2.0,
        challenge_wait: float = 40.0,
    ):
        self.enabled = enabled
        self.max_results = max_results
        self.timeout = timeout
        self.user_agent = user_agent or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        self.custom_headers = custom_headers or {}
        self.use_window = use_window
        self.window_delay = window_delay
        self.challenge_wait = challenge_wait

    def get_headers(self) -> Dict[str, str]:
        """Build request headers."""
        headers = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,ru-RU;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
            "Cache-Control": "max-age=3600",
        }
        headers.update(self.custom_headers)
        return headers

    async def execute(self, query: str, **kwargs: Any) -> List[SearchResult]:
        """Execute search. Must be implemented in subclasses."""
        raise NotImplementedError("Subclasses must implement execute()")

    def _clean_text(self, text: str) -> str:
        """Clean text from HTML tags and extra spaces."""
        import re
        # Remove HTML tags
        text = re.sub(r"<[^>]+>", "", text)
        # Handle entities (partially)
        text = text.replace("&nbsp;", " ")
        text = text.replace("&amp;", "&")
        text = text.replace("&lt;", "<")
        text = text.replace("&gt;", ">")
        text = text.replace("&#39;", "'")
        # Compress whitespace
        text = re.sub(r"\s+", " ", text).strip()
        return text

    def _limit_results(self, results: List[SearchResult], limit: Optional[int] = None) -> List[SearchResult]:
        """Limit the number of results."""
        n = limit or self.max_results
        return results[:n]

    async def window_links(self, page_url: str) -> List[SearchResult]:
        """Read result links from one visible window. Empty when the check is still up."""
        if not self.use_window:
            return []
        try:
            from ..browser_window import open_window
        except ImportError:
            from browser_window import open_window
        from Kerniq.tools.site_filter import denied_reason

        page = await open_window(page_url, delay=self.window_delay, challenge_wait=self.challenge_wait)
        if page.error or page.challenged:
            return []
        found: List[SearchResult] = []
        for row in page.links:
            href = str(row.get("href") or "")
            title = self._clean_text(str(row.get("text") or ""))
            if len(title) < 2 or denied_reason(href):
                continue
            found.append(SearchResult(title=title, url=href, source_engine=f"{self.engine_name}/window"))
        return found
