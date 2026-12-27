"""Session trace. A separate plugin. It records what Kerniq does and does not change it."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

from Kerniq.interfaces.settings_schema import SettingField, SettingType, SettingsSchema
from Kerniq.plugins.base import Plugin, PluginContext
from Kerniq.plugins.manifest import PluginManifest


def _engine():
    name = "kerniq_session_trace_engine"
    cached = sys.modules.get(name)
    if cached is not None:
        return cached
    path = Path(__file__).resolve().parent / "engine.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("session trace engine is missing")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class PluginImpl(Plugin):
    def __init__(self) -> None:
        self._context = None
        self._manifest = PluginManifest(
            plugin_id="session_trace",
            name="Session trace",
            version="1.0.0",
            api_version="1.0",
            manifest_version="1.0",
            entry_point="main.PluginImpl",
            description=(
                "Writes a detailed JSONL log of model calls, tool calls, policy decisions, "
                "and background-agent steps. It does not change how Kerniq or any other plugin behaves. "
                "After a run stops, use Copy log into workspace and download session-trace.jsonl."
            ),
            capabilities=[],
            author="Kerniq",
            license="MIT",
        )

    @property
    def manifest(self) -> PluginManifest:
        return self._manifest

    def settings_schema(self) -> SettingsSchema:
        return SettingsSchema(
            component_id="session_trace",
            component_type="plugin",
            title="Session trace",
            translate=False,
            fields=[
                SettingField(
                    key="enabled",
                    label="Enabled",
                    type=SettingType.BOOL,
                    default=True,
                    description="On by default. While this is on, Kerniq appends the session log. Turn it off when you no longer need the trace.",
                ),
                SettingField(
                    key="detail",
                    label="Detail",
                    type=SettingType.SELECT,
                    default="detailed",
                    options=[
                        {"value": "compact", "label": "Compact"},
                        {"value": "detailed", "label": "Detailed"},
                        {"value": "full", "label": "Full messages"},
                    ],
                    group="log",
                    description="Detailed keeps tool arguments, model limits, and the newest messages. Full repeats every message body and grows much faster.",
                ),
                SettingField(
                    key="log_file",
                    label="Log file",
                    type=SettingType.PATH,
                    default="",
                    group="log",
                    description="Empty uses state/session-trace/trace.jsonl. A full path writes there instead. The log is appended, not replaced.",
                ),
            ],
        )

    def _state_dir(self):
        config = getattr(self._context, "config", None)
        state = getattr(getattr(config, "storage", None), "state_dir", None)
        return Path(state) if state else None

    def _values(self) -> dict[str, Any]:
        schema = self.settings_schema()
        state = self._state_dir()
        if state is None:
            return schema.defaults()
        try:
            from Kerniq.settings.component_store import ComponentSettingsStore

            return ComponentSettingsStore(state).load("plugin", "session_trace", schema)
        except Exception:
            return schema.defaults()

    def apply_settings(self, values: dict[str, Any]) -> None:
        if self._context is None:
            return
        _engine().configure(values, self._context, Path(__file__).resolve().parent)

    def actions(self) -> list:
        return [{
            "id": "copy_log",
            "label": "Copy log into workspace",
            "description": "Copy trace.jsonl into the workspace root after the run has stopped.",
        }]

    async def run_action(self, action_id: str, tool_context: Any) -> dict[str, Any]:
        if action_id != "copy_log":
            raise ValueError(f"Unknown action {action_id}")
        engine = _engine()
        if self._context is not None:
            values = self._values()
            if isinstance(tool_context, dict) and isinstance(tool_context.get("values"), dict):
                values = {**values, **tool_context["values"]}
            engine.configure(values, self._context, Path(__file__).resolve().parent)
        workspace = "."
        if isinstance(tool_context, dict):
            workspace = str(tool_context.get("workspace") or ".")
        return engine.copy_log(workspace)

    async def initialize(self, context: PluginContext) -> bool:
        self._context = context
        _engine().install(context, self._values(), Path(__file__).resolve().parent)
        return True

    async def shutdown(self) -> None:
        return None
