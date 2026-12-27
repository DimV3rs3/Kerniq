"""Парсер форума ixbt.com (раздел видеокарты).

ixbt.com — старейший российский hardware-форум. Здесь много честных продавцов б/у комплектующих.
Используем site:поиск через SearXNG и парсим результаты поиска.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class IxbtResult:
    """Результат поиска на ixbt."""
    def __init__(self, title: str, url: str, snippet: str = "", author: str = "", date: str = ""):
        self.title = title
        self.url = url
        self.snippet = snippet
        self.author = author
        self.date = date

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "author": self.author,
            "date": self.date,
            "source": "ixbt.com forum",
        }


class IxbtForumParser:
    """Парсит результаты поиска на форуме ixbt."""

    def __init__(self):
        self.ixbt_url_pattern = re.compile(r"https?://forum\.ixbt\.com/[^\s\"]+")
        self.price_pattern = re.compile(r"([\d\s]+)\s*₽|([\d\s]+)\s*[Tt]ыс\.", re.UNICODE)

    async def search_via_engine(self, query: str, **kwargs: Any) -> List[IxbtResult]:
        """Искать на ixbt через поисковые движки."""
        import httpx

        results: List[IxbtResult] = []
        errors = []

        search_queries = [
            f"site:forum.ixbt.com {query}",
            f'"{query}" site:forum.ixbt.com',
            f"{query} forum.ixbt.com",
        ]

        engines = [
            "https://search.sapti.me/search?q={q}&format=json&engines=yandex,google",
            "https://searx.be/search?q={q}&format=json&engines=google,yandex",
        ]

        for search_query in search_queries:
            if not results and len(errors) < 6:
                for engine_url_template in engines:
                    url = engine_url_template.format(q=search_query.replace(" ", "+"))
                    headers = {
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
                        "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
                        "Accept": "application/json",
                    }

                    try:
                        async with httpx.AsyncClient(
                            timeout=25,
                            follow_redirects=True,
                        ) as client:
                            resp = await client.get(url, headers=headers)
                            resp.raise_for_status()
                            data = resp.json()

                            for item in data.get("results", []):
                                result_url = item.get("url", "")
                                if "ixbt.com" in result_url and not any(r.url == result_url for r in results):
                                    title = self._clean(item.get("title", ""))
                                    snippet = self._clean(item.get("content", ""))

                                    # Извлекаем автора и дату из сниппета (если есть)
                                    author_match = re.search(r"от\s+(.+?)\s+в", snippet)
                                    date_match = re.search(r"\d{1,2}[./-]\d{1,2}[./-]\d{4}", snippet)

                                    results.append(IxbtResult(
                                        title=title,
                                        url=result_url,
                                        snippet=snippet[:500],
                                        author=author_match.group(1).strip() if author_match else "",
                                        date=date_match.group(0) if date_match else "",
                                    ))

                            if results:
                                logger.info("ixbt found via search engine: %d results", len(results))
                    except Exception as e:
                        errors.append(f"engine {url}: {e}")

        return results

    def _clean(self, text: str) -> str:
        import re
        text = re.sub(r"<[^>]+>", "", text)
        text = text.replace("&nbsp;", " ")
        text = re.sub(r"\s+", " ", text).strip()
        return text
