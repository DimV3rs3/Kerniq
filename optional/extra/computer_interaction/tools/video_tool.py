"""computer.video — frame sampling pipeline tool (spec part 3.6)."""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class VideoTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.video"

    @property
    def name(self) -> str:
        return "computer.video"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "Capture a timestamped frame sequence from the live desktop (frame sampling "
            "path; no LLM required). op=capture {duration?, fps?, display?, dir?} returns "
            "frame metadata with per-frame change fraction; ffmpeg muxing happens "
            "automatically when an ffmpeg binary is present."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["capture"]},
                "duration": {"type": "number", "default": 5, "minimum": 0.1, "maximum": 300},
                "fps": {"type": "number", "default": 2, "minimum": 0.1, "maximum": 30},
                "display": {"type": "integer", "default": -1},
                "dir": {"type": "string"},
            },
            "required": ["op"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            op = str(arguments.get("op", "capture"))
            if op != "capture":
                return self._result(call_id, False, error=f"VALIDATION: unknown op {op!r}",
                                    status="invalid_args")
            from pathlib import Path

            out_dir = arguments.get("dir")
            data = await engine.video_sample(
                duration=float(arguments.get("duration", 5)),
                fps=float(arguments.get("fps", 2)),
                display=int(arguments.get("display", -1)),
                output_dir=Path(out_dir) if out_dir else None,
            )
            return self._result(
                call_id, True, output=data,
                human_readable=f"{data['frame_count']} frame(s) sampled over "
                              f"{data['duration_seconds']}s",
            )
        except Exception as exc:
            return self._error(call_id, exc)