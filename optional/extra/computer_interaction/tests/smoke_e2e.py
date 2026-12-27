"""End-to-end smoke: load CIE plugin through Kerniq PluginManager and invoke tools.

Run manually:  python plugins/computer_interaction/tests/smoke_e2e.py
Not collected by pytest (no test_ prefix) — it starts the whole plugin stack.
"""
import asyncio
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from Kerniq.tools.registry import ToolRegistry
from Kerniq.plugins.manager import PluginManager
from Kerniq.plugins.base import PluginContext

logging.basicConfig(level=logging.WARNING)

registry = ToolRegistry()


class FakeStorage:
    state_dir = str(ROOT / ".tmp" / "cie_state")


class FakeConfig:
    storage = FakeStorage()


class FakeBus:
    def publish(self, *a, **k):
        pass


ctx = PluginContext(
    logger=logging.getLogger("smoke"),
    config=FakeConfig(),
    event_bus=FakeBus(),
    tool_registry=registry,
)


async def main():
    mgr = PluginManager(context_factory=lambda: ctx)
    await mgr.discover_and_load(ROOT / "plugins")
    status = mgr.get_plugin_status("computer_interaction")
    print("plugin status:", status)
    tools = sorted(t.name for t in registry.list_tools() if t.name.startswith("computer."))
    print("registered tools:", tools)
    assert status is not None and status.value == "available", "plugin failed to load"
    assert len(tools) == 21, f"expected 21 computer.* tools, got {tools}"

    res = await registry.get_tool("computer.get_state").execute({"tool_call_id": "t1"}, ctx)
    print("get_state:", res.success, "|", res.human_readable)
    assert res.success

    res = await registry.get_tool("computer.get_apps").execute(
        {"tool_call_id": "t2", "name_contains": "python"}, ctx
    )
    print("get_apps:", res.success, "|", res.human_readable)
    assert res.success

    res = await registry.get_tool("computer.capture").execute(
        {"tool_call_id": "t3", "format": "bmp"}, ctx
    )
    print("capture:", res.success, "|", res.human_readable)
    assert res.success

    res = await registry.get_tool("computer.session").execute(
        {"tool_call_id": "t4", "op": "create", "goal": "smoke"}, ctx
    )
    print("session create:", res.success, "|", res.human_readable)
    assert res.success
    session_id = res.output["session_id"]

    res = await registry.get_tool("computer.act").execute(
        {
            "tool_call_id": "t5",
            "session_id": session_id,
            "actions": [
                {"type": "clipboard_read"},
                {"type": "mouse_move", "params": {"x": 10, "y": 10}},
                {"type": "close_window", "params": {"title_contains": "___no_such_window___"}},
            ],
        },
        ctx,
    )
    print("act batch:", res.success, "|", res.human_readable)
    for item in res.output or []:
        print("  action:", item["action_type"], "->", item["status"], item.get("error") or "")
    # Security boundary check: close_window is HIGH_RISK and must be denied in assisted mode.
    statuses = {i["action_type"]: i["status"] for i in res.output or []}
    assert statuses.get("close_window") == "denied", "HIGH_RISK action was not denied"
    assert statuses.get("clipboard_read") == "completed"

    res = await registry.get_tool("computer.wait").execute(
        {"tool_call_id": "t6", "condition": {"type": "process", "process_name": "python"}, "timeout": 2}, ctx
    )
    print("wait process:", res.success, "|", res.human_readable)
    assert res.success

    res = await registry.get_tool("computer.get_audit_log").execute({"tool_call_id": "t7", "limit": 5}, ctx)
    print("audit tail:", res.success, "|", res.human_readable)
    assert res.success

    res = await registry.get_tool("computer.get_resource_usage").execute(
        {"tool_call_id": "t12", "pid": os.getpid()}, ctx
    )
    print("resource usage:", res.success, "|", res.human_readable)
    assert res.success and res.output["system"]["total_phys"] > 0

    # UIA semantic checks (stage 2)
    find_t = registry.get_tool("computer.find")
    res = await find_t.execute(
        {"tool_call_id": "t10", "locator": {"control_type": "WindowControl"}, "limit": 5, "depth": 1}, ctx
    )
    print("find windows:", res.success, "|", res.human_readable)
    assert res.success and res.output["count"] >= 1

    inspect_t = registry.get_tool("computer.inspect")
    res = await inspect_t.execute(
        {"tool_call_id": "t11", "scope": {}, "max_depth": 2, "max_elements": 20}, ctx
    )
    print("inspect tree:", res.success, "|", res.human_readable)
    assert res.success

    res = await registry.get_tool("computer.stop").execute({"tool_call_id": "t8", "op": "stop"}, ctx)
    print("stop:", res.success, "|", res.human_readable)
    assert res.success
    res = await registry.get_tool("computer.stop").execute({"tool_call_id": "t9", "op": "reset"}, ctx)
    print("reset:", res.success, "|", res.human_readable)
    assert res.success

    await mgr.shutdown_all()
    print("SMOKE OK")


if __name__ == "__main__":
    asyncio.run(main())