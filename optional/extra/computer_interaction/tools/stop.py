"""computer.stop and computer.approve — emergency control tools."""

from __future__ import annotations

from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class StopTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.stop"

    @property
    def name(self) -> str:
        return "computer.stop"

    @property
    def risk_level(self) -> str:
        # Stopping is always allowed, even in observer mode. Resetting the
        # emergency flag is a user-level decision but must be explicit.
        return "low"

    @property
    def description(self) -> str:
        return (
            "Emergency control. op=stop triggers emergency stop: cancels active work, "
            "releases held keys and mouse buttons. op=reset clears the stop flag "
            "(only after the user has reviewed the state). op=status reports the flag."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {"op": {"type": "string", "enum": ["stop", "reset", "status"]}},
            "required": ["op"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            op = str(arguments.get("op", "stop"))
            if op == "stop":
                engine.emergency.trigger(reason=str(arguments.get("reason") or "manual"))
                return self._result(
                    call_id, True,
                    output={"emergency_stop": True, "held_keys_released": True},
                    human_readable="Emergency stop triggered; held inputs released.",
                )
            if op == "reset":
                engine.emergency.reset()
                engine.audit.record("emergency_reset")
                return self._result(call_id, True, output={"emergency_stop": False}, human_readable="Emergency stop cleared.")
            if op == "status":
                return self._result(
                    call_id, True,
                    output={"emergency_stop": engine.emergency.triggered,
                            "triggered_at": engine.emergency.triggered_at},
                    human_readable=f"emergency_stop={engine.emergency.triggered}",
                )
            return self._result(call_id, False, error=f"VALIDATION: unknown op {op!r}", status="invalid_args")
        except Exception as exc:
            return self._error(call_id, exc)


class ApproveTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.approve"

    @property
    def name(self) -> str:
        return "computer.approve"

    @property
    def risk_level(self) -> str:
        return "medium"

    @property
    def description(self) -> str:
        return (
            "Resolve a pending HIGH_RISK/CRITICAL approval request. "
            "op=list shows pending requests; op=resolve {request_id, approve} decides one."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["list", "resolve"]},
                "request_id": {"type": "string"},
                "approve": {"type": "boolean"},
            },
            "required": ["op"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            op = str(arguments.get("op", "list"))
            if op == "list":
                pending = [
                    {"request_id": r.request_id, "action_type": r.action_type,
                     "risk": r.risk, "created_at": r.created_at}
                    for r in engine.policy.pending_approvals()
                ]
                return self._result(call_id, True, output=pending, human_readable=f"{len(pending)} pending approvals")
            if op == "resolve":
                request_id = str(arguments.get("request_id") or "")
                approve = bool(arguments.get("approve", False))
                if not request_id:
                    return self._result(call_id, False, error="VALIDATION: request_id required", status="invalid_args")
                req = engine.policy.resolve_approval(request_id, approve)
                engine.audit.record("approval_resolved", detail={"request_id": request_id, "approve": approve})
                return self._result(
                    call_id, True,
                    output={"request_id": request_id, "approved": approve},
                    human_readable=f"Approval {request_id} {'approved' if approve else 'rejected'}.",
                )
            return self._result(call_id, False, error=f"VALIDATION: unknown op {op!r}", status="invalid_args")
        except Exception as exc:
            return self._error(call_id, exc)