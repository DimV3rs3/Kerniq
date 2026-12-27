"""computer.agent — high-level autonomous goal execution (spec part 2.3)."""

from __future__ import annotations

from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class AgentTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.agent"

    @property
    def name(self) -> str:
        return "computer.agent"

    @property
    def risk_level(self) -> str:
        return "medium"

    def plan_membership_default(self) -> bool:
        return False

    @property
    def description(self) -> str:
        return (
            "Run a computer task end-to-end. op=run {goal, actions?}: if a planning "
            "model is registered, the CIE Agent decomposes the natural-language goal "
            "into actions; otherwise explicit actions are required. Returns the task "
            "report (state, per-action results, verifications). op=cancel {task_id}. "
            "Every action still passes the security policy individually."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["run", "cancel"]},
                "goal": {"type": "string"},
                "actions": {"type": "array", "items": {"type": "object"}},
                "task_id": {"type": "string"},
                "session_id": {"type": "string"},
                "timeout": {"type": "number"},
                "wait": {"type": "boolean", "default": True},
            },
            "required": ["op"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            op = str(arguments.get("op", ""))
            if op == "run":
                goal = str(arguments.get("goal") or "")
                actions = arguments.get("actions")
                if not goal:
                    return self._result(call_id, False, error="VALIDATION: goal required",
                                        status="invalid_args")
                if actions is not None and not isinstance(actions, list):
                    return self._result(call_id, False, error="VALIDATION: actions must be a list",
                                        status="invalid_args")
                report = engine.agent_run(
                    goal,
                    actions=actions,
                    session_id=str(arguments.get("session_id") or ""),
                    timeout=float(arguments["timeout"]) if arguments.get("timeout") else None,
                    wait=bool(arguments.get("wait", True)),
                )
                ok = report["state"] in ("completed", "waiting_for_approval")
                return self._result(
                    call_id, ok, output=report,
                    human_readable=f"agent task {report['task_id']}: {report['state']}",
                    status="completed" if ok else "error",
                )
            if op == "cancel":
                task_id = str(arguments.get("task_id") or "")
                if not task_id:
                    return self._result(call_id, False, error="VALIDATION: task_id required",
                                        status="invalid_args")
                data = engine.task_cancel(task_id)
                return self._result(call_id, True, output=data,
                                    human_readable=f"cancel requested: {task_id}")
            return self._result(call_id, False, error=f"VALIDATION: unknown op {op!r}",
                                status="invalid_args")
        except Exception as exc:
            return self._error(call_id, exc)