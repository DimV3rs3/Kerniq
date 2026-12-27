"""computer.get_capabilities — introspection of the CIE surface (spec part 8.4)."""

from __future__ import annotations

from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase

CONTRACT_VERSION = "1.0"


class GetCapabilitiesTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.get_capabilities"

    @property
    def name(self) -> str:
        return "computer.get_capabilities"

    @property
    def risk_level(self) -> str:
        return "low"

    @property
    def description(self) -> str:
        return (
            "Describe what CIE can currently do: autonomy mode, emergency-stop state, "
            "available executors (mouse/keyboard/clipboard/processes/windows), UIA "
            "availability, OCR/Vision/Video backends, configured models, contract version."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            from cie.perception.uia import is_available as uia_available

            data: Dict[str, Any] = {
                "contract_version": CONTRACT_VERSION,
                "autonomy_mode": engine.policy.mode.value,
                "emergency_stop": engine.emergency.triggered,
                "native_backend": bool(getattr(engine, "native", None)),
                "executors": {
                    "mouse": True,
                    "keyboard": True,
                    "clipboard": True,
                    "processes": True,
                    "windows": True,
                    "semantic_uia": uia_available(),
                },
                "limits": {
                    "max_actions_per_task": engine.config.max_actions_per_task,
                    "default_action_timeout": engine.config.default_action_timeout,
                },
                "sessions_active": len(engine.sessions.list()),
            }
            # Model layer (stage 6) may attach a registry summary.
            router = getattr(engine, "model_router", None)
            if router is not None:
                data["models"] = router.summary()
            ocr = getattr(engine, "ocr", None)
            if ocr is not None:
                data["ocr"] = {"backend": ocr.backend_name(), "available": ocr.is_available()}
            vision = getattr(engine, "vision", None)
            if vision is not None:
                data["vision"] = {"available": vision.is_available()}
            video = getattr(engine, "video", None)
            if video is not None:
                data["video"] = {"available": video.is_available()}
            return self._result(
                call_id, True, output=data,
                human_readable=f"CIE capabilities: mode={data['autonomy_mode']}, "
                              f"uia={data['executors']['semantic_uia']}",
            )
        except Exception as exc:
            return self._error(call_id, exc)