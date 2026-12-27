"""Fast site search, then one visible window if nothing came back."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote


def browser_prefs(plugin) -> dict[str, Any]:
    values = getattr(plugin, "_settings", None) or {}

    def pick(key: str, default: Any) -> Any:
        if key in values and values[key] not in (None, ""):
            return values[key]
        return default

    try:
        delay = float(pick("browser_delay", 2.0))
    except (TypeError, ValueError):
        delay = 2.0
    try:
        wait = float(pick("challenge_wait", 40.0))
    except (TypeError, ValueError):
        wait = 40.0
    flag = pick("use_browser_window", True)
    return {
        "use_window": bool(flag),
        "delay": max(0.4, delay),
        "challenge_wait": max(5.0, wait),
    }


async def collect_links(
    *,
    query: str,
    hosts: tuple[str, ...],
    page_url: str,
    limit: int,
    use_window: bool,
    delay: float,
    challenge_wait: float,
) -> tuple[list[dict[str, str]], str]:
    """One DuckDuckGo site search. A visible window only if that came back empty."""
    from Kerniq.tools.site_filter import denied_reason
    from engines.ddg_fallback import DDGFallbackEngine

    rows: list[dict[str, str]] = []
    error = ""
    engine = DDGFallbackEngine(max_results=max(1, limit), timeout=12, use_window=False)
    try:
        found = await engine.execute(f"site:{hosts[0]} {query}")
    except Exception as exc:
        found = []
        error = str(exc)
    for item in found or []:
        href = str(getattr(item, "url", "") or "")
        if not _on_site(href, hosts) or denied_reason(href):
            continue
        rows.append({
            "title": str(getattr(item, "title", "") or href),
            "url": href,
            "snippet": str(getattr(item, "snippet", "") or ""),
            "source_engine": str(getattr(item, "source_engine", "") or "DDG"),
        })
    if rows or not use_window:
        return rows[:limit], error
    from browser_window import open_window

    page = await open_window(page_url, delay=delay, challenge_wait=challenge_wait)
    if page.error:
        error = page.error
    for link in page.links:
        href = str(link.get("href") or "")
        if not _on_site(href, hosts) or denied_reason(href):
            continue
        title = str(link.get("text") or "").strip() or href
        rows.append({"title": title, "url": href, "snippet": "", "source_engine": "window"})
    if not rows and page.challenged and not page.error:
        error = (
            "The visible window still shows a browser check. "
            "It stayed open so the check could be passed, then closed when the wait ended."
        )
    return rows[:limit], error


def page_url(base: str, query: str) -> str:
    return base + quote(query)


def _on_site(url: str, hosts: tuple[str, ...]) -> bool:
    low = (url or "").lower()
    return any(host in low for host in hosts)
