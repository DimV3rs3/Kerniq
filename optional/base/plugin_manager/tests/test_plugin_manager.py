"""Plugin Manager plugin initializes itself through Kerniq's plugin manager."""

from __future__ import annotations

import asyncio
from pathlib import Path

from Kerniq.plugins.base import PluginContext
from Kerniq.plugins.manager import PluginManager
from Kerniq.tools.registry import ToolRegistry


def test_plugin_manager_discovers_and_loads():
    plugins_root = Path(__file__).resolve().parents[2]
    registry = ToolRegistry()
    manager = PluginManager(
        lambda: PluginContext(logger=None, config=None, event_bus=None, tool_registry=registry)
    )

    async def run():
        await manager.discover_and_load(plugins_root)
        return manager.plugins.get("plugin_plugin_manager")

    plugin = asyncio.run(run())
    assert plugin is not None
    assert manager.manifests["plugin_plugin_manager"].plugin_id == "plugin_plugin_manager"
    assert manager.manifests["plugin_plugin_manager"].version == "1.0.1"
    assert "tools" in manager.manifests["plugin_plugin_manager"].capabilities
    by_name = {tool.name: tool for tool in registry.list_tools()}
    assert by_name["plugin_search"].agent_visible is True
    assert by_name["plugin_install"].agent_visible is True
    assert by_name["plugin_update"].agent_visible is True
    assert by_name["plugin_remove"].agent_visible is False
    offered = {spec["function"]["name"] for spec in registry.get_tools_for_model()}
    assert {"plugin_search", "plugin_install", "plugin_update"} <= offered
    assert "plugin_remove" not in offered


def test_plugin_update_reports_until_apply_is_set(monkeypatch):
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "main.py"
    spec = importlib.util.spec_from_file_location("plugin_manager_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    UpdatePluginsTool = module.UpdatePluginsTool

    monkeypatch.setattr(
        "Kerniq.plugins.distribution.check_updates",
        lambda *args, **kwargs: [{
            "plugin_id": "web_ui",
            "name": "Web UI",
            "version": "0.2.0",
            "remote": "0.2.2",
            "update": True,
            "note": "0.2.0 -> 0.2.2",
            "error": "",
            "repo": "DimV3rs3/Kerniq-web-ui",
        }],
    )
    applied = []
    monkeypatch.setattr(
        "Kerniq.devtools.update_check.apply_plugin_release",
        lambda row: applied.append(row) or (True, "installed"),
    )
    tool = UpdatePluginsTool()
    report = asyncio.run(tool.execute({}, None))
    assert applied == []
    assert "0.2.2" in report.human_readable
    done = asyncio.run(tool.execute({"apply": True}, None))
    assert applied and applied[0]["plugin_id"] == "web_ui"
    assert "installed" in done.human_readable
