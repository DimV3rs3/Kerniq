"""Beta plugin listing, per-chat MCP import, and background jobs.

Plugin tools are already in the main tool list. ``view_plugin_tools`` stays
in the code as a beta helper and is not offered to the model.

MCP tools are not in the list until this chat imports that server. The import
is stored on the chat, not on the process.
"""

from __future__ import annotations

from typing import Any, Dict

from ....interfaces.tools import Tool, ToolResult


def _registry(tool: Tool):
    return getattr(tool, "_registry", None)


def _lines(rows: list[dict], label: str) -> str:
    if not rows:
        return f"No {label}."
    lines = []
    for row in rows:
        name = row.get("id") or row.get("name") or ""
        desc = row.get("description") or ""
        lines.append(f"- {name}: {desc}" if desc else f"- {name}")
    return "\n".join(lines)


class ViewPluginTools(Tool):
    """Beta. Plugin tools are already offered. This only lists them."""

    beta = True

    def __init__(self) -> None:
        self._agent_visible = False
        self._user_hidden = True

    @property
    def tool_id(self) -> str:
        return "view_plugin_tools"

    @property
    def name(self) -> str:
        return "view_plugin_tools"

    @property
    def description(self) -> str:
        return (
            "Beta. Plugin tools are already in the main tool list. "
            "This only lists plugin ids. It does not add or hide tools."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "plugin": {
                    "type": "string",
                    "description": "Plugin id to open. Omit it to list plugins that have tools.",
                }
            },
            "required": [],
        }

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    async def execute(self, arguments: Dict[str, Any], context: Any = None) -> ToolResult:
        del context
        call_id = str((arguments or {}).get("tool_call_id") or "view_plugin_tools")
        registry = _registry(self)
        if registry is None:
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="error", success=False,
                error="Plugin viewer is not bound to a tool registry.",
            )
        plugin = str((arguments or {}).get("plugin") or "").strip()
        if not plugin:
            rows = registry.plugin_catalog()
            text = _lines(rows, "plugins with tools")
            if rows:
                text += "\nPlugin tools are already in the tool list. This view does not add or hide them."
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="success", success=True,
                output={"plugins": rows}, human_readable=text or "No plugins with tools.",
            )
        opened = registry.reveal_plugin(plugin)
        if not opened:
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="error", success=False,
                error=f"No plugin with exposed tools matches {plugin!r}.",
                human_readable=f"No plugin with exposed tools matches {plugin!r}.",
            )
        tools = registry.plugin_tools(opened)
        listed = [{"name": tool.name, "description": " ".join((tool.description or "").split())[:240]} for tool in tools]
        names = ", ".join(item["name"] for item in listed)
        text = (
            f"Plugin {opened} is already in the tool list: {names}. "
            "Call them by name. This beta view does not hide other plugins."
        )
        return ToolResult(
            tool_call_id=call_id, tool_id=self.tool_id, status="success", success=True,
            output={"plugin": opened, "tools": listed}, human_readable=text,
        )


def _chat_meta(context: Any) -> dict:
    meta = getattr(context, "metadata", None)
    return meta if isinstance(meta, dict) else {}


def _imports(context: Any) -> list[str]:
    raw = _chat_meta(context).get("mcp_imports") or []
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen = set()
    for item in raw:
        name = str(item or "").strip()
        key = name.lower()
        if name and key not in seen:
            seen.add(key)
            out.append(name)
    return out


def _store_imports(context: Any, names: list[str]) -> None:
    meta = _chat_meta(context)
    if not meta and context is not None and hasattr(context, "metadata"):
        return
    if isinstance(getattr(context, "metadata", None), dict):
        context.metadata["mcp_imports"] = list(names)
    chat_id = str(meta.get("chat_id") or "")
    if not chat_id:
        return
    try:
        from Kerniq.persistence.chat_log import ChatLog
        from Kerniq.settings.loader import SettingsProvider

        ChatLog(SettingsProvider().config.storage.state_dir).set_mcp_imports(chat_id, names)
    except Exception:
        return


def _bridge(registry):
    return getattr(registry, "mcp_bridge", None)


def _server_rows(registry) -> list[dict]:
    bridge = _bridge(registry)
    if bridge is not None and getattr(bridge, "server_rows", None):
        return list(bridge.server_rows())
    return list(registry.mcp_catalog())


class ViewMcps(Tool):
    @property
    def tool_id(self) -> str:
        return "view_mcps"

    @property
    def name(self) -> str:
        return "view_mcps"

    @property
    def description(self) -> str:
        return (
            "List configured MCP servers. Does not load their tools. "
            "Call import_mcp_tools with the server name to append that server's tools "
            "to this chat only. Another chat does not see them."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    async def execute(self, arguments: Dict[str, Any], context: Any = None) -> ToolResult:
        del arguments
        call_id = "view_mcps"
        registry = _registry(self)
        if registry is None:
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="error", success=False,
                error="MCP viewer is not bound to a tool registry.",
            )
        rows = _server_rows(registry)
        text = _lines(rows, "MCP servers")
        if rows:
            text += "\nCall import_mcp_tools with server set to a name to load that server into this chat."
        else:
            text = "No MCP servers."
        return ToolResult(
            tool_call_id=call_id, tool_id=self.tool_id, status="success", success=True,
            output={"servers": rows}, human_readable=text,
        )


class ImportMcpTools(Tool):
    @property
    def tool_id(self) -> str:
        return "import_mcp_tools"

    @property
    def name(self) -> str:
        return "import_mcp_tools"

    @property
    def description(self) -> str:
        return (
            "Load one MCP server into this chat. Pass server, the name from view_mcps. "
            "Tools are appended at the end of the tool list as mcp.<server>.<tool>. "
            "Tools already imported from other servers stay. "
            "This chat keeps the import. A new or different chat does not see it."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "server": {"type": "string", "description": "MCP server name from view_mcps."},
            },
            "required": ["server"],
        }

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    async def execute(self, arguments: Dict[str, Any], context: Any = None) -> ToolResult:
        call_id = str((arguments or {}).get("tool_call_id") or "import_mcp_tools")
        registry = _registry(self)
        server = str((arguments or {}).get("server") or "").strip()
        if registry is None or not server:
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="error", success=False,
                error="Pass server, the MCP server name.",
            )
        bridge = _bridge(registry)
        if bridge is None or not hasattr(bridge, "refresh_server"):
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="error", success=False,
                error="No MCP bridge is configured.",
            )
        tools, error = await bridge.refresh_server(server)
        if error or not tools:
            registry.replace_mcp_tools(server, [])
            kept = [name for name in _imports(context) if name.lower() != server.lower()]
            _store_imports(context, kept)
            detail = error or f"MCP server {server!r} did not answer."
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="error", success=False,
                error=detail,
                human_readable=(
                    f"{detail} Its tools were removed from this chat. "
                    "Other imported servers were left in place. Call view_mcps, then update_mcps if the list looks stale."
                ),
            )
        registry.replace_mcp_tools(server, tools)
        names = _imports(context)
        if server.lower() not in {item.lower() for item in names}:
            names.append(server)
        _store_imports(context, names)
        listed = [tool.name for tool in tools]
        return ToolResult(
            tool_call_id=call_id, tool_id=self.tool_id, status="success", success=True,
            output={"server": server, "tools": listed},
            human_readable=(
                f"Imported {server} into this chat. Tools, appended after the others: {', '.join(listed)}. "
                "Other imported servers were not removed."
            ),
        )


class UpdateMcps(Tool):
    @property
    def tool_id(self) -> str:
        return "update_mcps"

    @property
    def name(self) -> str:
        return "update_mcps"

    @property
    def description(self) -> str:
        return (
            "Refresh MCP servers and the tools this chat imported. "
            "Call this when an mcp tool says it is unavailable or the server died. "
            "Servers that answer have their tools updated. A server that does not answer "
            "loses its tools. Tools from other servers stay."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    async def execute(self, arguments: Dict[str, Any], context: Any = None) -> ToolResult:
        del arguments
        call_id = "update_mcps"
        registry = _registry(self)
        if registry is None:
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="error", success=False,
                error="MCP viewer is not bound to a tool registry.",
            )
        bridge = _bridge(registry)
        if bridge is not None and hasattr(bridge, "reload_specs"):
            try:
                await bridge.reload_specs()
            except Exception:
                pass
        kept: list[str] = []
        notes: list[str] = []
        for server in _imports(context):
            if bridge is None or not hasattr(bridge, "refresh_server"):
                registry.replace_mcp_tools(server, [])
                notes.append(f"{server}: removed, no bridge")
                continue
            tools, error = await bridge.refresh_server(server)
            if error or not tools:
                registry.replace_mcp_tools(server, [])
                notes.append(f"{server}: not answering, tools removed")
                continue
            registry.replace_mcp_tools(server, tools)
            kept.append(server)
            notes.append(f"{server}: {len(tools)} tools updated")
        _store_imports(context, kept)
        rows = _server_rows(registry)
        text = "Updated MCP tools for this chat.\n" + "\n".join(f"- {line}" for line in notes)
        if rows:
            text += "\nServers:\n" + _lines(rows, "MCP servers")
        return ToolResult(
            tool_call_id=call_id, tool_id=self.tool_id, status="success", success=True,
            output={"imported": kept, "servers": rows},
            human_readable=text or "No MCP servers.",
        )


class BackgroundJobsTool(Tool):
    @property
    def tool_id(self) -> str:
        return "background_jobs"

    @property
    def name(self) -> str:
        return "background_jobs"

    @property
    def description(self) -> str:
        return (
            "List tools that were started with background=true, or read one result. "
            "Pass job to read that job. Pass wait=true to wait until it finishes. "
            "Omit job to list every background job and its status."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "job": {"type": "string", "description": "Job id returned when the tool was started, such as bg1."},
                "wait": {"type": "boolean", "description": "Wait until the job finishes before returning."},
            },
            "required": [],
        }

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    async def execute(self, arguments: Dict[str, Any], context: Any = None) -> ToolResult:
        del context
        call_id = str((arguments or {}).get("tool_call_id") or "background_jobs")
        registry = _registry(self)
        hub = getattr(registry, "background", None) if registry is not None else None
        if hub is None:
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="error", success=False,
                error="Background jobs are not available.",
            )
        job_id = str((arguments or {}).get("job") or "").strip()
        wait = (arguments or {}).get("wait")
        if isinstance(wait, str):
            wait = wait.strip().lower() in {"1", "true", "yes", "on"}
        else:
            wait = bool(wait)
        if not job_id:
            rows = hub.public()
            if not rows:
                text = "No background jobs."
            else:
                text = "\n".join(f"- {row['id']} {row['tool']} {row['status']}" for row in rows)
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="success", success=True,
                output={"jobs": rows}, human_readable=text,
            )
        if job_id not in hub.jobs:
            return ToolResult(
                tool_call_id=call_id, tool_id=self.tool_id, status="error", success=False,
                error=f"No background job {job_id}.",
                human_readable=f"No background job {job_id}.",
            )
        status = hub.jobs[job_id].get("status")
        if wait or status != "running":
            text = await hub.wait(job_id)
        else:
            text = (
                f"{job_id} is still running. "
                f"Call background_jobs with job={job_id} and wait=true when you need the result."
            )
        return ToolResult(
            tool_call_id=call_id, tool_id=self.tool_id, status="success", success=True,
            output={"job": job_id, "status": hub.jobs[job_id].get("status")},
            human_readable=text,
        )
