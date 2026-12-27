"""drom_search — one site search, then a visible window if nothing came back."""

from __future__ import annotations

from typing import Any

from Kerniq.interfaces.tools import Tool, ToolResult


class DromSearchTool(Tool):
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
        return "🚗"

    @property
    def collapsible(self) -> bool:
        return True

    @property
    def display_phrase(self) -> str:
        return "drom-searches"

    @property
    def tool_id(self) -> str:
        return "enhanced_search.drom_search"

    @property
    def name(self) -> str:
        return "drom_search"

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Search Drom.ru. Uses one web search for site:drom.ru. If that is empty, "
            "opens a visible browser window (not headless) and waits so a check can be passed."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "max_results": {"type": "integer", "default": 10},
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
        limit = max(1, min(int(arguments.get("max_results") or 10), 20))
        prefs = browser_prefs(self.plugin)
        rows, error = await collect_links(
            query=query,
            hosts=("drom.ru",),
            page_url=page_url("https://www.drom.ru/search/?q=", query),
            limit=limit,
            use_window=prefs["use_window"],
            delay=prefs["delay"],
            challenge_wait=prefs["challenge_wait"],
        )
        return _listed(self, call_id, query, rows, error)


def _listed(tool, call_id: str, query: str, rows: list, error: str) -> ToolResult:
    lines = [f"Drom: {query}", f"Results: {len(rows)}"]
    for index, row in enumerate(rows, 1):
        lines.append(f"{index}. {row.get('title') or row.get('url')}")
        lines.append(f"   URL: {row.get('url')}")
    if error and not rows:
        lines.append(error)
    return ToolResult(
        tool_call_id=call_id,
        tool_id=tool.tool_id,
        status="success" if rows or not error else "error",
        output={"query": query, "results": rows},
        human_readable="\n".join(lines),
        error="" if rows or not error else "NETWORK",
    )
