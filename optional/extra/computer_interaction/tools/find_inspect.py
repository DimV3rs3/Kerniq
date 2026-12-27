"""computer.find and computer.inspect — UIA semantic perception tools (stage 2)."""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class FindTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.find"

    @property
    def name(self) -> str:
        return "computer.find"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "Find UI elements via Windows UI Automation. locator: {name?, sub_name?, "
            "automation_id?, class_name?, control_type? ('EditControl' etc.), exact_name?}. "
            "scope: {hwnd?|title?|title_contains?|pid?} limits the search to one window. "
            "limit/depth bound the result size. Returns matching elements with name, "
            "control_type, automation_id, class_name, rect, value."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "locator": {"type": "object", "description": "Property criteria for the search."},
                "scope": {"type": "object", "description": "Optional window scope: hwnd / title / title_contains / pid."},
                "limit": {"type": "integer", "default": 50, "minimum": 1, "maximum": 500},
                "depth": {"type": "integer", "default": 12, "minimum": 1, "maximum": 30},
            },
            "required": ["locator"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            locator = dict(arguments.get("locator") or {})
            scope = dict(arguments.get("scope") or {})
            params = {**scope, **locator}
            params["limit"] = int(arguments.get("limit", 50))
            params["depth"] = int(arguments.get("depth", 12))
            elements = await asyncio.to_thread(engine.semantic.find, params)
            return self._result(
                call_id, True,
                output={"count": len(elements), "elements": elements},
                human_readable=f"{len(elements)} element(s) found",
            )
        except Exception as exc:
            return self._error(call_id, exc)


class InspectTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.inspect"

    @property
    def name(self) -> str:
        return "computer.inspect"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "Inspect the UI structure via UI Automation. scope: {hwnd?|title?|title_contains?|pid?} "
            "selects the window (omit for the whole desktop root). max_depth/max_elements bound "
            "the serialized tree so it never overflows the model context."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "scope": {"type": "object"},
                "max_depth": {"type": "integer", "default": 6, "minimum": 1, "maximum": 20},
                "max_elements": {"type": "integer", "default": 100, "minimum": 1, "maximum": 1000},
            },
            "required": [],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            scope_params = dict(arguments.get("scope") or {})
            scope = engine.semantic.resolve_scope(scope_params)
            tree = await asyncio.to_thread(
                engine.uia.serialize_tree, scope,
                int(arguments.get("max_depth", 6)),
                int(arguments.get("max_elements", 100)),
            )
            return self._result(call_id, True, output=tree, human_readable="UI tree snapshot")
        except Exception as exc:
            return self._error(call_id, exc)