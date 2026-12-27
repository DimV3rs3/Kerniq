"""Парсер Drom.ru (раздел автозапчастей/комплектующих).

Drom — крупная площадка для покупок-продаж. Ищем через site:поиск и парсим результаты.
Поддерживает поиск по городам, что важно для локальных объявлений.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class DromResult:
    """Результат поиска на Drom."""
    def __init__(self, title: str, url: str, price: str = "", location: str = "", snippet: str = ""):
        self.title = title
        self.url = url
        self.price = price
        self.location = location
        self.snippet = snippet

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "price": self.price,
            "location": self.location,
            "snippet": self.snippet,
            "source": "Drom.ru",
        }


class DromParser:
    """Парсит результаты поиска на Drom."""

    def __init__(self):
        self.drom_url_pattern = re.compile(r"https?://www\.drom\.ru/[^\s\"]+")
        self.price_pattern = re.compile(r"([\d\s]+)\s*₽|([\d\s]+)\s*[Tt]ыс\.", re.UNICODE)

    async def search_via_engine(self, query: str, **kwargs: Any) -> List[DromResult]:
        """Искать на Drom через поисковые движки."""
        import httpx

        results: List[DromResult] = []
        errors = []

        # Поиск по городам — Брянск, Москва и др.
        cities = ["Брянск", "Москва", "Курск", "Орёл", "Тверь"]
        
        search_queries = [
            f"site:drom.ru {query}",
            f'"{query}" site:drom.ru',
        ]

        for city in cities:
            search_queries.append(f"site:drom.ru/brands-and-models/ *{query}* {city}")

        engines = [
            "https://search.sapti.me/search?q={q}&format=json&engines=yandex,google",
            "https://searx.be/search?q={q}&format=json&engines=google,yandex,bing",
        ]

        for search_query in search_queries:
            if not results and len(errors) < 12:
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
                                if "drom.ru" in result_url and not any(r.url == result_url for r in results):
                                    title = self._clean(item.get("title", ""))
                                    snippet = self._clean(item.get("content", ""))

                                    price = self._extract_price(snippet)
                                    
                                    # Drom URL обычно содержит город: /Bryansk/...
                                    city_pattern = re.compile(r"drom\.ru/([^/]+)", re.IGNORECASE)
                                    cm = city_pattern.search(result_url)
                                    location = cm.group(1).title() if cm else ""

                                    results.append(DromResult(
                                        title=title,
                                        url=result_url,
                                        price=price,
                                        location=location,
                                        snippet=snippet[:500],
                                    ))

                            if results:
                                logger.info("Drom found via search engine: %d results", len(results))
                    except Exception as e:
                        errors.append(f"engine {url}: {e}")

        return results

    def _extract_price(self, text: str) -> str:
        """Извлечь цену из текста."""
        m = self.price_pattern.search(text)
        if m:
            val = m.group(1) or m.group(2)
            return val.strip() + "₽" if val else ""
        return ""

    def _clean(self, text: str) -> str:
        import re
        text = re.sub(r"<[^>]+>", "", text)
        text = text.replace("&nbsp;", " ")
        text = re.sub(r"\s+", " ", text).strip()
        return text
