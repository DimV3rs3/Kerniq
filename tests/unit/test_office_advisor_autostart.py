"""Core plugin-distribution and autostart behaviour.

Plugin-specific tests live inside their own plugins/ folders.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

from Kerniq.plugins.base import PluginContext
from Kerniq.plugins.distribution import inspect_plugin, install_tree
from Kerniq.plugins.manager import PluginManager
from Kerniq.tools.filesystem import FileSystemTools
from Kerniq.tools.registry import ToolRegistry


def _catalog_file(relative: str):
    import pytest
    path = Path(__file__).resolve().parents[2] / relative
    if not path.exists():
        pytest.skip(relative + " is not part of Kerniq. That plugin ships its own tests.")
    return path


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_model_advice_presets_stay_local():
    engine = _load(_catalog_file("catalog/Kerniq-model-advisor/engine.py"), "advisor_engine_test")
    system = {
        "os": "Linux",
        "arch": "x86_64",
        "cpu_count": 8,
        "memory_total_gb": 32,
        "memory_available_gb": 20,
        "vram_total_gb": 8,
        "has_gpu_hint": True,
    }
    balance = engine.advise("balance", system=system)
    performance = engine.advise("performance", system=system, models=["qwen2.5-7b-instruct-q4_k_m", "llama-3.1-70b-q4_k_m"])
    context = engine.advise("context", system=system, model="qwen2.5-7b-instruct-q5_k_m-32k")
    assert balance["local_only"] is True and balance["sent"] is False
    assert balance["recommendation"]["where"] == "vram"
    assert performance["recommendation"]["params_b"] == 7
    assert context["recommendation"]["context"] >= 4096
    parsed = engine.parse_model("mixtral-8x7b-instruct-q4")
    assert parsed["params_b"] == 56
    try:
        engine.advise("fast", system=system)
    except ValueError:
        pass
    else:
        raise AssertionError("unknown preset was accepted")


def test_catalog_plugins_are_offered(tmp_path):
    repo = Path(__file__).resolve().parents[2]
    office = _catalog_file("catalog/Kerniq-office")
    advisor = _catalog_file("catalog/Kerniq-model-advisor")
    assert inspect_plugin(office)["standalone"] is True
    assert inspect_plugin(advisor)["standalone"] is True
    assert install_tree(office, plugins_dir=tmp_path)["ok"] is True
    assert install_tree(advisor, plugins_dir=tmp_path)["ok"] is True

    async def go():
        registry = ToolRegistry()
        manager = PluginManager(lambda: PluginContext(logger=None, config=None, event_bus=None, tool_registry=registry))
        await manager.discover_and_load(tmp_path)
        offered = {spec["function"]["name"] for spec in registry.get_tools_for_model()}
        visible = {
            tool.name for tool in registry.list_tools()
            if tool.name in {"office_inspect", "model_advice"} and getattr(tool, "agent_visible", True)
        }
        assert visible <= offered
        assert {"office_inspect", "office_read", "office_create", "office_edit", "model_advice"} <= {
            tool.name for tool in registry.list_tools()
        }
        await manager.shutdown_all()

    asyncio.run(go())


def test_autostart_writes_only_the_fake_home(tmp_path):
    from Kerniq.devtools.autostart import configure, current

    project = tmp_path / "proj"
    (project / "plugins").mkdir(parents=True)
    (project / "pyproject.toml").write_text("[project]\nname='kerniq'\n", encoding="utf-8")
    cases = (
        ("Windows", "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/Kerniq UI.vbs"),
        ("Darwin", "Library/LaunchAgents/com.kerniq.ui.plist"),
        ("Linux", ".config/autostart/kerniq-ui.desktop"),
    )
    for system, relative in cases:
        home = tmp_path / system
        home.mkdir()
        turned_on = configure(True, project=project, home=home, system=system, invoke=False)
        assert turned_on["ok"] is True
        assert turned_on["enabled"] is True
        assert (home / relative).is_file()
        assert "next time you sign in" in turned_on["message"]
        assert current(project=project, home=home, system=system)["enabled"] is True
        turned_off = configure(False, project=project, home=home, system=system, invoke=False)
        assert turned_off["enabled"] is False
        assert not (home / relative).exists()
        assert current(project=project, home=home, system=system)["enabled"] is False
