"""Shared helpers for CIE MCP tools."""

from __future__ import annotations

import time
from typing import Any, Dict

from Kerniq.interfaces.tools import Tool, ToolResult


class CIEToolBase(Tool):
    """Common plumbing: engine access, timing, uniform error results."""

    pack_id = "computer_interaction"

    def __init__(self, plugin) -> None:
        self._plugin = plugin

    @property
    def plugin(self):
        return self._plugin

    @property
    def engine(self):
        engine = getattr(self._plugin, "engine", None)
        if engine is None:
            err = getattr(self._plugin, "_engine_error", None) or "engine not initialized"
            raise RuntimeError(f"CIE engine unavailable: {err}")
        return engine

    @property
    def category(self) -> str:
        return "computer"

    @property
    def display_phrase(self) -> str:
        return "computer calls"

    def _result(self, call_id: str, success: bool, *, output: Any = None,
                human_readable: str = "", error: str | None = None,
                status: str = "completed") -> ToolResult:
        return ToolResult(
            tool_call_id=call_id,
            tool_id=self.tool_id,
            status="success" if success else "error",
            success=success,
            stop_reason="completed" if success else status,
            output=output,
            human_readable=human_readable,
            error=error,
        )

    def _error(self, call_id: str, exc: Exception, status: str = "error") -> ToolResult:
        return self._result(call_id, False, error=f"{type(exc).__name__}: {exc}", status=status)

    @staticmethod
    def _call_id(arguments: Dict[str, Any]) -> str:
        return str(arguments.get("tool_call_id") or f"call-{int(time.time() * 1000)}")