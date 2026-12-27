"""SSH Connector plugin tools.

Five tools exposed to the agent:

* ``ssh_exec``         – one command over a fresh connection.
* ``ssh_tunnel_open``  – open a persistent tunnel (no parameters).
* ``ssh_tunnel_list``  – list tunnels and their status.
* ``ssh_tunnel_close`` – close a tunnel by id.
* ``ssh_tunnel_exec``  – run a command inside an existing tunnel.

The model never passes host, port, login or password – everything comes from
the local plugin config.
"""

from __future__ import annotations

from typing import Any, Dict, List

# Kerniq imports
try:
    from Kerniq.interfaces.tools import Tool, ToolResult
except ImportError:  # pragma: no cover – standalone fallback
    class Tool:  # type: ignore
        tool_id = ""
        name = ""
        description = ""
        input_schema: Dict[str, Any] = {}

        async def execute(self, arguments, context):
            raise NotImplementedError

    class ToolResult:  # type: ignore
        def __init__(self, tool_call_id="", tool_id="", status="", success=False,
                     output=None, error=None, human_readable=""):
            self.tool_call_id = tool_call_id
            self.tool_id = tool_id
            self.status = status
            self.success = success
            self.output = output
            self.error = error
            self.human_readable = human_readable


def create_tools(plugin) -> List[Tool]:
    return [
        SSHExecTool(plugin),
        SSHTunnelOpenTool(plugin),
        SSHTunnelListTool(plugin),
        SSHTunnelCloseTool(plugin),
        SSHTunnelExecTool(plugin),
    ]


def _result(tool_id: str, arguments: dict, success: bool,
            output: Any = None, error: str = "", human_readable: str = "") -> ToolResult:
    return ToolResult(
        tool_call_id=arguments.get("tool_call_id", "unknown"),
        tool_id=tool_id,
        status="success" if success else "error",
        success=success,
        output=output,
        error=error or None,
        human_readable=human_readable,
    )


def _with_output(headline: str, output: str) -> str:
    """Human-readable text carrying the command output (MCP shows this field)."""
    text = str(output or "").strip()
    if len(text) > 4000:
        text = text[-4000:]
    return f"{headline}\n{text}" if text else headline


def _timeout(arguments: dict) -> float:
    """Execution timeout on the server in seconds (default 60)."""
    try:
        return float(arguments.get("timeout") or 60)
    except (TypeError, ValueError):
        return 60.0


# --------------------------------------------------------------------------- #
#  ssh_exec – one command, one fresh connection
# --------------------------------------------------------------------------- #

class SSHExecTool(Tool):
    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "ssh_exec"

    @property
    def name(self) -> str:
        return "ssh_exec"

    @property
    def description(self) -> str:
        return (
            "Execute one command on the configured SSH server with a fresh "
            "connection (connect, exec, close). Use ssh_tunnel_exec instead "
            "when a tunnel is already open. Timeout is the execution time on "
            "the server in seconds."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Command to execute on the server."},
                "timeout": {"type": "integer", "description": "Execution timeout in seconds (default 60)."},
            },
            "required": ["command"],
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        command = str(arguments.get("command") or "").strip()
        if not command:
            return _result(self.tool_id, arguments, False,
                           error="command is required")
        try:
            output = self._plugin.exec_once(command, timeout=_timeout(arguments))
        except Exception as exc:
            return _result(self.tool_id, arguments, False, error=str(exc))
        return _result(self.tool_id, arguments, True,
                       output={"stdout": output},
                       human_readable=_with_output(f"Executed: {command}", output))


# --------------------------------------------------------------------------- #
#  ssh_tunnel_open – persistent connection, no parameters
# --------------------------------------------------------------------------- #

class SSHTunnelOpenTool(Tool):
    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "ssh_tunnel_open"

    @property
    def name(self) -> str:
        return "ssh_tunnel_open"

    @property
    def description(self) -> str:
        return (
            "Open a persistent SSH tunnel using the stored connection settings "
            "(no parameters needed). Returns a tunnel_id; send commands with "
            "ssh_tunnel_exec. Close with ssh_tunnel_close."
        )

    @property
    def input_schema(self) -> dict:
        return {"type": "object", "properties": {}, "required": []}

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            tunnel_id = self._plugin.open_tunnel()
        except Exception as exc:
            return _result(self.tool_id, arguments, False, error=str(exc))
        return _result(self.tool_id, arguments, True,
                       output={"tunnel_id": tunnel_id},
                       human_readable=f"Tunnel {tunnel_id} opened")


# --------------------------------------------------------------------------- #
#  ssh_tunnel_list – tunnels and status
# --------------------------------------------------------------------------- #

class SSHTunnelListTool(Tool):
    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "ssh_tunnel_list"

    @property
    def name(self) -> str:
        return "ssh_tunnel_list"

    @property
    def description(self) -> str:
        return (
            "List all SSH tunnels with their id, status, creation time and the "
            "last command executed in each."
        )

    @property
    def input_schema(self) -> dict:
        return {"type": "object", "properties": {}, "required": []}

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            tunnels = self._plugin.list_tunnels()
        except Exception as exc:
            return _result(self.tool_id, arguments, False, error=str(exc))
        return _result(self.tool_id, arguments, True,
                       output={"tunnels": tunnels},
                       human_readable=f"{len(tunnels)} tunnel(s)")


# --------------------------------------------------------------------------- #
#  ssh_tunnel_close – close by id
# --------------------------------------------------------------------------- #

class SSHTunnelCloseTool(Tool):
    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "ssh_tunnel_close"

    @property
    def name(self) -> str:
        return "ssh_tunnel_close"

    @property
    def description(self) -> str:
        return "Close an SSH tunnel by its id (see ssh_tunnel_list)."

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "tunnel_id": {"type": "string", "description": "Tunnel id to close."},
            },
            "required": ["tunnel_id"],
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        tunnel_id = str(arguments.get("tunnel_id") or "").strip()
        if not tunnel_id:
            return _result(self.tool_id, arguments, False, error="tunnel_id is required")
        try:
            closed = self._plugin.close_tunnel(tunnel_id)
        except Exception as exc:
            return _result(self.tool_id, arguments, False, error=str(exc))
        if not closed:
            return _result(self.tool_id, arguments, False,
                           error=f"Tunnel '{tunnel_id}' not found")
        return _result(self.tool_id, arguments, True,
                       output={"closed": tunnel_id},
                       human_readable=f"Tunnel {tunnel_id} closed")


# --------------------------------------------------------------------------- #
#  ssh_tunnel_exec – command inside a tunnel
# --------------------------------------------------------------------------- #

class SSHTunnelExecTool(Tool):
    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "ssh_tunnel_exec"

    @property
    def name(self) -> str:
        return "ssh_tunnel_exec"

    @property
    def description(self) -> str:
        return (
            "Execute a command inside an existing SSH tunnel (no new connection). "
            "Timeout is the execution time on the server in seconds."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "tunnel_id": {"type": "string", "description": "Tunnel id (see ssh_tunnel_list)."},
                "command": {"type": "string", "description": "Command to execute on the server."},
                "timeout": {"type": "integer", "description": "Execution timeout in seconds (default 60)."},
            },
            "required": ["tunnel_id", "command"],
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        tunnel_id = str(arguments.get("tunnel_id") or "").strip()
        command = str(arguments.get("command") or "").strip()
        if not tunnel_id:
            return _result(self.tool_id, arguments, False, error="tunnel_id is required")
        if not command:
            return _result(self.tool_id, arguments, False, error="command is required")
        try:
            output = self._plugin.exec_in_tunnel(tunnel_id, command, timeout=_timeout(arguments))
        except Exception as exc:
            return _result(self.tool_id, arguments, False, error=str(exc))
        return _result(self.tool_id, arguments, True,
                       output={"stdout": output},
                       human_readable=_with_output(f"Executed in {tunnel_id}: {command}", output))
