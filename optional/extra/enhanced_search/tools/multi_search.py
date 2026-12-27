"""Инструмент multi_search — параллельный поиск через все доступные движки.

Агрегирует результаты из SearXNG, Brave, Yandex и DuckDuckGo, убирает дубликаты,
сортирует по релевантности (приоритет: совпадение в заголовке > в сниппете).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List
from html.parser import HTMLParser

from Kerniq.interfaces.tools import Tool, ToolResult

logger = logging.getLogger(__name__)


class MultiSearchTool(Tool):
    """Параллельный поиск через все поисковые движки."""

    def __init__(self, plugin=None):
        self.plugin = plugin
        self.cfg_collapsible = True

    @property
    def category(self) -> str:
        return "web"

    @property
    def pack_id(self) -> str:
        return "enhanced_search"

    @property
    def ui_icon(self) -> str:
        return "🔎"

    @property
    def collapsible(self) -> bool:
        return True

    @property
    def display_phrase(self) -> str:
        return "multi-searches"

    @property
    def tool_id(self) -> str:
        return "enhanced_search.multi_search"

    @property
    def name(self) -> str:
        return "multi_search"

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Параллельный поиск через все доступные движки (SearXNG, Brave, Yandex, DuckDuckGo). "
            "Агрегирует результаты, убирает дубликаты. Позволяет настроить какие движки использовать, "
            "кастомный User-Agent и другие параметры обхода блокировок."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Поисковый запрос"},
                "engines": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["searxng", "brave", "yandex", "ddg"]},
                    "default": ["all"],
                    "description": "Какие движки использовать. 'all' = все.",
                },
                "max_results": {
                    "type": "integer",
                    "default": 15,
                    "minimum": 3,
                    "maximum": 50,
                    "description": "Максимальное количество результатов на один движок.",
                },
                "user_agent": {"type": "string", "description": "Кастомный User-Agent (пусто = авто-ротация)"},
                "timeout": {
                    "type": "integer",
                    "default": 25,
                    "minimum": 1,
                    "maximum": 120,
                    "description": "Таймаут запроса в секундах.",
                },
            },
            "required": ["query"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = arguments.get("tool_call_id", "unknown")
        query = (arguments.get("query") or "").strip()
        
        if not query:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable="Пустой поисковый запрос.",
                error="VALIDATION",
            )

        # Определяем движки
        engines_arg = arguments.get("engines") or ["all"]
        if "all" in engines_arg:
            engine_names = ["searxng", "brave", "yandex", "ddg"]
        else:
            engine_names = [e for e in engines_arg if e in ("searxng", "brave", "yandex", "ddg")]

        max_results = int(arguments.get("max_results") or self._setting("default_max_results", 15))
        user_agent = arguments.get("user_agent") or self._setting("custom_user_agent", "")
        timeout = float(arguments.get("timeout") or self._setting("request_timeout", 25))
        use_window = bool(self._setting("use_browser_window", True))
        delay = float(self._setting("browser_delay", 2.0))
        challenge = float(self._setting("challenge_wait", 40.0))

        try:
            import os
            import sys

            plugin_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            if plugin_root not in sys.path:
                sys.path.insert(0, plugin_root)
            from engines.searxng import SearXNGEngine
            from engines.brave import BraveEngine
            from engines.yandex import YandexEngine
            from engines.ddg_fallback import DDGFallbackEngine
        except ImportError as e:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable=f"Ошибка импорта движков: {e}",
                error="DEPENDENCY",
            )

        # Создаём движки и запускаем параллельно
        engines_map = {
            "searxng": SearXNGEngine(enabled=bool(self._setting("enable_searxng", True)), max_results=max_results, timeout=timeout, user_agent=user_agent or None, use_window=use_window, window_delay=delay, challenge_wait=challenge),
            "brave": BraveEngine(enabled=bool(self._setting("enable_brave", True)), max_results=max_results, timeout=timeout, user_agent=user_agent or None, use_window=use_window, window_delay=delay, challenge_wait=challenge),
            "yandex": YandexEngine(enabled=bool(self._setting("enable_yandex", True)), max_results=max_results, timeout=timeout, user_agent=user_agent or None, use_window=use_window, window_delay=delay, challenge_wait=challenge),
            "ddg": DDGFallbackEngine(enabled=True, max_results=max_results, timeout=timeout, user_agent=user_agent or None, use_window=False, window_delay=delay, challenge_wait=challenge),
        }

        active_engines = [engines_map[e] for e in engine_names if e in engines_map]

        results: Dict[str, Any] = {
            "query": query,
            "results": [],
            "by_engine": {},
            "errors": [],
        }

        # Запускаем все движки параллельно через asyncio.gather
        import asyncio
        tasks = []
        for engine in active_engines:
            tasks.append(self._run_engine(engine, query))

        outcomes = await asyncio.gather(*tasks, return_exceptions=True)

        all_results = {}  # url -> SearchResult (для дедупликации)

        for i, outcome in enumerate(outcomes):
            engine_name = active_engines[i].engine_name
            if isinstance(outcome, Exception):
                results["errors"].append(f"{engine_name}: {str(outcome)}")
                logger.warning("Engine %s failed: %s", engine_name, outcome)
                continue

            for sr in outcome:
                if sr.url not in all_results:
                    all_results[sr.url] = sr
                    results["by_engine"].setdefault(engine_name, []).append(sr.to_dict())

        # Сортируем: совпадения в заголовке выше, чем в сниппете
        query_words = set(query.lower().split())
        def score_result(r):
            title_lower = r.title.lower()
            snippet_lower = r.snippet.lower()
            # Попадания в заголовке приоритетнее
            title_matches = sum(1 for w in query_words if w in title_lower)
            snippet_matches = sum(1 for w in query_words if w in snippet_lower)
            return (title_matches * 2 + snippet_matches, len(r.snippet))

        sorted_results = sorted(all_results.values(), key=score_result, reverse=True)
        from Kerniq.tools.site_filter import denied_reason

        sorted_results = [row for row in sorted_results if row.url and not denied_reason(row.url)][:max_results]
        
        results["results"] = [r.to_dict() for r in sorted_results]
        results["total_unique"] = len(sorted_results)

        # Формируем человекочитаемый вывод
        lines = [f"Поиск: '{query}' через движки: {', '.join(engine_names)}"]
        lines.append(f"Найдено уникальных результатов: {len(sorted_results)}")
        
        for i, r in enumerate(sorted_results, 1):
            engine_tag = f"[{r.source_engine}]" if r.source_engine else ""
            lines.append(f"\n{i}. {engine_tag} {r.title}")
            lines.append(f"   URL: {r.url}")
            if r.snippet:
                snippet_preview = r.snippet[:200] + "..." if len(r.snippet) > 200 else r.snippet
                lines.append(f"   {snippet_preview}")

        return ToolResult(
            tool_call_id=call_id,
            tool_id=self.tool_id,
            status="success",
            output=results,
            human_readable="\n".join(lines),
        )

    async def _run_engine(self, engine: Any, query: str) -> List[Any]:
        """Запустить один движок поиска."""
        return await engine.execute(query)

    def _setting(self, key: str, default: Any) -> Any:
        values = getattr(self.plugin, "_settings", None) or {}
        if key in values and values[key] not in (None, ""):
            return values[key]
        return default
