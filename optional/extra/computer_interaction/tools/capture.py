"""computer.capture — screenshot tool."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class CaptureTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.capture"

    @property
    def name(self) -> str:
        return "computer.capture"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "Capture a screenshot. display=-1 captures the whole virtual desktop; "
            "display>=0 captures that monitor. Returns the saved file path and metadata "
            "(screenshot_id, size, revision)."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "display": {"type": "integer", "default": -1, "description": "-1 = virtual desktop, >=0 = monitor index."},
                "path": {"type": "string", "description": "Optional output file path (.png or .bmp)."},
                "format": {"type": "string", "enum": ["auto", "png", "bmp"], "default": "auto"},
            },
            "required": [],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            display = int(arguments.get("display", -1))
            path = arguments.get("path")
            fmt = str(arguments.get("format", "auto"))
            meta = await asyncio.to_thread(
                self.engine.screenshots.capture_display, display, None, fmt
            )
            if path:
                target = Path(str(path))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(Path(meta.path).read_bytes())
                meta.path = str(target)
            return self._result(
                call_id, True, output=meta.to_dict(),
                human_readable=f"Screenshot saved: {meta.path} ({meta.width}x{meta.height})",
            )
        except Exception as exc:
            return self._error(call_id, exc)