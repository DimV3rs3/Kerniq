from typing import Dict, List, Optional, Any
from ..interfaces.tools import Tool
from .background import BackgroundHub
import logging

logger = logging.getLogger(__name__)

def _clip(text: str, limit: int = 240) -> str:
    body = " ".join(str(text or "").split())
    if len(body) <= limit:
        return body
    return body[: limit - 1].rstrip() + "…"


def _model_parameters(tool: Tool) -> Dict[str, Any]:
    schema = dict(getattr(tool, "input_schema", None) or {})
    if not getattr(tool, "can_background", False):
        return schema
    props = dict(schema.get("properties") or {})
    props["background"] = {
        "type": "boolean",
        "description": (
            "Run this tool in the background and keep working on other tasks "
            "that do not need its result. Read the result later with background_jobs."
        ),
    }
    schema["properties"] = props
    schema.setdefault("type", "object")
    return schema


class ToolRegistry:
    def __init__(self):
        self._tools_by_id: Dict[str, Tool] = {}
        self._tools_by_name: Dict[str, Tool] = {}
        # MCP imports are per chat, not stored here. Plugin tools stay in the main pool.
        self.revealed_plugins: set[str] = set()
        self.mcp_bridge = None
        self.background = BackgroundHub()

    def register_tool(self, tool: Tool, replace: bool = False):
        existing = self._tools_by_id.get(tool.tool_id)
        if existing is not None or tool.name in self._tools_by_name:
            if not replace:
                if tool.tool_id in self._tools_by_id:
                    raise ValueError(f"Tool with id {tool.tool_id} is already registered")
                raise ValueError(f"Tool with name {tool.name} is already registered")
            old = self._tools_by_id.pop(tool.tool_id, None)
            if old is not None:
                self._tools_by_name.pop(old.name, None)
            self._tools_by_name.pop(tool.name, None)
        try:
            tool._registry = self
        except Exception:
            pass
        self._tools_by_id[tool.tool_id] = tool
        self._tools_by_name[tool.name] = tool
        logger.info(f"Registered tool: {tool.name} (id: {tool.tool_id})")

    def get_tool(self, identifier: str) -> Optional[Tool]:
        # Try to find by name first, then by id
        return self._tools_by_name.get(identifier) or self._tools_by_id.get(identifier)

    def remove_tool(self, identifier: str) -> Optional[Tool]:
        """Remove a tool by name or id. Returns the removed tool, if any."""
        tool = self.get_tool(identifier)
        if tool is None:
            return None
        self._tools_by_id.pop(tool.tool_id, None)
        self._tools_by_name.pop(tool.name, None)
        logger.info("Removed tool: %s (id: %s)", tool.name, tool.tool_id)
        return tool

    def list_tools(self) -> List[Tool]:
        return list(self._tools_by_id.values())

    def agent_tools(self) -> List[Tool]:
        """Tools the operator and MCP may see. The model list is narrower."""
        return [tool for tool in self._tools_by_id.values() if getattr(tool, "agent_visible", True) is not False]

    @staticmethod
    def _plugin_id(tool: Tool) -> str:
        return str(getattr(tool, "plugin_id", "") or "").strip()

    @staticmethod
    def _mcp_server(tool: Tool) -> str:
        tool_id = str(getattr(tool, "tool_id", "") or "")
        if not tool_id.startswith("mcp_ext_"):
            return ""
        category = str(getattr(tool, "category", "") or "")
        if category.startswith("mcp:"):
            return category.split(":", 1)[1].strip()
        name = str(getattr(tool, "name", "") or "")
        if "__" in name:
            return name.split("__", 1)[0].strip()
        return ""

    def _deferred(self, tool: Tool) -> bool:
        """External MCP tools wait for a per-chat import. Plugin tools do not."""
        return bool(self._mcp_server(tool))

    def _plugin_key_matches(self, tool: Tool, name: str) -> bool:
        pid = self._plugin_id(tool)
        if not pid:
            return False
        key = (name or "").strip().lower().replace("-", "_")
        aliases = {
            pid.lower(),
            pid.lower().removeprefix("plugin_"),
        }
        return key in aliases

    def plugin_catalog(self) -> List[Dict[str, Any]]:
        """Installed plugins that expose at least one tool to the agent."""
        grouped: Dict[str, List[Tool]] = {}
        for tool in self.agent_tools():
            pid = self._plugin_id(tool)
            if not pid:
                continue
            grouped.setdefault(pid, []).append(tool)
        rows = []
        for pid, tools in sorted(grouped.items()):
            names = ", ".join(tool.name for tool in tools[:8])
            extra = "" if len(tools) <= 8 else f" (+{len(tools) - 8})"
            rows.append({
                "id": pid,
                "tools": len(tools),
                "description": _clip(f"{len(tools)} tools: {names}{extra}"),
            })
        return rows

    def plugin_tools(self, name: str) -> List[Tool]:
        return [tool for tool in self.agent_tools() if self._plugin_key_matches(tool, name)]

    def reveal_plugin(self, name: str) -> str:
        """Make one plugin's tools part of the model list. Empty if it has none."""
        tools = self.plugin_tools(name)
        if not tools:
            return ""
        pid = self._plugin_id(tools[0])
        self.revealed_plugins.add(pid)
        return pid

    def mcp_catalog(self) -> List[Dict[str, Any]]:
        grouped: Dict[str, List[Tool]] = {}
        for tool in self.agent_tools():
            server = self._mcp_server(tool)
            if not server:
                continue
            grouped.setdefault(server, []).append(tool)
        rows = []
        for server, tools in sorted(grouped.items()):
            names = ", ".join(tool.name for tool in tools[:8])
            extra = "" if len(tools) <= 8 else f" (+{len(tools) - 8})"
            rows.append({
                "name": server,
                "tools": len(tools),
                "description": _clip(f"{len(tools)} tools: {names}{extra}"),
            })
        return rows

    def mcp_tools(self, name: str) -> List[Tool]:
        key = (name or "").strip().lower()
        return [
            tool for tool in self.agent_tools()
            if self._mcp_server(tool).lower() == key
        ]

    def reveal_mcp(self, name: str) -> str:
        """Beta leftover. Imports are per chat and are not stored on the registry."""
        tools = self.mcp_tools(name)
        if not tools:
            return ""
        return self._mcp_server(tools[0])

    def replace_mcp_tools(self, server: str, tools: List[Tool]) -> None:
        """Replace one server's tools. Other servers stay as they are."""
        key = (server or "").strip().lower()
        for tool in list(self.list_tools()):
            if self._mcp_server(tool).lower() == key:
                self.remove_tool(tool.tool_id)
        for tool in tools:
            self.register_tool(tool, replace=True)

    def _spec(self, tool: Tool) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": _model_parameters(tool),
            },
        }

    def get_tools_for_model(self, imported_mcp: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Base tools and plugin tools, then this chat's imported MCP tools at the end.

        Plugin tools are in the main pool. MCP tools are not, until this chat
        imported that server. ``imported_mcp`` is the chat's own list. Another
        chat passes its own list, or none.
        """
        wanted: List[str] = []
        seen = set()
        for name in imported_mcp or []:
            key = str(name or "").strip().lower()
            if key and key not in seen:
                seen.add(key)
                wanted.append(key)
        by_server: Dict[str, List[Tool]] = {}
        head: List[Dict[str, Any]] = []
        for tool in self.agent_tools():
            server = self._mcp_server(tool)
            if server:
                by_server.setdefault(server.lower(), []).append(tool)
                continue
            head.append(self._spec(tool))
        tail: List[Dict[str, Any]] = []
        for key in wanted:
            for tool in by_server.get(key, []):
                tail.append(self._spec(tool))
        return head + tail

    def get_tools_for_plugin(self, plugin_id: str) -> List[Tool]:
        """Return tools belonging to a specific plugin."""
        return self.plugin_tools(plugin_id)

    def get_tools_for_mcp(self, server_name: str) -> List[Tool]:
        """Return tools for one bridged MCP server."""
        return self.mcp_tools(server_name)
