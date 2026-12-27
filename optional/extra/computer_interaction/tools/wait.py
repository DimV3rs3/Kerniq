"""computer.wait — condition polling (spec part 8.2)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class WaitTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.wait"

    @property
    def name(self) -> str:
        return "computer.wait"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "Wait until a condition holds: window appears/disappears (by title substring, "
            "exact title, pid, or class), process appears/disappears (by name), "
            "file exists, or clipboard text contains a substring. Polls with a deadline; "
            "never uses unbounded sleeps."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "condition": {"type": "object", "description": "Condition descriptor (see description)."},
                "timeout": {"type": "number", "default": 10, "minimum": 0.1, "maximum": 600},
                "poll_interval": {"type": "number", "default": 0.25, "minimum": 0.05, "maximum": 5},
            },
            "required": ["condition"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            condition = arguments.get("condition") or {}
            timeout = float(arguments.get("timeout", 10))
            poll = float(arguments.get("poll_interval", 0.25))
            if not condition:
                return self._result(call_id, False, error="VALIDATION: empty condition", status="invalid_args")

            deadline = time.monotonic() + timeout
            satisfied = False
            detail = ""
            while time.monotonic() < deadline:
                satisfied, detail = self._check_condition(condition)
                if satisfied:
                    break
                await asyncio.sleep(poll)

            return self._result(
                call_id, satisfied,
                output={"satisfied": satisfied, "condition": condition, "detail": detail},
                human_readable=detail,
            )
        except Exception as exc:
            return self._error(call_id, exc)

    def _check_condition(self, condition: dict) -> tuple[bool, str]:
        engine = self.engine
        kind = str(condition.get("type") or "")
        if not kind:
            # Infer: window keys -> window condition; process keys -> process; file -> file.
            if any(k in condition for k in ("title", "title_contains", "hwnd", "class_name")):
                kind = "window"
            elif "process_name" in condition:
                kind = "process"
            elif "path" in condition:
                kind = "file"
            elif "clipboard_contains" in condition:
                kind = "clipboard"
        if kind == "window":
            exists = bool(condition.get("exists", True))
            win = None
            try:
                win = engine.windows.find_window(
                    exact_title=condition.get("title"),
                    title_contains=condition.get("title_contains"),
                    class_name=condition.get("class_name"),
                    pid=int(condition["pid"]) if "pid" in condition else None,
                )
            except Exception:
                win = None
            found = win is not None
            return (found == exists), (
                f"window {'found' if found else 'not found'}: {win.title if win else condition}"
            )
        if kind == "process":
            exists = bool(condition.get("exists", True))
            needle = str(condition["process_name"]).lower()
            found = any(needle in p.name.lower() for p in engine.processes.list_processes())
            return (found == exists), f"process {needle!r} {'running' if found else 'not running'}"
        if kind == "file":
            exists = bool(condition.get("exists", True))
            found = Path(str(condition["path"])).exists()
            return (found == exists), f"file {condition['path']} {'exists' if found else 'missing'}"
        if kind == "clipboard":
            needle = str(condition["clipboard_contains"])
            text = engine.clipboard.read_text()
            found = needle in text
            return found, f"clipboard {'contains' if found else 'does not contain'} {needle!r}"
        return False, f"unknown condition: {condition!r}"