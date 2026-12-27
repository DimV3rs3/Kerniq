"""avito_search — site search, then a visible window if the request is blocked."""

from __future__ import annotations

import logging
import re
from typing import Any

from Kerniq.interfaces.tools import Tool, ToolResult

logger = logging.getLogger(__name__)


class AvitoSpecificTool(Tool):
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
        return "🛒"

    @property
    def collapsible(self) -> bool:
        return True

    @property
    def display_phrase(self) -> str:
        return "avito-searches"

    @property
    def tool_id(self) -> str:
        return "enhanced_search.avito_search"

    @property
    def name(self) -> str:
        return "avito_search"

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Search Avito listings. Tries one web search for site:avito.ru. "
            "If that is empty, opens a visible browser window (not headless) on Avito "
            "and waits so a person can pass a browser check."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query (e.g. 'RTX 3060')"},
                "city": {"type": "string", "description": "City words added to the query. Empty searches all of Russia."},
                "max_results": {"type": "integer", "default": 15, "minimum": 1, "maximum": 50},
                "price_min": {"type": "integer", "description": "Minimum price in RUB."},
                "price_max": {"type": "integer", "description": "Maximum price in RUB."},
            },
            "required": ["query"],
        }

    async def execute(self, arguments: dict[str, Any], context: Any) -> ToolResult:
        from site_lookup import browser_prefs, collect_links, page_url

        call_id = arguments.get("tool_call_id", "unknown")
        query = (arguments.get("query") or "").strip()
        if not query:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable="Empty search query.",
                error="VALIDATION",
            )
        city = (arguments.get("city") or "").strip()
        limit = max(1, min(int(arguments.get("max_results") or 15), 50))
        words = f"{query} {city}".strip()
        prefs = browser_prefs(self.plugin)
        rows, error = await collect_links(
            query=words,
            hosts=("avito.ru",),
            page_url=page_url("https://www.avito.ru/all?q=", words),
            limit=limit,
            use_window=prefs["use_window"],
            delay=prefs["delay"],
            challenge_wait=prefs["challenge_wait"],
        )
        price_min = arguments.get("price_min")
        price_max = arguments.get("price_max")
        kept = []
        for row in rows:
            price = self._extract_price(f"{row.get('title') or ''} {row.get('snippet') or ''}")
            amount = self._amount(price)
            if price_min and amount is not None and amount < int(price_min):
                continue
            if price_max and amount is not None and amount > int(price_max):
                continue
            if price:
                row = dict(row)
                row["price"] = price
            kept.append(row)
        lines = [f"Avito: {query}", f"City: {city or 'all'}", f"Results: {len(kept)}"]
        for index, row in enumerate(kept, 1):
            price = f" [{row['price']}]" if row.get("price") else ""
            lines.append(f"{index}.{price} {row.get('title') or row.get('url')}")
            lines.append(f"   URL: {row.get('url')}")
        if error and not kept:
            lines.append(error)
        return ToolResult(
            tool_call_id=call_id,
            tool_id=self.tool_id,
            status="success" if kept or not error else "error",
            output={"query": query, "city": city, "results": kept},
            human_readable="\n".join(lines),
            error="" if kept or not error else "NETWORK",
        )

    def _extract_price(self, text: str) -> str:
        thousands = re.search(r"([\d\s]+)\s*[Tt]ыс\.", text or "")
        if thousands:
            try:
                return str(int(thousands.group(1).replace(" ", "")) * 1000)
            except ValueError:
                return ""
        match = re.search(r"([\d\s]{2,})\s*₽", text or "")
        if not match:
            return ""
        return match.group(1).replace(" ", "")

    def _amount(self, price: str) -> int | None:
        digits = "".join(ch for ch in price or "" if ch.isdigit())
        if not digits:
            return None
        try:
            return int(digits)
        except ValueError:
            return None
