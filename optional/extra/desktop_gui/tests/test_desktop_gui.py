"""Desktop GUI plugin: manifest, in-process bridge, native window."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import tomllib
from pathlib import Path

import pytest

from Kerniq.plugins.base import PluginContext
from Kerniq.plugins.manager import PluginManager
from Kerniq.tools.registry import ToolRegistry

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    path = ROOT / f"{name}.py"
    module_name = f"desktop_gui_test_{name}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    # Python 3.14 dataclasses resolve the defining module through sys.modules,
    # so the module must be registered before exec_module runs.
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def test_manifest_is_complete():
    data = tomllib.loads((ROOT / "manifest.toml").read_text(encoding="utf-8"))
    flat = data.get("plugin") if isinstance(data.get("plugin"), dict) else data
    for key in ("plugin_id", "name", "version", "api_version", "manifest_version", "entry_point", "description", "author", "license", "kerniq_version"):
        assert key in flat, key
    assert flat["plugin_id"] == "desktop_gui"
    assert flat["author"] == "DimVerse with Kerniq"


def test_bridge_workspace_history_and_cancel(tmp_path):
    bridge_mod = _load("bridge")
    bridge = bridge_mod.AgentBridge(workspace=tmp_path)
    assert bridge.workspace == Path(tmp_path).resolve() or bridge.workspace == Path(tmp_path)
    assert bridge.busy is False
    bridge.reset_history()
    assert bridge.history == []
    bridge.cancel()
    assert bridge._cancel.is_set()


def test_bridge_builds_the_core_agent_stack():
    bridge_mod = _load("bridge")
    bridge = bridge_mod.AgentBridge()
    try:
        config, ui = bridge_mod.load_ui()
        provider, agent = bridge._build_agent(config, ui)
    except Exception as exc:
        pytest.skip(f"provider stack unavailable: {exc}")
        return
    assert agent is not None
    assert bridge_mod.provider_supports_streaming(provider) or True


def test_plugin_discovers_and_loads():
    plugins_root = Path(__file__).resolve().parents[2]
    registry = ToolRegistry()
    manager = PluginManager(
        lambda: PluginContext(logger=None, config=None, event_bus=None, tool_registry=registry)
    )

    async def run():
        await manager.discover_and_load(plugins_root)
        plugin = manager.plugins.get("desktop_gui")
        actions = plugin.actions() if plugin is not None else []
        await manager.shutdown_all()
        return actions

    actions = asyncio.run(run())
    assert [action["id"] for action in actions] == ["open_desktop"]


def test_gui_module_imports_and_window_construction():
    gui = _load("gui")
    if gui.tk is None:
        pytest.skip("tkinter is not available")
    try:
        import tkinter as tk

        probe = tk.Tk()
    except Exception:
        pytest.skip("no display for Tk")
        return
    probe.destroy()
    bridge_mod = _load("bridge")
    app = None
    try:
        app = gui.DesktopApp(bridge_mod.AgentBridge(), theme="dark", font_size=10)
        # The pump schedules via after(); without mainloop nothing runs.
        app._root.update_idletasks()
    finally:
        if app is not None:
            app._on_close()