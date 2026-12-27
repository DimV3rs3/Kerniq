"""Парсер Avito через поисковые системы (обход защиты).

Avito блокирует прямые запросы с ботов. Поэтому мы используем site-поиск:
ищем "site:avito.ru [запрос]" через Yandex/Google/SearXNG и парсим результаты.
"""

from __future__ import annotations

import logging
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class AvitoResult:
    """Результат поиска по Avito."""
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
            "source": "Avito (via site-search)",
        }


class AvitoParser:
    """Парсит результаты поиска по Avito через поисковые системы.

    Методы:
    1. search_via_engine(query) — ищет через SearXNG/Yandex/Google с site:avito.ru
    2. parse_avito_result(html) — парсит страницу объявления Avito (если доступна)
    """

    def __init__(self):
        self.avito_url_pattern = re.compile(r"https?://www\.avito\.ru/[^\s\"]+")
        self.price_pattern = re.compile(r"([\d\s]+)\s*₽|([\d\s]+)\s*[Tt]ыс\.", re.UNICODE)

    async def search_via_engine(self, query: str, **kwargs: Any) -> List[AvitoResult]:
        """Искать объявления Avito через поисковые движки с site:avito.ru."""
        import httpx

        results: List[AvitoResult] = []
        errors = []

        # Поисковые запросы для разных площадок
        search_queries = [
            f"site:avito.ru {query}",
            f'"{query}" site:avito.ru',
            f"{query} avito.ru",
        ]

        engines = [
            "https://search.sapti.me/search?q={q}&format=json&engines=yandex,google",
            "https://searx.be/search?q={q}&format=json&engines=google,yandex,bing",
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
                                if "avito.ru" in result_url and not any(r.url == result_url for r in results):
                                    title = self._clean(item.get("title", ""))
                                    snippet = self._clean(item.get("content", ""))
                                    
                                    # Извлекаем цену из сниппета
                                    price = self._extract_price(snippet)
                                    
                                    # Извлекаем город/локацию из URL или сниппета
                                    location = self._extract_location(result_url, snippet)

                                    results.append(AvitoResult(
                                        title=title,
                                        url=result_url,
                                        price=price,
                                        location=location,
                                        snippet=snippet[:500],
                                    ))
                                    
                            if results:
                                logger.info("Avito found via search engine: %d results", len(results))
                    except Exception as e:
                        errors.append(f"engine {url}: {e}")

        return results

    async def parse_avito_page(self, url: str) -> Optional[Dict[str, Any]]:
        """Попробовать спарсить страницу объявления Avito.

        Внимание: Avito имеет сильную защиту (Cloudflare). Этот метод — fallback.
        """
        import httpx

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
        }

        try:
            async with httpx.AsyncClient(
                timeout=20,
                follow_redirects=True,
            ) as client:
                resp = await client.get(url, headers=headers)
                resp.raise_for_status()
                
                # Проверяем, не Cloudflare-страница ли это
                if "cloudflare" in resp.text.lower():
                    logger.warning("Avito returned Cloudflare challenge for %s", url)
                    return None

                return self._parse_avito_html(resp.text)
        except Exception as e:
            logger.error("Failed to parse Avito page %s: %s", url, e)
            return None

    def _parse_avito_html(self, html_text: str) -> Optional[Dict[str, Any]]:
        """Парсить HTML страницы объявления Avito."""
        result = {
            "price": "",
            "title": "",
            "description": "",
            "seller_name": "",
            "location": "",
            "images": [],
        }

        # Цена
        price_patterns = [
            re.compile(r'<span[^>]*class="[^"]*price[^"]*"[^>]*>(.*?)</span>', re.DOTALL | re.IGNORECASE),
            re.compile(r'price[^>]*>\s*(.+?)\s*</div', re.DOTALL | re.IGNORECASE),
        ]

        for pattern in price_patterns:
            m = pattern.search(html_text)
            if m:
                result["price"] = self._clean(m.group(1))
                break

        # Изображения
        img_pattern = re.compile(r'<img[^>]*src="(https?://[^"]+)"', re.IGNORECASE)
        for m in img_pattern.finditer(html_text):
            src = m.group(1)
            if "avito" in src and len(src) > 50:
                result["images"].append(src)

        return result if any(result.values()) else None

    def _extract_price(self, text: str) -> str:
        """Извлечь цену из текста."""
        m = self.price_pattern.search(text)
        if m:
            val = m.group(1) or m.group(2)
            return val.strip() + "₽" if val else ""
        return ""

    def _extract_location(self, url: str, text: str) -> str:
        """Извлечь локацию из URL Avito."""
        # URL Avito содержит город: avito.ru/Брянск/... или avito.ru/moskva/...
        city_pattern = re.compile(r"avito\.ru/([^/]+)", re.IGNORECASE)
        m = city_pattern.search(url)
        if m:
            return self._clean(m.group(1)).title()

        # Если в URL нет города — ищем в тексте
        location_words = ["Брянск", "Москва", "Санкт-Петербург", "Курск", "Орёл"]
        for word in location_words:
            if word.lower() in text.lower():
                return word
        return ""

    def _clean(self, text: str) -> str:
        """Очистить текст."""
        import re
        text = re.sub(r"<[^>]+>", "", text)
        text = text.replace("&nbsp;", " ")
        text = re.sub(r"\s+", " ", text).strip()
        return text
