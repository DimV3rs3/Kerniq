"""Core plugin-manager lifecycle. Plugin-specific tests live inside
their own plugins/ folders (web_ui behaviour, git_session rollback, ...)."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import httpx

from Kerniq.plugins.base import PluginContext
from Kerniq.plugins.manager import PluginManager
from Kerniq.tools.registry import ToolRegistry


def _plugins_root() -> Path:
    return Path(__file__).resolve().parents[2] / "optional" / "base"


def test_plugin_register_settings_and_shutdown(tmp_path):
    async def go():
        registry = ToolRegistry()
        pm = PluginManager(
            lambda: PluginContext(logger=None, config=None, event_bus=None, tool_registry=registry)
        )
        await pm.discover_and_load(_plugins_root(), skip_ids=["plugin_web_ui"])
        names = {t.name for t in registry.list_tools()}
        offered = {spec["function"]["name"] for spec in registry.get_tools_for_model()}
        assert "plugin_search" in names
        assert {"plugin_search", "plugin_install", "plugin_update"} <= offered
        for hidden in (
            "plugin_remove",
            "plugin_security_scan",
            "plugin_list_installed",
        ):
            assert hidden not in offered
        assert "benchmark_run" not in names
        shipped = {
            path.name for path in _plugins_root().iterdir()
            if path.is_dir() and (path / "manifest.toml").is_file()
        }
        assert {
            "plugin_manager",
            "web_ui",
            "context_compact",
            "skill_manager",
        } <= shipped

        from Kerniq.plugins.distribution import inspect_plugin, install_tree
        from Kerniq.plugins.extensions import scan_extensions

        repo = Path(__file__).resolve().parents[2]
        bench = repo / "catalog" / "Kerniq-llm-benchmark"
        compact_dir = _plugins_root() / "context_compact"
        assert inspect_plugin(compact_dir)["standalone"] is True
        assert inspect_plugin(compact_dir)["kit"] is False
        assert inspect_plugin(_plugins_root() / "plugin_manager")["standalone"] is True
        assert inspect_plugin(_plugins_root() / "web_ui")["standalone"] is True
        placed = install_tree(compact_dir, plugins_dir=tmp_path, trust=True)
        assert placed["ok"] is True
        assert (tmp_path / "context_compact" / "manifest.toml").is_file()
        from Kerniq.plugins.distribution import remove_plugin

        removed = remove_plugin("plugin_context_compact", confirm=True, plugins_dir=tmp_path)
        assert removed["ok"] is True
        assert not (tmp_path / "context_compact").exists()
        if not bench.is_dir():
            await pm.shutdown_all()
            return names
        assert inspect_plugin(bench)["standalone"] is True
        assert install_tree(bench, plugins_dir=tmp_path)["ok"] is True
        assert (tmp_path / "llm-benchmark" / ".kerniq-origin.json").is_file()
        from Kerniq.plugins.distribution import check_updates
        current = {row["plugin_id"]: row for row in check_updates(tmp_path)}
        assert current["llm-benchmark"]["update"] is False
        bench_manifest = tmp_path / "llm-benchmark" / "manifest.toml"
        bench_manifest.write_text(bench_manifest.read_text(encoding="utf-8").replace('version = "1.1.0"', 'version = "1.0.0"'))
        newer = {row["plugin_id"]: row for row in check_updates(tmp_path)}
        assert newer["llm-benchmark"]["update"] is True
        assert "1.1.0" in newer["llm-benchmark"]["note"]

        compact = pm.plugins["plugin_context_compact"]
        compact.apply_settings({"enabled": False, "keep_last": 3})
        assert compact.cfg_enabled is False
        await pm.shutdown_all()
        assert pm.get_plugin_status("plugin_context_compact").value == "stopped"

        registry2 = ToolRegistry()
        pm2 = PluginManager(
            lambda: PluginContext(logger=None, config=None, event_bus=None, tool_registry=registry2)
        )
        await pm2.discover_and_load(tmp_path)
        names2 = {t.name for t in registry2.list_tools()}
        offered2 = {spec["function"]["name"] for spec in registry2.get_tools_for_model()}
        assert "benchmark_run" in names2
        bench_tool = next(tool for tool in registry2.list_tools() if tool.name == "benchmark_run")
        if getattr(bench_tool, "agent_visible", True):
            assert "benchmark_run" in offered2
        else:
            assert "benchmark_run" not in offered2
        import shutil

        shutil.copytree(_plugins_root() / "web_ui", tmp_path / "web_ui")
        hosts = {(row["host"], row["slot"], row["plugin_id"]) for row in scan_extensions(tmp_path)}
        assert ("plugin_web_ui", "settings", "llm-benchmark") in hosts
        assert ("plugin_web_ui", "panel", "llm-benchmark") in hosts
        await pm2.shutdown_all()
        return names

    names = asyncio.run(go())
    assert "plugin_list_installed" in names
