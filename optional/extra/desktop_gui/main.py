"""Desktop GUI plugin: a native Tkinter window for Kerniq.

No browser, no web_ui, no HTTP. The window runs the agent in-process
(``bridge.AgentBridge`` builds the same stack the CLI builds for
``kerniq run``) and renders streaming tokens with append-only Tk text, so
typing stays smooth even during long generations.

Sibling modules are loaded by file path with unique sys.modules names, the
same way the language-sandbox plugin loads its runtime.
"""

from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from Kerniq.interfaces.settings_schema import SettingField, SettingType, SettingsSchema
from Kerniq.plugins.base import Plugin, PluginContext
from Kerniq.plugins.manifest import PluginManifest

PLUGIN_ID = "desktop_gui"


def _load_sibling(name: str):
    path = Path(__file__).resolve().parent / f"{name}.py"
    module_name = f"kerniq_desktop_gui_{name}"
    cached = sys.modules.get(module_name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"desktop_gui {name}.py is missing")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


class PluginImpl(Plugin):
    def __init__(self) -> None:
        self._context: Any = None
        self._thread: Optional[threading.Thread] = None
        self._bridge: Any = None
        self.cfg_theme = "dark"
        self.cfg_font_size = 10
        self._manifest = PluginManifest(
            plugin_id=PLUGIN_ID,
            name="Desktop GUI",
            version="0.1.1",
            api_version="1.0",
            entry_point="main.PluginImpl",
            description=(
                "Native desktop window for Kerniq (Tkinter): in-process agent chat "
                "with token streaming. No browser, no web_ui, no HTTP."
            ),
            capabilities=["ui"],
            author="DimVerse with Kerniq",
            license="MIT",
        )

    @property
    def manifest(self) -> PluginManifest:
        return self._manifest

    # ----- settings --------------------------------------------------------
    def settings_schema(self) -> Optional[SettingsSchema]:
        return SettingsSchema(
            component_id=PLUGIN_ID,
            component_type="plugin",
            title="Desktop GUI",
            translate=False,
            fields=[
                SettingField(
                    key="theme",
                    label="Theme",
                    type=SettingType.SELECT,
                    default="dark",
                    options=[
                        {"value": "dark", "label": "Dark"},
                        {"value": "light", "label": "Light"},
                    ],
                ),
                SettingField(
                    key="font_size",
                    label="Font size",
                    type=SettingType.INT,
                    default=10,
                    minimum=8,
                    maximum=24,
                ),
            ],
        )

    def apply_settings(self, values: Dict[str, Any]) -> None:
        if not values:
            return
        if values.get("theme"):
            self.cfg_theme = str(values["theme"])
        if values.get("font_size"):
            try:
                self.cfg_font_size = int(values["font_size"])
            except (TypeError, ValueError):
                pass

    # ----- actions -----------------------------------------------------------
    def actions(self) -> list:
        return [
            {
                "id": "open_desktop",
                "label": "Open desktop window",
                "description": "Opens the native Kerniq desktop window (Tkinter). No browser involved.",
            }
        ]

    async def run_action(self, action_id: str, tool_context: Any) -> Dict[str, Any]:
        if action_id == "open_desktop":
            return self.open_desktop()
        raise ValueError(f"Plugin has no action {action_id}")

    def open_desktop(self) -> Dict[str, Any]:
        """Open (or focus) the native window on its own thread."""
        thread = self._thread
        if thread is not None and thread.is_alive():
            return {"ok": True, "mode": "already-open"}
        try:
            import tkinter  # noqa: F401
        except Exception:
            return {
                "ok": False,
                "error": "Tkinter is not available. On Debian/Ubuntu: sudo apt install python3-tk",
            }
        try:
            bridge_mod = _load_sibling("bridge")
            gui_mod = _load_sibling("gui")
            bridge = bridge_mod.AgentBridge()
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        self._bridge = bridge

        def _run() -> None:
            try:
                gui_mod.open_window(bridge, theme=self.cfg_theme, font_size=self.cfg_font_size)
            except Exception as exc:  # pragma: no cover - GUI thread
                if self._context is not None and getattr(self._context, "logger", None):
                    self._context.logger.error("Desktop window failed: %s", exc)
            finally:
                self._thread = None

        self._thread = threading.Thread(target=_run, daemon=True, name="kerniq-desktop-gui")
        self._thread.start()
        return {"ok": True, "mode": "native", "workspace": str(bridge.workspace)}

    # ----- lifecycle -------------------------------------------------------------
    async def initialize(self, context: PluginContext) -> bool:
        self._context = context
        if context.logger:
            context.logger.info("Desktop GUI plugin initialized (native Tkinter window)")
        return True

    async def shutdown(self) -> None:
        bridge = self._bridge
        if bridge is not None:
            try:
                bridge.cancel()
            except Exception:
                pass
        self._thread = None