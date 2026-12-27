"""Core management of external MCP servers (``[[mcp.servers]]``).

Two layers live here:

* ``TomlServerStore`` – text-level editing of the ``[[mcp.servers]]`` blocks in
  the platform config file. The stdlib has a TOML reader but no writer, and the
  blocks are simple (strings, string lists, flat string dicts), so we manage
  them with targeted line surgery instead of pulling in tomlkit/tomli_w.
* ``build_bridge_meta_tools`` – factory for the meta-tools that an MCP client
  can call *through Kerniq's own MCP server* to inspect, add, and remove
  external servers at runtime. Adding a server writes the config block (so it
  survives restarts) and connects + registers its tools immediately.

Config example::

    [[mcp.servers]]
    name = "context7"
    command = "npx"
    args = ["-y", "@upstash/context7-mcp"]
    env = {}
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Sequence

logger = logging.getLogger(__name__)

_SERVER_TABLE_RE = re.compile(r"^\s*\[\[mcp\.servers\]\]\s*(?:#.*)?$")
_ANY_TABLE_RE = re.compile("^[ \t]*(?:\\[\\[|\\[)[A-Za-z0-9_.\"'\\-]+\\]?\\]?[ \t]*$")
_NAME_RE = re.compile(r"^\s*name\s*=\s*(.+?)\s*$")

_MANAGED_NOTE = "# Managed by Kerniq. Edit via: kerniq mcp servers add/remove, or the MCP tools mcp_bridge_*."


def _quote(value: str) -> str:
    """TOML basic string (json escaping is a superset that TOML accepts)."""
    return json.dumps(str(value), ensure_ascii=False)


def _block_name(block: Sequence[str]) -> str:
    for line in block:
        m = _NAME_RE.match(line)
        if m:
            raw = m.group(1).strip()
            try:
                value = json.loads(raw)
            except Exception:
                value = raw.strip("'\"")
            return str(value)
    return ""


def _block_spans(lines: Sequence[str]):
    """(start, end) line spans of every [[mcp.servers]] table in order."""
    lines = list(lines)
    spans = []
    i, n = 0, len(lines)
    while i < n:
        if _SERVER_TABLE_RE.match(lines[i]):
            j = i + 1
            while j < n and not _ANY_TABLE_RE.match(lines[j]):
                j += 1
            spans.append((i, j))
            i = j
        else:
            i += 1
    return spans


def _iter_blocks(lines: Sequence[str]):
    lines = list(lines)
    for start, end in _block_spans(lines):
        yield lines[start:end]


class TomlServerStore:
    """Read/write ``[[mcp.servers]]`` entries in a platform config file."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    # -- reading ---------------------------------------------------------
    def _lines(self) -> List[str]:
        if not self.path.exists():
            return []
        return self.path.read_text(encoding="utf-8").splitlines()

    @staticmethod
    def _block_name(block: Sequence[str]) -> str:
        return _block_name(block)

    def list_entries(self) -> List[Dict[str, Any]]:
        """Parsed entries (name/command/args/env/url); line scan as fallback."""
        import tomllib

        if not self.path.exists():
            return []
        try:
            with open(self.path, "rb") as f:
                data = tomllib.load(f)
        except Exception:
            logger.warning("Config %s could not be parsed; falling back to line scan", self.path)
            return self._line_scan()
        mcp = data.get("mcp") or {}
        entries = mcp.get("servers") or []
        return [e for e in entries if isinstance(e, dict)]

    def _line_scan(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for block in _iter_blocks(self._lines()):
            entry: Dict[str, Any] = {"name": _block_name(block)}
            for line in block:
                m = re.match(r"^\s*(\w+)\s*=\s*(.+?)\s*$", line)
                if not m or m.group(1) == "name":
                    continue
                key, raw = m.group(1), m.group(2)
                try:
                    entry[key] = json.loads(raw)
                except Exception:
                    entry[key] = raw.strip("'\"")
            if entry.get("name"):
                out.append(entry)
        return out

    # -- writing ---------------------------------------------------------
    def _render_block(self, spec: Dict[str, Any]) -> List[str]:
        lines = [_MANAGED_NOTE, "[[mcp.servers]]", f"name = {_quote(spec['name'])}"]
        if spec.get("url"):
            lines.append(f"url = {_quote(str(spec['url']))}")
        else:
            lines.append(f"command = {_quote(str(spec.get('command') or ''))}")
        args = list(spec.get("args") or [])
        if args:
            lines.append("args = [" + ", ".join(_quote(a) for a in args) + "]")
        env = dict(spec.get("env") or {})
        if env:
            inner = ", ".join(f"{k} = {_quote(v)}" for k, v in env.items())
            lines.append(f"env = {{ {inner} }}")
        return lines

    def _remove_blocks(self, lines: List[str], names: set):
        """Delete every [[mcp.servers]] block whose name is in ``names``.

        Returns (removed_count, remaining_lines). A managed comment note
        directly above a matched header goes with its block.
        """
        kill = set()
        removed = 0
        for start, end in _block_spans(lines):
            if _block_name(lines[start:end]) in names:
                head = start
                while head - 1 >= 0 and lines[head - 1].lstrip().startswith("#"):
                    head -= 1
                kill.update(range(head, end))
                removed += 1
        if not kill:
            return 0, list(lines)
        remaining = [ln for idx, ln in enumerate(lines) if idx not in kill]
        return removed, remaining

    def add_entry(self, spec: Dict[str, Any]) -> bool:
        """Add or replace one server entry. True when the file was written."""
        name = str(spec.get("name") or "").strip()
        if not name:
            raise ValueError("Server entry needs a 'name'.")
        if not spec.get("url") and not spec.get("command"):
            raise ValueError(f"Server {name!r} needs either 'command' or 'url'.")
        _, lines = self._remove_blocks(self._lines(), {name})
        body = _trim_blank_tail(lines)
        text = ("\n".join(body) + "\n") if body else ""
        text += "\n" + "\n".join(self._render_block(spec)) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text, encoding="utf-8")
        logger.info("Config %s: mcp.servers %r written", self.path, name)
        return True

    def remove_entry(self, name: str) -> bool:
        """Remove one server entry by name. False when it was not configured."""
        lines = self._lines()
        known = {str(e.get("name") or "") for e in self.list_entries()}
        known |= {b for b in (_block_name(bl) for bl in _iter_blocks(lines)) if b}
        if name not in known:
            return False
        _, remaining = self._remove_blocks(lines, {name})
        text = ("\n".join(_trim_blank_tail(remaining)) + "\n") if remaining else ""
        self.path.write_text(text, encoding="utf-8")
        logger.info("Config %s: mcp.servers %r removed", self.path, name)
        return True


def _trim_blank_tail(lines: Sequence[str]) -> List[str]:
    out = list(lines)
    while out and not str(out[-1]).strip():
        out.pop()
    return out


# --------------------------------------------------------------------------- #
# Meta-tools exposed through Kerniq's own MCP server                           #
# --------------------------------------------------------------------------- #

class _MetaTool:
    """Minimal Tool implementation for the bridge management meta-tools."""

    def __init__(self, tool_id: str, name: str, description: str, schema: Dict[str, Any], handler) -> None:
        self.tool_id = tool_id
        self.name = name
        self.description = description
        self.input_schema = schema
        self._handler = handler

    # Tool surface used by registry/publish/server --------------------------
    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def category(self) -> str:
        return "mcp:bridge"

    @property
    def display_phrase(self) -> str:
        return f"external MCP bridge ({self.name})"

    @property
    def agent_visible(self) -> bool:
        return True

    _operator_trusted = True  # core meta-tools; operator manages via config or these tools
    plugin_id = ""

    async def execute(self, arguments: Dict[str, Any], context: Any):
        from ..interfaces.tools import ToolResult

        text, is_error = await self._handler(arguments or {})
        return ToolResult(
            tool_call_id=getattr(context, "last_tool_call_id", "unknown"),
            tool_id=self.tool_id,
            status="error" if is_error else "success",
            success=not is_error,
            output=text,
            human_readable=text,
            error="META_MCP" if is_error else None,
        )


def build_bridge_meta_tools(config_path: Path, registry: Any, bridge: Any) -> List[_MetaTool]:
    """Create the three external-MCP management tools bound to a live bridge."""
    store = TomlServerStore(Path(config_path))

    async def status_tool(args: Dict[str, Any]) -> tuple:
        entries: List[Dict[str, Any]] = []
        for key, spec in bridge._specs.items():  # noqa: SLF001 - core module
            err = bridge.errors.get(key)
            conn = bridge._conns.get(key)  # noqa: SLF001
            entry = {
                "name": spec.name,
                "transport": "http" if spec.is_remote else "stdio",
                "target": spec.url or f"{spec.command} {' '.join(spec.args)}".strip(),
                "status": "error" if err else ("connected" if conn and getattr(conn, "_session", None) else "lazy"),  # noqa: SLF001
            }
            if err:
                entry["error"] = err[:300]
            entries.append(entry)
        try:
            configured = {str(e.get("name")) for e in store.list_entries()}
        except Exception:
            configured = set()
        return json.dumps(
            {
                "servers": entries,
                "config_path": str(store.path),
                "in_config_not_loaded": sorted(configured - set(bridge._specs)),  # noqa: SLF001
            },
            ensure_ascii=False, indent=2,
        ), False

    async def add_tool(args: Dict[str, Any]) -> tuple:
        from .bridge import ServerSpec

        name = str(args.get("name") or "").strip()
        command = str(args.get("command") or "").strip()
        url = str(args.get("url") or "").strip()
        raw_args = args.get("args") or []
        if isinstance(raw_args, str):
            raw_args = [raw_args]
        env = dict(args.get("env") or {})
        if not name:
            return "ERROR: 'name' is required.", True
        if not command and not url:
            return f"ERROR: server {name!r} needs either 'command' (stdio) or 'url' (http).", True
        spec = ServerSpec(
            name=name,
            command=command,
            args=[str(a) for a in raw_args],
            env={str(k): str(v) for k, v in env.items()},
            url=url,
        )
        store.add_entry({"name": name, "command": command, "args": spec.args,
                         "env": spec.env, "url": url})
        registered = await bridge.register_server(spec, registry)
        lines = [f"Server {name!r}: {len(registered)} tool(s) live."]
        for t in registered:
            lines.append(f"- {t.name}")
        err = bridge.errors.get(name.lower()) or ""
        if not registered and err:
            lines.append(f"Config persisted, but the server did not answer yet: {err[:200]}")
        else:
            lines.append("Persisted to config; restart-safe. Tools are callable now.")
        return "\n".join(lines), False

    async def remove_tool_fn(args: Dict[str, Any]) -> tuple:
        name = str(args.get("name") or "").strip()
        if not name:
            return "ERROR: 'name' is required.", True
        live_removed = await bridge.unregister_server(name, registry)
        config_removed = store.remove_entry(name)
        if not live_removed and not config_removed:
            return f"Server {name!r} was neither loaded nor configured.", True
        return (
            f"Server {name!r}: unregistered {live_removed} tool(s), "
            f"config entry {'removed' if config_removed else 'absent'}.",
            False,
        )

    str_list = {"type": "array", "items": {"type": "string"}}
    return [
        _MetaTool(
            "mcp_meta_bridge_status", "mcp_bridge_status",
            "List external MCP servers bridged into Kerniq: transport, target, live status. "
            "Bridged tools are callable through this same MCP server.",
            {"type": "object", "properties": {}},
            status_tool,
        ),
        _MetaTool(
            "mcp_meta_bridge_add_server", "mcp_bridge_add_server",
            "Connect an external MCP server at runtime and persist it to config [[mcp.servers]]. "
            "Stdio servers: provide command + args (+env). HTTP servers: provide url. "
            "Its tools become callable immediately and survive restarts.",
            {"type": "object", "properties": {
                "name": {"type": "string", "description": "Server name; tool prefix <name>__<tool>"},
                "command": {"type": "string"}, "args": str_list,
                "env": {"type": "object"}, "url": {"type": "string"},
            }, "required": ["name"]},
            add_tool,
        ),
        _MetaTool(
            "mcp_meta_bridge_remove_server", "mcp_bridge_remove_server",
            "Remove an external MCP server: unregister its bridged tools and delete the "
            "[[mcp.servers]] config block.",
            {"type": "object", "properties": {
                "name": {"type": "string"},
            }, "required": ["name"]},
            remove_tool_fn,
        ),
    ]


def default_config_path() -> Path:
    from Kerniq.settings.loader import SettingsProvider

    return Path(SettingsProvider().config_path)