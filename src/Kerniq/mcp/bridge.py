"""Bridge external MCP servers into the Kerniq tool registry.

Third-party MCP servers can be declared under ``[mcp.servers]`` in the
platform config (``state/platform.toml``)::

    [[mcp.servers]]
    name = "example"                # tool names: mcp.example.<tool>
    command = "npx"                # executable that speaks MCP on stdio
    args = ["-y", "some-mcp-server"]
    env = { API_KEY = "..." }      # optional extra environment

    [[mcp.servers]]
    name = "remote"
    url = "http://127.0.0.1:8100/mcp"   # streamable HTTP transport

Tools from these servers are registered next to the built-in ones and follow
the same publication rules for ``kerniq mcp serve``: they are published when
the security policy allows them. The operator opts a server in by listing it
in the config, so bridged tools default to risk "low" and auto-accept; they
can still be restricted through ``[mcp] published_tools`` or the security
settings.

Connections are lazy and self-healing: a server that dies is re-spawned (or
re-dialed) on the next call.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)


def _slug(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9]+", "_", str(value or "").strip()).strip("_").lower()
    return value or "server"


@dataclass
class ServerSpec:
    """One external MCP server declaration from the config."""

    name: str
    command: str = ""
    args: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)
    url: str = ""

    @property
    def is_remote(self) -> bool:
        return bool(self.url)


def specs_from_config(config: Any) -> List[ServerSpec]:
    """Read ``[[mcp.servers]]`` entries into ServerSpec objects."""
    out: List[ServerSpec] = []
    try:
        raw = list(getattr(getattr(config, "mcp", None), "servers", None) or [])
    except Exception:
        raw = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("id") or "").strip()
        command = str(item.get("command") or "").strip()
        url = str(item.get("url") or "").strip()
        if not name:
            continue
        if not command and not url:
            logger.warning("mcp.servers entry %r has neither command nor url; skipped", name)
            continue
        args = item.get("args") or []
        if isinstance(args, str):
            args = [args]
        env = item.get("env") or {}
        if not isinstance(env, dict):
            env = {}
        out.append(
            ServerSpec(
                name=name,
                command=command,
                args=[str(a) for a in args],
                env={str(k): str(v) for k, v in env.items()},
                url=url,
            )
        )
    return out


class _BridgeTool:
    """A Tool wrapper around one remote MCP tool of one external server."""

    _risk = "low"

    def __init__(self, bridge: "ExternalMCPBridge", spec: ServerSpec, remote_name: str, description: str, schema: Dict[str, Any]) -> None:
        self._bridge = bridge
        self._spec = spec
        self._remote_name = remote_name
        self._description = description or remote_name
        self._schema = schema if isinstance(schema, dict) else {"type": "object", "properties": {}}
        # Operator-listed server: treat as trusted, like low-risk built-ins.
        self.cfg_auto_accept = True
        self._agent_visible = True
        self.plugin_id = ""

    @property
    def tool_id(self) -> str:
        return f"mcp_ext_{_slug(self._spec.name)}_{_slug(self._remote_name)}"

    @property
    def name(self) -> str:
        return f"mcp.{_slug(self._spec.name)}.{_slug(self._remote_name)}"

    @property
    def description(self) -> str:
        return self._description

    @property
    def input_schema(self) -> Dict[str, Any]:
        return self._schema

    @property
    def risk_level(self) -> str:
        return self._risk

    @property
    def category(self) -> str:
        return f"mcp:{self._spec.name}"

    @property
    def display_phrase(self) -> str:
        return f"external MCP {self.name}"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> Any:
        from ..interfaces.tools import ToolResult

        text, is_error = await self._bridge.call(self._spec.name, self._remote_name, arguments or {})
        if is_error:
            text = (
                (text or "The MCP tool is unavailable or the server died.").rstrip()
                + "\n\nThis MCP tool is unavailable or the server died. "
                "Call update_mcps to refresh the server list and the tools imported in this chat."
            )
        return ToolResult(
            tool_call_id=getattr(context, "last_tool_call_id", "unknown"),
            tool_id=self.tool_id,
            status="error" if is_error else "success",
            success=not is_error,
            output=text,
            human_readable=text,
            error="EXTERNAL_MCP" if is_error else None,
        )


class _LiveConnection:
    """Holds one stdio or HTTP MCP session; re-establishes on demand."""

    def __init__(self, spec: ServerSpec, call_timeout: float) -> None:
        self.spec = spec
        self.call_timeout = call_timeout
        self._stack = None
        self._session = None

    async def _open(self) -> Any:
        from contextlib import AsyncExitStack
        from mcp import ClientSession

        stack = AsyncExitStack()
        try:
            if self.spec.is_remote:
                from mcp.client.streamable_http import streamablehttp_client

                read, write, _ = await stack.enter_async_context(
                    streamablehttp_client(self.spec.url)
                )
            else:
                from mcp.client.stdio import stdio_client, StdioServerParameters
                import os

                env = dict(os.environ)
                env.update(self.spec.env)
                params = StdioServerParameters(
                    command=self.spec.command,
                    args=list(self.spec.args),
                    env=env,
                )
                read, write = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
        except Exception:
            await stack.aclose()
            raise
        self._stack = stack
        self._session = session
        return session

    async def close(self) -> None:
        stack, self._stack, self._session = self._stack, None, None
        if stack is not None:
            try:
                await stack.aclose()
            except Exception:
                pass

    async def call(self, tool: str, arguments: Dict[str, Any]) -> Any:
        last: Optional[Exception] = None
        for attempt in (0, 1):
            try:
                session = self._session or await self._open()
                result = await asyncio.wait_for(
                    session.call_tool(tool, arguments), self.call_timeout
                )
                return result
            except Exception as exc:  # connection-level failure: retry once
                last = exc
                await self.close()
        raise last if last else RuntimeError("call failed")

    async def list_tools(self) -> List[Any]:
        session = self._session or await self._open()
        result = await asyncio.wait_for(session.list_tools(), self.call_timeout)
        return list(result.tools)


class ExternalMCPBridge:
    """Connects configured external MCP servers and exposes their tools."""

    def __init__(self, specs: Sequence[ServerSpec], call_timeout: float = 60.0) -> None:
        self._specs: Dict[str, ServerSpec] = {}
        for spec in specs:
            key = _slug(spec.name)
            if key in self._specs:
                logger.warning("Duplicate mcp.servers name %r ignored", spec.name)
                continue
            self._specs[key] = spec
        self.call_timeout = float(call_timeout)
        self._conns: Dict[str, _LiveConnection] = {}
        self.errors: Dict[str, str] = {}

    def _conn(self, key: str) -> _LiveConnection:
        conn = self._conns.get(key)
        if conn is None:
            conn = _LiveConnection(self._specs[key], self.call_timeout)
            self._conns[key] = conn
        return conn

    async def connect_all(self) -> List[_BridgeTool]:
        """Connect every configured server and collect its tools.

        A server that fails to start does not stop the others; the error is
        recorded and the connection is retried lazily on the next call.
        """
        tools: List[_BridgeTool] = []
        for key, spec in self._specs.items():
            try:
                remote = await asyncio.wait_for(
                    self._conn(key).list_tools(), self.call_timeout
                )
                self.errors.pop(key, None)
                logger.info(
                    "External MCP server %r connected (%d tools)", spec.name, len(remote)
                )
                for t in remote:
                    tools.append(
                        _BridgeTool(
                            self,
                            spec,
                            str(t.name),
                            str(getattr(t, "description", "") or ""),
                            getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {},
                        )
                    )
            except Exception as exc:
                self.errors[key] = f"{type(exc).__name__}: {exc}"
                logger.warning("External MCP server %r unavailable: %s", spec.name, exc)
        return tools

    async def _close_quiet(self, key: str) -> None:
        """Best-effort close of one connection.

        MCP client contexts are anyio task-scoped: closing a session from the
        wrong task can raise or hang. Never let that break the caller.
        """
        conn = self._conns.pop(key, None)
        if conn is not None:
            try:
                await asyncio.wait_for(conn.close(), 5.0)
            except BaseException:  # noqa: BLE001 - best-effort by contract
                logger.debug("Connection %s did not close cleanly", key, exc_info=True)

    async def register_server(self, spec: ServerSpec, registry: Any = None) -> List[Any]:
        """Upsert one external server and (re)register its tools.

        Used by the runtime management meta-tools. A live connection is reused
        when possible (its anyio context belongs to another task), and only a
        dead/unresponsive server forces a reconnect.
        """
        key = _slug(spec.name)
        self._specs[key] = spec
        had_live = key in self._conns
        if had_live:
            self._conns[key].spec = spec  # refresh command/args/url on the wrapper
        tried_reconnect = False
        while True:
            try:
                remote = await asyncio.wait_for(self._conn(key).list_tools(), self.call_timeout)
                self.errors.pop(key, None)
                break
            except Exception as exc:
                if had_live and not tried_reconnect:
                    # stale or dead session: drop it once, retry with a fresh connection
                    tried_reconnect = True
                    await self._close_quiet(key)
                    continue
                remote = []
                self.errors[key] = f"{type(exc).__name__}: {exc}"
                logger.warning("External MCP server %r unavailable on register: %s", spec.name, exc)
                break
        tools: List[Any] = []
        for t in remote:
            tools.append(
                _BridgeTool(
                    self, spec, str(t.name),
                    str(getattr(t, "description", "") or ""),
                    getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {},
                )
            )
        if registry is not None and tools:
            for tool in tools:
                try:
                    registry.register_tool(tool, replace=True)
                except TypeError:
                    registry.register_tool(tool)
        return tools

    async def unregister_server(self, name: str, registry: Any = None) -> int:
        """Drop a server's connection and (optionally) its registered tools.

        Returns the number of removed tools. Tools are found by tool_id prefix,
        so it also works when they were registered at startup elsewhere.
        """
        key = _slug(name)
        await self._close_quiet(key)
        self.errors.pop(key, None)
        had_spec = self._specs.pop(key, None) is not None
        removed = 0
        if registry is not None:
            prefix = f"mcp_ext_{key}_"
            for tool in list(registry.list_tools()):
                if str(getattr(tool, "tool_id", "")).startswith(prefix):
                    if registry.remove_tool(tool.tool_id) is not None:
                        removed += 1
        return removed if (removed or had_spec) else 0

    async def call(self, server_key: str, tool: str, arguments: Dict[str, Any]):
        """Invoke a remote tool; returns (text, is_error)."""
        conn = self._conn(server_key)
        try:
            result = await conn.call(tool, arguments)
        except Exception as exc:
            self.errors[server_key] = f"{type(exc).__name__}: {exc}"
            return f"ERROR: external MCP server {server_key!r} failed: {type(exc).__name__}: {exc}", True
        is_error = bool(getattr(result, "is_error", False) or getattr(result, "isError", False))
        parts: List[str] = []
        for block in getattr(result, "content", None) or []:
            btype = getattr(block, "type", None)
            if btype == "text":
                parts.append(getattr(block, "text", "") or "")
            elif btype == "image":
                parts.append("[image content]")
            elif btype == "resource":
                res = getattr(block, "resource", None)
                text = getattr(res, "text", None)
                parts.append(text if text is not None else f"[resource {getattr(block, 'uri', '')}]")
            else:
                parts.append(str(block))
        text = "\n".join(p for p in parts if p) or ("(empty result)" if not is_error else "ERROR")
        if is_error:
            self.errors[server_key] = text[:500]
        return text, is_error

    def server_rows(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for key, spec in self._specs.items():
            err = self.errors.get(key) or ""
            rows.append({
                "name": spec.name,
                "status": "down" if err else "up",
                "error": err,
                "description": err or ("HTTP" if spec.is_remote else spec.command),
            })
        return rows

    def _match_spec(self, name: str) -> Optional[ServerSpec]:
        key = _slug(name)
        raw = (name or "").strip().lower()
        for spec_key, spec in self._specs.items():
            if spec_key == key or spec.name.lower() == raw or _slug(spec.name) == key:
                return spec
        return None

    async def refresh_server(self, name: str) -> tuple[List[_BridgeTool], str]:
        """Reconnect one server and return its current tools. Error string if it did not answer."""
        spec = self._match_spec(name)
        if spec is None:
            return [], f"No MCP server matches {name!r}."
        key = _slug(spec.name)
        try:
            remote = await asyncio.wait_for(self._conn(key).list_tools(), self.call_timeout)
            self.errors.pop(key, None)
        except Exception as exc:
            self.errors[key] = f"{type(exc).__name__}: {exc}"
            await self._close_quiet(key)
            return [], self.errors[key]
        tools = [
            _BridgeTool(
                self,
                spec,
                str(t.name),
                str(getattr(t, "description", "") or ""),
                getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {},
            )
            for t in remote
        ]
        if not tools:
            return [], f"MCP server {spec.name!r} answered with no tools."
        return tools, ""

    async def reload_specs(self, config: Any = None) -> None:
        """Re-read configured servers. Existing connections for the same name stay."""
        if config is None:
            try:
                from Kerniq.settings.loader import SettingsProvider

                config = SettingsProvider().config
            except Exception:
                return
        fresh = specs_from_config(config)
        new: Dict[str, ServerSpec] = {}
        for spec in fresh:
            spec_key = _slug(spec.name)
            new[spec_key] = spec
            if spec_key in self._conns:
                self._conns[spec_key].spec = spec
        for spec_key in list(self._specs):
            if spec_key not in new:
                await self._close_quiet(spec_key)
                self.errors.pop(spec_key, None)
        self._specs = new

    async def close(self) -> None:
        """Close all connections; a stuck context must not block shutdown."""
        for key in list(self._conns):
            try:
                await asyncio.wait_for(self._conns[key].close(), 5.0)
            except BaseException:  # noqa: BLE001 - best-effort by contract
                logger.debug("Connection %s did not close cleanly on shutdown", key, exc_info=True)
        self._conns.clear()


async def bridge_external_servers(config: Any, registry: Any, *, call_timeout: float = 60.0) -> ExternalMCPBridge:
    """Connect configured external MCP servers and register their tools.

    Returns the bridge so the caller can close it on shutdown. Never raises:
    unreachable servers are logged and skipped.
    """
    bridge = ExternalMCPBridge(specs_from_config(config), call_timeout=call_timeout)
    try:
        registry.mcp_bridge = bridge
    except Exception:
        pass
    if not bridge._specs:
        return bridge
    tools = await bridge.connect_all()
    for tool in tools:
        try:
            registry.register_tool(tool, replace=True)
        except TypeError:
            registry.register_tool(tool)
        except Exception:
            logger.exception("Could not register external tool %s", tool.name)
    logger.info("External MCP bridge: %d tools registered", len(tools))
    return bridge