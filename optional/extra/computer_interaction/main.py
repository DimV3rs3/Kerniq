"""Plugin entry point for the Computer Interaction Engine.

The Win32 layer is Windows-only; on other platforms the plugin loads with an
explicit "unavailable" status instead of crashing core startup.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any, Dict, Optional

from Kerniq.plugins.base import Plugin, PluginContext
from Kerniq.interfaces.settings_schema import SettingsSchema, SettingField, SettingType

logger = logging.getLogger(__name__)

# Make the plugin-local ``cie`` package importable without polluting the
# global namespace with ambiguous top-level names.
_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)


class PluginImpl(Plugin):
    """CIE plugin: second execution kernel for Kerniq."""

    plugin_id = "computer_interaction"

    def __init__(self) -> None:
        self._context: Optional[PluginContext] = None
        self._engine = None
        self._engine_error: Optional[str] = None

    @property
    def manifest(self) -> Any:
        return None  # filled by manager; not needed at runtime

    @property
    def engine(self):
        return self._engine

    async def initialize(self, context: PluginContext) -> bool:
        self._context = context
        state_dir = None
        try:
            storage = getattr(context.config, "storage", None)
            state_dir = getattr(storage, "state_dir", None)
        except Exception:
            state_dir = None
        self._panel = None
        try:
            from cie.engine import CIEEngine

            self._engine = CIEEngine(state_dir=state_dir)
            logger.info("CIE engine initialized (autonomy=%s)", self._engine.config.autonomy_mode)
            self._start_panel()
            return True
        except Exception as exc:
            self._engine_error = f"{type(exc).__name__}: {exc}"
            logger.warning("CIE engine unavailable: %s", self._engine_error)
            # Plugin still loads: tools report a clear error instead of failing init.
            return True

    def _start_panel(self) -> None:
        """Start the localhost control panel unless disabled by settings."""
        try:
            if not getattr(self._engine.config, "webui_enabled", True):
                return
            from cie.webui.server import PanelServer

            self._panel = PanelServer(
                self._engine,
                host=str(self._engine.config.webui_host),
                port=int(self._engine.config.webui_port),
            )
            port = self._panel.start()
            logger.info("CIE panel at http://%s:%d", self._engine.config.webui_host, port)
        except Exception:
            # The panel is a convenience; its failure must not break the plugin.
            logger.exception("CIE panel failed to start")
            self._panel = None

    async def shutdown(self) -> None:
        if self._panel is not None:
            try:
                self._panel.stop()
            except Exception:
                logger.exception("CIE panel stop failed")
            self._panel = None
        if self._engine is not None:
            try:
                self._engine.shutdown()
            except Exception:
                logger.exception("CIE shutdown failed")
        logger.info("CIE plugin shut down")

    def actions(self) -> list:
        """Shell buttons (spec: a shell may display plugin actions)."""
        return [
            {"id": "cie_emergency_stop", "label": "CIE: Emergency stop",
             "description": "Trigger the CIE emergency stop (releases held input)."},
            {"id": "cie_panel", "label": "CIE: Open panel",
             "description": "Open the local CIE control panel."},
        ]

    async def run_action(self, action_id: str, tool_context: Any) -> Dict[str, Any]:
        if self._engine is None:
            return {"ok": False, "error": "CIE engine unavailable"}
        if action_id == "cie_emergency_stop":
            self._engine.emergency.trigger("shell action")
            return {"ok": True, "emergency_stop": True}
        if action_id == "cie_panel":
            host = self._engine.config.webui_host
            port = self._engine.config.webui_port
            return {"ok": True, "url": f"http://{host}:{port}"}
        return {"ok": False, "error": f"unknown action: {action_id}"}

    def settings_schema(self) -> SettingsSchema:
        return SettingsSchema(
            component_id="computer_interaction",
            component_type="plugin",
            title="Computer Interaction Engine",
            fields=[
                SettingField(
                    key="autonomy_mode",
                    label="Autonomy mode",
                    type=SettingType.STRING,
                    default="assisted",
                    description="observer | assisted | autonomous",
                ),
                SettingField(
                    key="max_actions_per_task",
                    label="Max actions per task",
                    type=SettingType.INT,
                    default=100,
                    minimum=1,
                ),
                SettingField(
                    key="default_action_timeout",
                    label="Default action timeout (s)",
                    type=SettingType.FLOAT,
                    default=30.0,
                    minimum=1,
                    maximum=600,
                ),
                SettingField(
                    key="approval_timeout",
                    label="Approval timeout (s)",
                    type=SettingType.FLOAT,
                    default=300.0,
                    minimum=10,
                    maximum=3600,
                ),
                SettingField(
                    key="screenshot_dir",
                    label="Screenshot directory (empty = state dir)",
                    type=SettingType.STRING,
                    default="",
                ),
                SettingField(
                    key="audit_enabled",
                    label="Audit log",
                    type=SettingType.BOOL,
                    default=True,
                ),
                SettingField(
                    key="webui_enabled",
                    label="CIE panel",
                    type=SettingType.BOOL,
                    default=True,
                    description="Serve the local CIE control panel (localhost).",
                ),
                SettingField(
                    key="native_execution",
                    label="Native execution backend (C# runtime)",
                    type=SettingType.BOOL,
                    default=False,
                    description=(
                        "Route physical input (mouse/keyboard/clipboard) through the "
                        "C# Windows runtime process over IPC. Falls back to in-process "
                        "executors automatically when the runtime is unavailable."
                    ),
                ),
                SettingField(
                    key="native_exe",
                    label="Native runtime executable path (empty = auto)",
                    type=SettingType.STRING,
                    default="",
                ),
                SettingField(
                    key="webui_host",
                    label="CIE panel host",
                    type=SettingType.STRING,
                    default="127.0.0.1",
                ),
                SettingField(
                    key="webui_port",
                    label="CIE panel port",
                    type=SettingType.INT,
                    default=8790,
                    minimum=1,
                    maximum=65535,
                ),
            ],
        )

    def apply_settings(self, values: Dict[str, Any]) -> None:
        if self._engine is None or not values:
            return
        try:
            self._engine.update_config(values)
            logger.info("CIE settings applied: %s", sorted(values))
        except Exception as exc:
            logger.error("CIE settings rejected: %s", exc)

    def system_note(self, mode: str) -> str:
        if self._engine is None:
            return "CIE unavailable: Win32 execution layer is Windows-only."
        return (
            "CIE is active. Use computer.* tools to interact with the desktop: "
            "computer.get_state for windows/displays, computer.capture for screenshots, "
            "computer.act for input/actions, computer.stop for emergency stop."
        )