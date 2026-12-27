"""deep_fetch — one normal request, then a visible browser window if a wall answers."""

from __future__ import annotations

import json
import logging
from typing import Any

from Kerniq.interfaces.tools import Tool, ToolResult

logger = logging.getLogger(__name__)

_HEADER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate",
}


class DeepFetchTool(Tool):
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
        return "🔗"

    @property
    def collapsible(self) -> bool:
        return True

    @property
    def display_phrase(self) -> str:
        return "deep-fetches"

    @property
    def tool_id(self) -> str:
        return "enhanced_search.deep_fetch"

    @property
    def name(self) -> str:
        return "deep_fetch"

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Read a page. Tries one normal request. If a bot wall, a 403, or a 429 answers, "
            "opens a visible browser window (not headless), waits, and reads the page after "
            "a person can pass the check."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "URL to fetch"},
                "max_bytes": {
                    "type": "integer",
                    "default": 100000,
                    "minimum": 1000,
                    "maximum": 5000000,
                    "description": "Maximum cleaned text length.",
                },
                "user_agent": {"type": "string", "description": "Custom User-Agent. Empty uses a normal browser."},
                "custom_headers": {"type": "string", "description": "JSON object of extra headers."},
                "retry_count": {
                    "type": "integer",
                    "default": 1,
                    "minimum": 1,
                    "maximum": 4,
                    "description": "HTTP tries, with a pause between them, before the visible window.",
                },
            },
            "required": ["url"],
        }

    async def execute(self, arguments: dict[str, Any], context: Any) -> ToolResult:
        from Kerniq.tools.packs.web.tools import clean_html, denied_public_url
        from site_lookup import browser_prefs

        call_id = arguments.get("tool_call_id", "unknown")
        url = (arguments.get("url") or "").strip()
        if not url:
            return self._fail(call_id, "Empty URL.", "VALIDATION")
        if not (url.startswith("http://") or url.startswith("https://")):
            return self._fail(call_id, "Only http(s) URLs are allowed.", "VALIDATION")
        blocked = denied_public_url(url)
        if blocked:
            return self._fail(call_id, blocked, "VALIDATION")

        prefs = browser_prefs(self.plugin)
        limit = max(1000, int(arguments.get("max_bytes") or 100_000))
        headers = dict(_HEADER)
        custom_agent = (arguments.get("user_agent") or "").strip()
        if custom_agent:
            headers["User-Agent"] = custom_agent
        extra = arguments.get("custom_headers") or ""
        if extra:
            try:
                parsed = json.loads(extra)
            except json.JSONDecodeError:
                parsed = {}
            if isinstance(parsed, dict):
                headers.update({str(key): str(value) for key, value in parsed.items()})
        tries = max(1, min(int(arguments.get("retry_count") or 1), 4))
        html_text = ""
        final_url = url
        status_code = 0
        last_error = ""
        try:
            import httpx
            from browser_window import looks_blocked, pause_seconds
            import asyncio

            async def _reject(request):
                reason = denied_public_url(str(request.url))
                if reason:
                    raise PermissionError(reason)

            for attempt in range(tries):
                if attempt:
                    await asyncio.sleep(pause_seconds(min(prefs["delay"], 3.0)))
                try:
                    async with httpx.AsyncClient(
                        timeout=25,
                        follow_redirects=True,
                        event_hooks={"request": [_reject]},
                    ) as client:
                        response = await client.get(url, headers=headers)
                        final_url = str(response.url)
                        status_code = int(response.status_code)
                        html_text = response.text or ""
                        if status_code == 404:
                            return self._fail(call_id, "HTTP 404", "NETWORK")
                        if status_code in {403, 429, 503} or looks_blocked(html_text):
                            last_error = f"HTTP {status_code}"
                            html_text = ""
                            continue
                        response.raise_for_status()
                        last_error = ""
                        break
                except PermissionError as exc:
                    return self._fail(call_id, str(exc), "VALIDATION")
                except Exception as exc:
                    last_error = str(exc)
                    html_text = ""
        except ImportError as exc:
            return self._fail(call_id, f"Dependency import error: {exc}", "DEPENDENCY")

        if html_text:
            return self._page(call_id, url, final_url, html_text, limit, status_code, "http")

        if not prefs["use_window"]:
            return self._fail(call_id, last_error or "The page did not return text.", "NETWORK")
        from browser_window import open_window

        page = await open_window(url, delay=prefs["delay"], challenge_wait=prefs["challenge_wait"])
        if page.error:
            return self._fail(call_id, page.error, "NETWORK")
        landed = page.final_url or url
        blocked = denied_public_url(landed)
        if blocked:
            return self._fail(call_id, blocked, "VALIDATION")
        body = page.html or page.text
        if page.challenged and len((page.text or "").strip()) < 80:
            return self._fail(
                call_id,
                "The visible window still shows a browser check. It stayed open so the check could be passed, then closed when the wait ended.",
                "NETWORK",
            )
        if not body:
            return self._fail(call_id, last_error or "The visible window had no page text.", "NETWORK")
        return self._page(call_id, url, landed, body, limit, status_code, "window")

    def _page(self, call_id, url, final_url, body, limit, status_code, via) -> ToolResult:
        from Kerniq.tools.packs.web.tools import clean_html

        text, _images = clean_html(body, strip_ads=True, page_url=final_url)
        if len(text) > limit:
            text = text[:limit]
        note = "Visible browser window." if via == "window" else "Direct request."
        return ToolResult(
            tool_call_id=call_id,
            tool_id=self.tool_id,
            status="success",
            output={
                "url": url,
                "final_url": final_url,
                "status_code": status_code,
                "text": text,
                "via": via,
            },
            human_readable=f"{note}\nFetched {final_url}\n\n{text[:3000]}",
        )

    def _fail(self, call_id: str, message: str, code: str) -> ToolResult:
        return ToolResult(
            tool_call_id=call_id,
            tool_id=self.tool_id,
            status="error",
            output=None,
            human_readable=message,
            error=code,
        )
