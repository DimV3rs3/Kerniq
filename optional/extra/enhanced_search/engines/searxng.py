"""Движок поиска через SearXNG (открытые инстансы).

SearXNG — это мета-поисковик, который агрегирует результаты из Google, Bing, DuckDuckGo и других.
Позволяет обходить блокировки конкретных поисковиков, используя разные публичные API.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from .base import SearchEngine, SearchResult

logger = logging.getLogger(__name__)


# Публичные инстансы SearXNG — список для фоллбэка при ошибке
SEARXNG_ENGINES = [
    "https://search.sapti.me",
    "https://searx.be",
    "https://search.bus-hit.me",
    "https://etpb.link",
    "https://search.mdosch.de",
    "https://searx.tiekoetter.com",
    "https://sx.datura.network",
]


class SearXNGEngine(SearchEngine):
    """Поиск через публичные инстансы SearXNG."""

    engine_name = "SearXNG"

    def __init__(self, *, enabled: bool = True, **kwargs):
        super().__init__(enabled=enabled, **kwargs)
        # По умолчанию используем первый доступный инстанс
        self.instance_index = 0

    def get_headers(self) -> Dict[str, str]:
        headers = super().get_headers()
        headers["Referer"] = "https://search.sapti.me/"
        return headers

    async def execute(self, query: str, **kwargs: Any) -> List[SearchResult]:
        if not self.enabled:
            logger.warning("SearXNG engine is disabled")
            return []

        import httpx

        limit = kwargs.get("limit", self.max_results)
        results: List[SearchResult] = []
        errors = []

        # Пробуем разные инстансы по очереди
        for instance in SEARXNG_ENGINES:
            if not results and len(errors) < len(SEARXNG_ENGINES):
                url = f"{instance}/search"
                params = {
                    "q": query,
                    "format": "json",
                    "language": "ru",
                    "engines": "google,bing,duckduckgo,yandex",
                    "categories": "general",
                    "pageno": 1,
                }

                headers = self.get_headers()
                # Меняем Referer для каждого инстанса
                headers["Referer"] = f"{instance}/"

                try:
                    async with httpx.AsyncClient(
                        timeout=min(8.0, float(self.timeout or 8)),
                        follow_redirects=True,
                    ) as client:
                        resp = await client.get(url, params=params, headers=headers)
                        resp.raise_for_status()
                        data = resp.json()

                        if "results" in data and data["results"]:
                            results.extend(self._parse_response(data))
                            logger.info("SearXNG result from %s: %d results", instance, len(results))
                except Exception as e:
                    errors.append(f"{instance}: {e}")
                    logger.debug("SearXNG engine failed on %s: %s", instance, e)

        if not results and errors:
            # Выводим все ошибки в лог для отладки
            for err in errors:
                logger.warning("SearXNG error: %s", err)

        return self._limit_results(results, limit)

    def _parse_response(self, data: Dict[str, Any]) -> List[SearchResult]:
        """Парсить JSON-ответ SearXNG."""
        results = []
        for item in data.get("results", []):
            title = item.get("title", "")
            url = item.get("url", "")
            snippet = self._clean_text(item.get("content", ""))

            if not title or not url:
                continue

            # SearXNG может давать engine-информацию
            engine = item.get("engine", "")
            result = SearchResult(
                title=title,
                url=url,
                snippet=snippet[:500],
                source_engine=f"SearXNG/{engine}" if engine else "SearXNG",
                extra={
                    "engine": engine,
                    "parsed_from": item.get("parsed_url", ""),
                    "score": item.get("score"),
                    "engine_rank": item.get("engine_rank"),
                },
            )
            results.append(result)

        return results
