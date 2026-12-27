"""Plugin tools sit in the main list. MCP tools are appended per chat."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

from Kerniq.core.context import TaskContext
from Kerniq.core.orchestrator import Orchestrator
from Kerniq.interfaces.tools import Tool, ToolResult
from Kerniq.tools.packs.viewers.tools import ImportMcpTools, UpdateMcps, ViewMcps, ViewPluginTools
from Kerniq.tools.registry import ToolRegistry


class _Tool(Tool):
    def __init__(self, name, *, plugin_id="", tool_id="", category="other", background=False):
        self._name = name
        self.plugin_id = plugin_id
        self._tool_id = tool_id or name
        self._category = category
        self._can_background = background
        self.started = False
        self.finished = False

    @property
    def tool_id(self):
        return self._tool_id

    @property
    def name(self):
        return self._name

    @property
    def description(self):
        return self._name

    @property
    def input_schema(self):
        return {"type": "object", "properties": {}}

    @property
    def category(self):
        return self._category

    async def execute(self, arguments, context=None):
        self.started = True
        await asyncio.sleep(0.2)
        self.finished = True
        return ToolResult(
            tool_call_id="x", tool_id=self.tool_id, status="success", success=True,
            human_readable=f"done {self.name}",
        )


def _names(registry, imported=None):
    return {spec["function"]["name"] for spec in registry.get_tools_for_model(imported)}


class _Bridge:
    def __init__(self):
        self.calls = []

    def server_rows(self):
        return [
            {"name": "demo", "description": "up"},
            {"name": "other", "description": "up"},
        ]

    async def refresh_server(self, name):
        self.calls.append(name)
        if name.lower() == "dead":
            return [], "MCP server 'dead' did not answer."
        tool = _Tool(f"mcp.{name}.ping", tool_id=f"mcp_ext_{name}_ping", category=f"mcp:{name}")
        return [tool], ""

    async def reload_specs(self):
        self.calls.append("reload")


def test_plugin_tools_are_offered_and_mcp_is_per_chat():
    registry = ToolRegistry()
    base = _Tool("read_file")
    plugin = _Tool("skill_load", plugin_id="plugin_skill_manager")
    hidden = _Tool("plugin_remove", plugin_id="plugin_plugin_manager")
    hidden._agent_visible = False
    mcp = _Tool("mcp.demo.ping", tool_id="mcp_ext_demo_ping", category="mcp:demo")
    other = _Tool("mcp.other.echo", tool_id="mcp_ext_other_echo", category="mcp:other")
    viewer = ViewPluginTools()
    for tool in (base, plugin, hidden, mcp, other, viewer, ViewMcps(), ImportMcpTools(), UpdateMcps()):
        registry.register_tool(tool)

    offered = _names(registry)
    assert "read_file" in offered
    assert "skill_load" in offered
    assert "view_plugin_tools" not in offered
    assert "view_mcps" in offered
    assert "import_mcp_tools" in offered
    assert "update_mcps" in offered
    assert "plugin_remove" not in offered
    assert "mcp.demo.ping" not in offered
    assert "mcp.other.echo" not in offered

    one = [spec["function"]["name"] for spec in registry.get_tools_for_model(["demo"])]
    assert one[-1] == "mcp.demo.ping"
    assert "mcp.other.echo" not in one
    assert "skill_load" in one
    both = [spec["function"]["name"] for spec in registry.get_tools_for_model(["demo", "other"])]
    assert both[-2:] == ["mcp.demo.ping", "mcp.other.echo"]
    # A different chat does not inherit the first chat's import.
    assert "mcp.demo.ping" not in _names(registry, [])

    registry.replace_mcp_tools("demo", [])
    left = [spec["function"]["name"] for spec in registry.get_tools_for_model(["demo", "other"])]
    assert "mcp.demo.ping" not in left
    assert left[-1] == "mcp.other.echo"


def test_import_keeps_other_servers_and_drops_a_dead_one():
    registry = ToolRegistry()
    bridge = _Bridge()
    registry.mcp_bridge = bridge
    importer = ImportMcpTools()
    updater = UpdateMcps()
    registry.register_tool(importer)
    registry.register_tool(updater)
    ctx = SimpleNamespace(metadata={"chat_id": "", "mcp_imports": []})

    async def go():
        opened = await importer.execute({"server": "demo"}, ctx)
        assert opened.success
        assert ctx.metadata["mcp_imports"] == ["demo"]
        assert "mcp.demo.ping" in _names(registry, ctx.metadata["mcp_imports"])
        again = await importer.execute({"server": "other"}, ctx)
        assert again.success
        assert ctx.metadata["mcp_imports"] == ["demo", "other"]
        assert {"mcp.demo.ping", "mcp.other.ping"} <= _names(registry, ctx.metadata["mcp_imports"])
        dead = await importer.execute({"server": "dead"}, ctx)
        assert dead.success is False
        assert "update_mcps" in dead.human_readable
        assert ctx.metadata["mcp_imports"] == ["demo", "other"]
        assert "mcp.demo.ping" in _names(registry, ctx.metadata["mcp_imports"])
        # The live server stops answering. Only its tools leave the pool.
        bridge.refresh_server = _dead_demo(bridge)
        updated = await updater.execute({}, ctx)
        assert updated.success
        assert ctx.metadata["mcp_imports"] == ["other"]
        names = _names(registry, ctx.metadata["mcp_imports"])
        assert "mcp.demo.ping" not in names
        assert "mcp.other.ping" in names

    asyncio.run(go())


def _dead_demo(bridge):
    async def refresh(name):
        bridge.calls.append("dead:" + name)
        if name.lower() == "demo":
            return [], "MCP server 'demo' did not answer."
        tool = _Tool(f"mcp.{name}.ping", tool_id=f"mcp_ext_{name}_ping", category=f"mcp:{name}")
        return [tool], ""

    return refresh


def test_background_flag_is_offered_only_on_slow_tools():
    registry = ToolRegistry()
    slow = _Tool("run_command", background=True)
    fast = _Tool("read_file")
    registry.register_tool(slow)
    registry.register_tool(fast)
    specs = {spec["function"]["name"]: spec for spec in registry.get_tools_for_model()}
    assert "background" in specs["run_command"]["function"]["parameters"]["properties"]
    assert "background" not in (specs["read_file"]["function"]["parameters"].get("properties") or {})


def test_background_call_returns_before_the_tool_finishes():
    registry = ToolRegistry()
    slow = _Tool("run_command", background=True)
    registry.register_tool(slow)
    orch = Orchestrator(provider=None, tool_registry=registry)
    context = TaskContext(task_id=uuid4(), session_id=uuid4(), goal="install and read")
    call = SimpleNamespace(id="c1", name="run_command", arguments={"background": True, "command": "pip install x"})

    async def go():
        orch._start_background(call, slow, context, {"command": "pip install x"})
        assert context.messages[-1].tool_call_id == "c1"
        assert "bg1" in context.messages[-1].content
        assert slow.started or not slow.finished
        await asyncio.sleep(0.05)
        assert not slow.finished
        text = await registry.background.wait("bg1")
        assert "done run_command" in text
        assert slow.finished

    asyncio.run(go())
