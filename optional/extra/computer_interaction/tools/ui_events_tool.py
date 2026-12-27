"""computer.ui_events — WinEvent UI monitoring (stage 12, spec §3.2)."""

from __future__ import annotations

from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class UiEventsTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.ui_events"

    @property
    def name(self) -> str:
        return "computer.ui_events"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "System UI event monitoring via WinEvent hooks (out-of-context, opt-in). "
            "op=start begins collecting object events (create/destroy/show/hide/focus/"
            "value_change/location_change/...); op=stop ends collection and removes the "
            "hook; op=status reports monitor state; op=drain removes and returns buffered "
            "events with optional filters {pid?, events? (names or ids), hwnd?, limit?}. "
            "Events are timestamped; pid attribution for destroy events may be 0 (window "
            "already gone when queried)."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["start", "stop", "status", "drain", "clear"]},
                "event_min": {"type": "integer", "description": "Start of event id range (start only)."},
                "event_max": {"type": "integer", "description": "End of event id range (start only)."},
                "process_id": {"type": "integer", "description": "Filter hook to one process (start only)."},
                "pid": {"type": "integer", "description": "Drain filter: process id."},
                "events": {"type": "array", "items": {"type": ["string", "integer"]},
                           "description": "Drain filter: event names ('object_create') or ids."},
                "hwnd": {"type": "integer", "description": "Drain filter: window handle."},
                "limit": {"type": "integer", "minimum": 1, "description": "Drain: max events returned."},
            },
            "required": ["op"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            op = str(arguments.get("op", ""))
            from cie.contracts import ActionSpec

            if op == "start":
                params: Dict[str, Any] = {}
                if arguments.get("event_min") is not None:
                    params["event_min"] = int(arguments["event_min"])
                if arguments.get("event_max") is not None:
                    params["event_max"] = int(arguments["event_max"])
                if arguments.get("process_id") is not None:
                    params["process_id"] = int(arguments["process_id"])
                result = await engine.execute(
                    ActionSpec(action_type="ui_events_start", params=params), "")
            elif op == "stop":
                result = await engine.execute(
                    ActionSpec(action_type="ui_events_stop"), "")
            elif op == "status":
                result = await engine.execute(
                    ActionSpec(action_type="ui_events_status"), "")
            elif op == "drain":
                params = {}
                if arguments.get("pid") is not None:
                    params["pid"] = int(arguments["pid"])
                if arguments.get("events"):
                    params["events"] = list(arguments["events"])
                if arguments.get("hwnd") is not None:
                    params["hwnd"] = int(arguments["hwnd"])
                if arguments.get("limit"):
                    params["limit"] = int(arguments["limit"])
                result = await engine.execute(
                    ActionSpec(action_type="ui_events_drain", params=params), "")
            elif op == "clear":
                engine.ui_events.clear()
                return self._result(call_id, True, output={"cleared": True},
                                    human_readable="Event buffer cleared.")
            else:
                return self._result(call_id, False,
                                    error=f"VALIDATION: unknown op {op!r}",
                                    status="invalid_args")
            return self._result(
                call_id, result.success,
                output=result.output,
                human_readable=_humanize(op, result.output),
                status="completed" if result.success else "error",
            )
        except Exception as exc:
            return self._error(call_id, exc)


def _humanize(op: str, output: Any) -> str:
    if not isinstance(output, dict):
        return str(output)[:200]
    if op == "status":
        return (f"ui_events running={output.get('running')} buffered={output.get('buffered')} "
                f"total={output.get('total')}")
    if op == "drain":
        return f"drained {output.get('count', 0)} event(s)"
    if op == "start":
        return f"monitoring started (running={output.get('running')})"
    if op == "stop":
        return f"monitoring stopped (running={output.get('running')})"
    return str(output)[:200]