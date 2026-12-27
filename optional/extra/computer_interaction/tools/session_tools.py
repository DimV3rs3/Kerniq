"""computer.session — session lifecycle tool."""

from __future__ import annotations

from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class SessionTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.session"

    @property
    def name(self) -> str:
        return "computer.session"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "Manage CIE sessions. op=create {goal?} -> new session_id; "
            "op=get {session_id}; op=list -> all sessions; "
            "op=pause|resume|close {session_id}."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["create", "get", "list", "pause", "resume", "close"]},
                "session_id": {"type": "string"},
                "goal": {"type": "string"},
            },
            "required": ["op"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            op = str(arguments.get("op", ""))
            session_id = str(arguments.get("session_id") or "")
            if op == "create":
                session = engine.sessions.create(creator="agent", goal=str(arguments.get("goal") or ""))
                return self._result(
                    call_id, True,
                    output={"session_id": session.session_id, "state": session.state.value},
                    human_readable=f"Session created: {session.session_id}",
                )
            if op == "list":
                sessions = [
                    {
                        "session_id": s.session_id,
                        "state": s.state.value,
                        "goal": s.goal,
                        "created_at": s.created_at,
                        "last_activity": s.last_activity,
                        "actions": len(s.action_history),
                    }
                    for s in engine.sessions.list()
                ]
                return self._result(call_id, True, output=sessions, human_readable=f"{len(sessions)} sessions")
            if not session_id:
                return self._result(call_id, False, error="VALIDATION: session_id required", status="invalid_args")
            if op == "get":
                s = engine.sessions.get(session_id)
                return self._result(
                    call_id, True,
                    output={"session_id": s.session_id, "state": s.state.value, "goal": s.goal,
                            "actions": len(s.action_history)},
                    human_readable=f"Session {session_id}: {s.state.value}",
                )
            if op == "pause":
                s = engine.sessions.pause(session_id)
                return self._result(call_id, True, output={"state": s.state.value}, human_readable=f"Session paused: {session_id}")
            if op == "resume":
                s = engine.sessions.resume(session_id)
                return self._result(call_id, True, output={"state": s.state.value}, human_readable=f"Session resumed: {session_id}")
            if op == "close":
                s = engine.sessions.close(session_id)
                return self._result(call_id, True, output={"state": s.state.value}, human_readable=f"Session closed: {session_id}")
            return self._result(call_id, False, error=f"VALIDATION: unknown op {op!r}", status="invalid_args")
        except Exception as exc:
            return self._error(call_id, exc)