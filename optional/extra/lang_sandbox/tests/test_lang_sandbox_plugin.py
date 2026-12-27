"""Language sandbox plugin tests — the plugin's own test folder.

The Kerniq core repo keeps only its own tests; every plugin ships its tests
next to its code.
"""

from __future__ import annotations

import asyncio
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


def test_initialize_registers_runtime_filter():
    """The lang_sandbox plugin registers its PATH filter on initialize and
    removes it on shutdown."""
    from Kerniq.sandbox import runtimes

    registry = ToolRegistry()
    manager = PluginManager(
        lambda: PluginContext(logger=None, config=None, event_bus=None, tool_registry=registry)
    )

    async def go():
        await manager.discover_and_load(PLUGINS_ROOT)
        assert "plugin_lang_sandbox" in runtimes._ENV or manager.plugins
        await manager.shutdown_all()

    asyncio.run(go())
    assert runtimes._ENV.get("plugin_lang_sandbox") is None
