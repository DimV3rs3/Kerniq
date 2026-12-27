"""Движок поиска через Yandex (HTML-версия).

Yandex — ключевой движок для русскоязычного поиска, особенно для Avito и локальных объявлений.
Использует ротацию User-Agent и кастомные заголовки для обхода простых блокировок.
"""

from __future__ import annotations

import logging
import random
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

from .base import SearchEngine, SearchResult

logger = logging.getLogger(__name__)

YANDEX_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:129.0) Gecko/20100101 Firefox/129.0",
]


class YandexEngine(SearchEngine):
    """Поиск через Яндекс."""

    engine_name = "Yandex"

    def __init__(self, *, enabled: bool = True, **kwargs):
        super().__init__(enabled=enabled, **kwargs)
        self.user_agent = random.choice(YANDEX_USER_AGENTS)
        # Yandex предпочитает русскоязычные заголовки
        self.custom_headers["Accept-Language"] = "ru-RU,ru;q=0.9"

    async def execute(self, query: str, **kwargs: Any) -> List[SearchResult]:
        if not self.enabled:
            logger.warning("Yandex engine is disabled")
            return []

        import httpx

        limit = kwargs.get("limit", self.max_results)
        results: List[SearchResult] = []
        errors = []

        # Попробуем несколько endpoint'ов
        endpoints = [
            "https://yandex.ru/search/?text={query}&lr=213",
        ]

        saw_challenge = False
        for endpoint_template in endpoints:
            if not results and len(errors) < 3:
                url = endpoint_template.format(query=query.replace(" ", "+"))
                headers = self.get_headers()
                # Добавляем заголовок, имитирующий прямой переход на Yandex
                headers["Referer"] = "https://yandex.ru/"

                try:
                    async with httpx.AsyncClient(
                        timeout=self.timeout,
                        follow_redirects=True,
                        limits=httpx.Limits(max_connections=10),
                    ) as client:
                        resp = await client.get(url, headers=headers)
                        resp.raise_for_status()
                        html_text = resp.text

                        if html_text and len(html_text) > 2000 and not _challenge(html_text):
                            results.extend(self._parse_html(html_text))
                            logger.info("Yandex result: %d results", len(results))
                        elif html_text and _challenge(html_text):
                            saw_challenge = True
                            errors.append("challenge")
                except Exception as e:
                    errors.append(f"{endpoint_template}: {e}")
                    logger.debug("Yandex search failed on endpoint: %s", e)

        if not results and errors:
            for err in errors:
                logger.warning("Yandex error: %s", err)

        if not results and saw_challenge and self.use_window:
            opened = await self._from_window(query)
            results.extend(opened)

        return self._limit_results(results, limit)

    async def _from_window(self, query: str) -> List[SearchResult]:
        from Kerniq.tools.site_filter import denied_reason

        from ..browser_window import open_window

        target = "https://yandex.ru/search/?text=" + query.replace(" ", "+") + "&lr=213"
        page = await open_window(target, delay=self.window_delay, challenge_wait=self.challenge_wait)
        if page.error or page.challenged:
            logger.info("Yandex window: %s", page.error or "challenge")
            return []
        found: List[SearchResult] = []
        for row in page.links:
            href = str(row.get("href") or "")
            title = self._clean_text(str(row.get("text") or ""))
            if len(title) < 3 or denied_reason(href):
                continue
            if any(skip in href for skip in ("yandex.", "ya.ru", "yastatic.")):
                continue
            found.append(SearchResult(title=title, url=href, source_engine="Yandex/window"))
        if not found and page.html and not page.challenged:
            found.extend(self._parse_html(page.html))
        return found

    def _parse_html(self, html_text: str) -> List[SearchResult]:
        """Parse Yandex HTML results."""
        results = []

        # Yandex использует разные классы для результатов. Ищем ссылки с заголовками.
        # Основная структура: <a class="Link" href="...">Заголовок</a> + <div class="search-result__text">...</div>
        
        # Паттерн 1: Ссылки в результатах поиска
        link_pattern = re.compile(
            r'<a[^>]*class="[^"]*Link[^"]*"[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>',
            re.DOTALL | re.IGNORECASE
        )

        # Паттерн 2: Текстовый блок под ссылкой (snippet)
        snippet_pattern = re.compile(
            r'<div[^>]*class="[^"]*search-result__text[^"]*"[^>]*>(.*?)</div>',
            re.DOTALL | re.IGNORECASE
        )

        # Паттерн 3: Общий паттерн для ссылок результатов
        general_link_pattern = re.compile(
            r'<a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>',
            re.DOTALL | re.IGNORECASE
        )

        # Ищем заголовки
        for m in link_pattern.finditer(html_text):
            url = m.group(1)
            title_raw = re.sub(r"<[^>]+>", "", m.group(2)).strip()
            if not title_raw or len(title_raw) < 3:
                continue

            # Ищем snippet под ссылкой (обычно в следующем блоке)
            start_pos = m.end()
            snippet_text = ""
            snip_m = snippet_pattern.search(html_text, pos=start_pos)
            if snip_m:
                snippet_text = self._clean_text(snip_m.group(1))

            results.append(SearchResult(
                title=self._clean_text(title_raw),
                url=url,
                snippet=snippet_text[:500],
                source_engine="Yandex/HTML",
            ))

        # Fallback: общий паттерн ссылок
        if not results:
            for m in general_link_pattern.finditer(html_text):
                url = m.group(1)
                title_raw = re.sub(r"<[^>]+>", "", m.group(2)).strip()
                if not title_raw or len(title_raw) < 3:
                    continue
                # Исключаем лишние ссылки (навигация, реклама)
                if any(x in url for x in ["passport.", "auth.", "yandex.ru/maps", "market.yandex"]):
                    continue
                results.append(SearchResult(
                    title=self._clean_text(title_raw),
                    url=url,
                    source_engine="Yandex/HTML",
                ))

        return results[:10]


def _challenge(html: str) -> bool:
    from ..browser_window import looks_blocked

    return looks_blocked(html)
