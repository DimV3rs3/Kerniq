"""computer.ocr and computer.vision — perception tools (spec part 3.4/3.5)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class OcrTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.ocr"

    @property
    def name(self) -> str:
        return "computer.ocr"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "Recognize text in an image via Windows.Media.Ocr. source: {path} for a file, "
            "or {capture: true} to screenshot the desktop first. Optional language (e.g. 'ru'). "
            "Returns text, lines and word bounding boxes."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Image file to OCR."},
                "capture": {"type": "boolean", "default": False,
                            "description": "Capture the desktop and OCR it."},
                "display": {"type": "integer", "default": -1},
                "language": {"type": "string"},
            },
            "required": [],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            from cie.perception.ocr import is_available

            if not is_available():
                return self._result(
                    call_id, False,
                    error="OCR_UNAVAILABLE: install winrt-Windows.Media.Ocr",
                    status="error",
                )
            path = arguments.get("path")
            if not path and arguments.get("capture"):
                meta = await asyncio.to_thread(
                    engine.screenshots.capture_display,
                    int(arguments.get("display", -1)), None, "png",
                )
                path = meta.path
            if not path:
                return self._result(call_id, False,
                                    error="VALIDATION: provide 'path' or 'capture: true'",
                                    status="invalid_args")
            language = arguments.get("language")
            result = await engine.ocr.recognize_file(path, language=language)
            data = result.to_dict()
            preview = (data["text"] or "")[:300]
            return self._result(
                call_id, True, output=data,
                human_readable=f"OCR: {len(data['lines'])} line(s). {preview}",
            )
        except Exception as exc:
            return self._error(call_id, exc)


class VisionTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.vision"

    @property
    def name(self) -> str:
        return "computer.vision"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "Describe an image with a vision-capable model routed through the CIE Model "
            "Router (capability-verified). op=describe {path?|capture?, prompt?}; "
            "op=compare {a, b, threshold?} — local pixel comparison without any LLM."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["describe", "compare"]},
                "path": {"type": "string"},
                "capture": {"type": "boolean", "default": False},
                "display": {"type": "integer", "default": -1},
                "prompt": {"type": "string"},
                "a": {"type": "string"},
                "b": {"type": "string"},
                "threshold": {"type": "number", "default": 0.0},
            },
            "required": ["op"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            op = str(arguments.get("op", ""))
            if op == "compare":
                a = arguments.get("a")
                b = arguments.get("b")
                if not a or not b:
                    return self._result(call_id, False,
                                        error="VALIDATION: 'a' and 'b' paths required",
                                        status="invalid_args")
                data = await asyncio.to_thread(
                    engine.vision.compare_images, a, b,
                    float(arguments.get("threshold", 0.0)),
                )
                return self._result(call_id, True, output=data,
                                    human_readable=f"changed_fraction={data.get('changed_fraction')}")
            if op == "describe":
                if not engine.vision.is_available():
                    return self._result(
                        call_id, False,
                        error="VISION_UNAVAILABLE: no vision-capable model registered",
                        status="error",
                    )
                path = arguments.get("path")
                if not path and arguments.get("capture"):
                    meta = await asyncio.to_thread(
                        engine.screenshots.capture_display,
                        int(arguments.get("display", -1)), None, "png",
                    )
                    path = meta.path
                if not path:
                    return self._result(call_id, False,
                                        error="VALIDATION: provide 'path' or 'capture: true'",
                                        status="invalid_args")
                result = await engine.vision.describe(
                    path,
                    prompt=str(arguments.get("prompt")
                               or "Describe what you see. Be concise and factual."),
                )
                data = result.to_dict()
                return self._result(
                    call_id, True, output=data,
                    human_readable=(data["description"] or "")[:300],
                )
            return self._result(call_id, False, error=f"VALIDATION: unknown op {op!r}",
                                status="invalid_args")
        except Exception as exc:
            return self._error(call_id, exc)