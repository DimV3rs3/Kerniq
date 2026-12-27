"""Read-only perception tools: computer.get_state, computer.get_apps, computer.get_displays, computer.get_audit_log."""

from __future__ import annotations

from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class GetStateTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.get_state"

    @property
    def name(self) -> str:
        return "computer.get_state"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "Get current computer state: autonomy mode, emergency-stop flag, cursor position, "
            "foreground window, visible windows (hwnd, pid, title, class, geometry), displays, "
            "active sessions, held keys/buttons."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            state = self.engine.get_state()
            return self._result(
                call_id, True, output=state,
                human_readable=f"{len(state['windows'])} windows, "
                               f"autonomy={state['autonomy_mode']}, "
                               f"emergency_stop={state['emergency_stop']}",
            )
        except Exception as exc:
            return self._error(call_id, exc)


class GetAppsTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.get_apps"

    @property
    def name(self) -> str:
        return "computer.get_apps"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return "List running processes (pid, name). Optional filter by name substring."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "name_contains": {"type": "string", "description": "Filter by process name substring (case-insensitive)."},
            },
            "required": [],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            import asyncio

            processes = await asyncio.to_thread(self.engine.processes.list_processes)
            needle = str(arguments.get("name_contains") or "").lower()
            if needle:
                processes = [p for p in processes if needle in p.name.lower()]
            data = [p.to_dict() for p in processes]
            return self._result(
                call_id, True, output=data,
                human_readable=f"{len(data)} processes" + (f" matching {needle!r}" if needle else ""),
            )
        except Exception as exc:
            return self._error(call_id, exc)


class GetDisplaysTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.get_displays"

    @property
    def name(self) -> str:
        return "computer.get_displays"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return "List displays with geometry (physical pixels)."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            displays = [d.to_dict() for d in self.engine.get_displays()]
            return self._result(call_id, True, output=displays, human_readable=f"{len(displays)} display(s)")
        except Exception as exc:
            return self._error(call_id, exc)


class GetAuditLogTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.get_audit_log"

    @property
    def name(self) -> str:
        return "computer.get_audit_log"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return "Read the tail of the CIE audit log (actions, denials, emergency stops)."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 50, "minimum": 1, "maximum": 500}},
            "required": [],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            limit = int(arguments.get("limit", 50))
            entries = self.engine.audit.tail(limit)
            return self._result(call_id, True, output=entries, human_readable=f"{len(entries)} audit entries")
        except Exception as exc:
            return self._error(call_id, exc)