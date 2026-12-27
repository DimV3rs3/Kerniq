"""Enhanced Search plugin tests — the plugin's own test folder.

The Kerniq core repo keeps only its own tests; every plugin ships its tests
next to its code.
"""

from __future__ import annotations

import asyncio
import sys
import tomllib
from pathlib import Path

from Kerniq.plugins.base import PluginContext
from Kerniq.plugins.manager import PluginManager
from Kerniq.tools.registry import ToolRegistry

PLUGIN_DIR = Path(__file__).resolve().parents[1]
PLUGINS_ROOT = PLUGIN_DIR.parent


def _manifest() -> dict:
    return tomllib.loads((PLUGIN_DIR / "manifest.toml").read_text(encoding="utf-8"))


def test_manifest_is_readable():
    data = _manifest()
    assert data.get("plugin_id")
    assert data.get("name")
    assert data.get("version")


def test_plugin_discovers_and_loads():
    plugin_id = _manifest()["plugin_id"]
    registry = ToolRegistry()
    manager = PluginManager(
        lambda: PluginContext(logger=None, config=None, event_bus=None, tool_registry=registry)
    )

    async def go():
        await manager.discover_and_load(PLUGINS_ROOT)
        from Kerniq.plugins.manager import PluginStatus
        assert plugin_id in manager.plugins, manager.errors
        assert manager.statuses.get(plugin_id) == PluginStatus.AVAILABLE
        await manager.shutdown_all()

    asyncio.run(go())


def test_tools_construct_and_window_settings_exist():
    sys.path.insert(0, str(PLUGIN_DIR))
    from main import PluginImpl

    plugin = PluginImpl()
    assert plugin.manifest.plugin_id == "enhanced_search"
    assert plugin.manifest.version == "0.1.3"
    keys = {field.key for field in plugin.settings_schema().fields}
    assert {"use_browser_window", "browser_delay", "challenge_wait"} <= keys

    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "kerniq_enhanced_search_tools_under_test",
        PLUGIN_DIR / "tools" / "__init__.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tools = module.create_tools(plugin)
    assert {tool.name for tool in tools} == {
        "multi_search",
        "deep_fetch",
        "avito_search",
        "ixbt_search",
        "drom_search",
    }


def test_yandex_parser_reads_a_result_link():
    sys.path.insert(0, str(PLUGIN_DIR))
    from engines.yandex import YandexEngine

    html = (
        '<a class="Link" href="https://shop.example/item">Video card</a>'
        '<div class="search-result__text">cheap card</div>'
    )
    rows = YandexEngine(use_window=False)._parse_html(html)
    assert rows[0].url == "https://shop.example/item"
    assert "Video" in rows[0].title
    assert "cheap" in rows[0].snippet


def test_site_search_does_not_open_a_window_when_a_hit_exists(monkeypatch):
    sys.path.insert(0, str(PLUGIN_DIR))
    import browser_window
    import site_lookup
    from engines.base import SearchResult
    import engines.ddg_fallback as ddg

    class Hit:
        def __init__(self, **kwargs):
            pass

        async def execute(self, query):
            return [SearchResult(title="Card", url="https://www.avito.ru/item/1", snippet="ok", source_engine="DDG")]

    def boom(*args, **kwargs):
        raise AssertionError("window should stay closed")

    monkeypatch.setattr(ddg, "DDGFallbackEngine", Hit)
    monkeypatch.setattr(browser_window, "open_window", boom)
    rows, error = asyncio.run(site_lookup.collect_links(
        query="card",
        hosts=("avito.ru",),
        page_url="https://www.avito.ru/all?q=card",
        limit=5,
        use_window=True,
        delay=0.4,
        challenge_wait=5,
    ))
    assert error == ""
    assert rows[0]["url"] == "https://www.avito.ru/item/1"


def test_empty_search_opens_one_visible_window(monkeypatch):
    sys.path.insert(0, str(PLUGIN_DIR))
    import browser_window
    import site_lookup
    import engines.ddg_fallback as ddg

    class Empty:
        def __init__(self, **kwargs):
            pass

        async def execute(self, query):
            return []

    calls = []

    async def fake_window(url, delay=0, challenge_wait=0):
        calls.append(url)
        return browser_window.WindowPage(
            url=url,
            links=[{"href": "https://auto.drom.ru/sale/1", "text": "Sale"}],
        )

    monkeypatch.setattr(ddg, "DDGFallbackEngine", Empty)
    monkeypatch.setattr(browser_window, "open_window", fake_window)
    rows, error = asyncio.run(site_lookup.collect_links(
        query="camry",
        hosts=("drom.ru",),
        page_url="https://www.drom.ru/search/?q=camry",
        limit=5,
        use_window=True,
        delay=0.4,
        challenge_wait=5,
    ))
    assert error == ""
    assert calls == ["https://www.drom.ru/search/?q=camry"]
    assert rows[0]["source_engine"] == "window"


def test_blocked_address_is_not_returned(monkeypatch):
    sys.path.insert(0, str(PLUGIN_DIR))
    import site_lookup
    from engines.base import SearchResult
    import engines.ddg_fallback as ddg

    class Mixed:
        def __init__(self, **kwargs):
            pass

        async def execute(self, query):
            return [
                SearchResult(title="Bad", url="https://bad.example/x", source_engine="DDG"),
                SearchResult(title="Good", url="https://www.avito.ru/item/2", source_engine="DDG"),
            ]

    monkeypatch.setattr(ddg, "DDGFallbackEngine", Mixed)
    monkeypatch.setattr(
        "Kerniq.tools.site_filter.denied_reason",
        lambda url, policy=None: "blocked" if "bad.example" in url else "",
    )
    rows, _error = asyncio.run(site_lookup.collect_links(
        query="card",
        hosts=("avito.ru", "bad.example"),
        page_url="https://www.avito.ru/all?q=card",
        limit=5,
        use_window=False,
        delay=0.4,
        challenge_wait=5,
    ))
    assert [row["url"] for row in rows] == ["https://www.avito.ru/item/2"]


def test_deep_fetch_refuses_a_filtered_host(monkeypatch):
    sys.path.insert(0, str(PLUGIN_DIR))
    from Kerniq.tools.site_filter import SitePolicy
    import browser_window
    import importlib.util

    def _load(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    module = _load("enhanced_deep_fetch_under_test", PLUGIN_DIR / "tools" / "deep_fetch.py")

    def boom(*args, **kwargs):
        raise AssertionError("window should stay closed")

    monkeypatch.setattr(browser_window, "open_window", boom)
    monkeypatch.setattr(
        "Kerniq.tools.site_filter.load_site_policy",
        lambda: SitePolicy(enabled=True, mode="deny", rules=("example.com",)),
    )
    result = asyncio.run(module.DeepFetchTool(object()).execute(
        {"url": "https://www.example.com/item", "tool_call_id": "1"},
        None,
    ))
    assert result.status == "error"
    assert "example.com" in result.human_readable


def test_deep_fetch_uses_the_window_after_a_block(monkeypatch):
    sys.path.insert(0, str(PLUGIN_DIR))
    import httpx
    import browser_window
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "enhanced_deep_fetch_window_under_test",
        PLUGIN_DIR / "tools" / "deep_fetch.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class Response:
        status_code = 403
        text = "Just a moment"
        url = "https://shop.example/item"

        def raise_for_status(self):
            return None

    class Client:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, headers=None):
            return Response()

    async def fake_window(url, delay=0, challenge_wait=0):
        return browser_window.WindowPage(
            url=url,
            final_url=url,
            html="<article><p>Real listing text</p></article>",
            text="Real listing text",
        )

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr(browser_window, "open_window", fake_window)
    result = asyncio.run(module.DeepFetchTool(object()).execute(
        {"url": "https://shop.example/item", "tool_call_id": "2", "retry_count": 1},
        None,
    ))
    assert result.status == "success"
    assert result.output["via"] == "window"
    assert "Real listing" in result.output["text"]
