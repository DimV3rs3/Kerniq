"""computer.task — Orchestrator task lifecycle (spec parts 2.4, 8.2)."""

from __future__ import annotations

import time
from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class TaskTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.task"

    @property
    def name(self) -> str:
        return "computer.task"

    @property
    def risk_level(self) -> str:
        return "medium"

    def plan_membership_default(self) -> bool:
        return False

    @property
    def description(self) -> str:
        return (
            "Submit and manage multi-step tasks through the CIE Orchestrator. "
            "op=submit {goal, actions:[{type,params?,depends_on?,verify?,max_retries?,idempotent?}]} "
            "-> runs in background, returns task_id; "
            "op=status {task_id} -> FSM state + per-step results + verifications; "
            "op=list -> recent tasks; op=cancel {task_id}. "
            "Each action still passes the security policy individually."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["submit", "status", "list", "cancel"]},
                "goal": {"type": "string"},
                "actions": {"type": "array", "items": {"type": "object"}},
                "task_id": {"type": "string"},
                "session_id": {"type": "string"},
                "timeout": {"type": "number"},
                "limit": {"type": "integer", "default": 20},
            },
            "required": ["op"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            op = str(arguments.get("op", ""))
            if op == "submit":
                goal = str(arguments.get("goal") or "")
                actions = arguments.get("actions") or []
                if not goal or not isinstance(actions, list) or not actions:
                    return self._result(
                        call_id, False,
                        error="VALIDATION: submit requires 'goal' and non-empty 'actions'",
                        status="invalid_args",
                    )
                if len(actions) > engine.config.max_actions_per_task:
                    return self._result(
                        call_id, False,
                        error=f"VALIDATION: exceeds max_actions_per_task={engine.config.max_actions_per_task}",
                        status="invalid_args",
                    )
                task = engine.submit_task(
                    goal, actions,
                    session_id=str(arguments.get("session_id") or ""),
                    timeout=float(arguments["timeout"]) if arguments.get("timeout") else None,
                )
                return self._result(
                    call_id, True,
                    output={"task_id": task.task_id, "state": task.state.value},
                    human_readable=f"Task submitted: {task.task_id}",
                )
            if op == "status":
                task_id = str(arguments.get("task_id") or "")
                if not task_id:
                    return self._result(call_id, False, error="VALIDATION: task_id required",
                                        status="invalid_args")
                data = engine.task_status(task_id)
                return self._result(
                    call_id, True, output=data,
                    human_readable=f"task {task_id}: {data['state']}",
                )
            if op == "list":
                limit = int(arguments.get("limit", 20))
                tasks = engine.task_list(limit=limit)
                return self._result(
                    call_id, True, output=tasks,
                    human_readable=f"{len(tasks)} task(s)",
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