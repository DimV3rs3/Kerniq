"""Multi-agent plugin. Off by default. The main Kerniq model stays in charge."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from typing import Any

from Kerniq.interfaces.settings_schema import SettingField, SettingType, SettingsSchema
from Kerniq.plugins.base import Plugin, PluginContext
from Kerniq.plugins.manifest import PluginManifest


def _boot() -> None:
    parent = str(Path(__file__).resolve().parent.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)


_boot()


# --------------------------------------------------------------------------- #
#  Submodule loader — avoids relative import issues when Kerniq loads main.py #
#  via importlib.util.spec_from_file_location                                  #
# --------------------------------------------------------------------------- #

def _import_submodule(name: str):
    """Load a plugin submodule by dotted name relative to this package."""
    plug_dir = os.path.dirname(__file__)
    parts = name.split(".")
    path = os.path.join(plug_dir, *parts) + ".py"
    if not os.path.exists(path):
        raise ImportError(f"Submodule {name} not found at {path}")
    module_name = f"kerniq_plugin_multi_agent.{name}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot create spec for {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _spec_name(spec) -> str:
    if not isinstance(spec, dict):
        return ""
    fn = spec.get("function") if isinstance(spec.get("function"), dict) else None
    if fn and fn.get("name"):
        return str(fn.get("name"))
    return str(spec.get("name") or "")


class PluginImpl(Plugin):
    def __init__(self) -> None:
        self._context = None
        self._settings_override = None
        self._provider_factory = None
        self._manifest = PluginManifest(
            plugin_id="multi_agent",
            name="Multi-agent",
            version="0.1.13",
            api_version="1.0",
            manifest_version="1.0",
            entry_point="main.PluginImpl",
            description="Background workers for independent subtasks with dynamic task distribution and reliable model management.",
            capabilities=["tools"],
            author="Kerniq",
            license="MIT",
        )

    @property
    def manifest(self) -> PluginManifest:
        return self._manifest

    def contributions(self) -> list:
        return []

    def actions(self) -> list:
        return [{
            "id": "status",
            "label": "Resource monitor",
            "description": "Show CPU, memory, the queue, and the selected model.",
        }]

    def settings_schema(self) -> SettingsSchema:
        units = [
            {"value": "seconds", "label": "seconds"},
            {"value": "minutes", "label": "minutes"},
            {"value": "hours", "label": "hours"},
        ]
        strategy = [
            {"value": "keep", "label": "Keep the main model and fit the agents to it"},
            {"value": "swap", "label": "Unload the main model and load the agents"},
        ]
        return SettingsSchema(
            component_id="multi_agent",
            component_type="plugin",
            title="Multi-agent",
            translate=False,
            fields=[
                SettingField(
                    key="enabled",
                    label="Enabled",
                    type=SettingType.BOOL,
                    default=False,
                    description="Off by default. The main model does not see run_agents until this is on. If the command is still missing, restart Kerniq once.",
                ),
                SettingField(
                    key="model_strategy",
                    label="Model strategy",
                    type=SettingType.SELECT,
                    default="keep",
                    options=strategy,
                    group="strategy",
                    description="Keep: agents use the model from the Agent tab. Swap: that model is unloaded and the agents' model is loaded, then the main model comes back.",
                ),
                SettingField(
                    key="background_provider",
                    label="Provider",
                    type=SettingType.SELECT,
                    default="",
                    source="providers",
                    group="strategy",
                    description="Taken from Kerniq. Same as Agent uses the provider on the Agent tab. If it does not answer, set it up there.",
                ),
                SettingField(
                    key="background_model",
                    label="Model",
                    type=SettingType.SELECT,
                    default="",
                    source="models",
                    group="strategy",
                    description="Models reported by that provider. Same as Agent uses the model on the Agent tab.",
                ),
                SettingField(
                    key="worker_context",
                    label="Agent context",
                    type=SettingType.INT,
                    default=0,
                    minimum=0,
                    maximum=2000000,
                    group="agents",
                    description="Token window when a local model is loaded for the agents. 0 uses that model's maximum.",
                ),
                SettingField(
                    key="agent_iterations",
                    label="Agent iterations",
                    type=SettingType.INT,
                    default=15,
                    minimum=1,
                    maximum=100,
                    group="agents",
                    description="How many steps one agent may take. The model may pass max_iterations on a run_agents call to use a different number for that batch.",
                ),
                SettingField(
                    key="maximum_agents",
                    label="Maximum agents",
                    type=SettingType.INT,
                    default=2,
                    minimum=1,
                    maximum=32,
                    group="agents",
                    description="How many agents run at the same time. The plugin always runs them in parallel, up to this number and up to free memory.",
                ),
                SettingField(
                    key="max_queue",
                    label="Maximum queue",
                    type=SettingType.INT,
                    default=50,
                    minimum=1,
                    maximum=500,
                    group="agents",
                    description="How many tasks one run_agents call may carry.",
                ),
                SettingField(
                    key="retry_attempts",
                    label="Retry attempts",
                    type=SettingType.INT,
                    default=1,
                    minimum=0,
                    maximum=5,
                    group="agents",
                    description="Extra tries after a timeout or HTTP 429. The other agents keep going.",
                ),
                SettingField(
                    key="auto_scale",
                    label="Fit agents to free memory",
                    type=SettingType.BOOL,
                    default=True,
                    group="agents",
                    description="Lower how many agents run if memory fills up while the queue is going.",
                ),
                SettingField(
                    key="task_timeout",
                    label="Task timeout",
                    type=SettingType.INT,
                    default=3,
                    minimum=1,
                    maximum=999,
                    unit_key="task_timeout_unit",
                    group="timeouts",
                    description="How long one agent may run.",
                ),
                SettingField(key="task_timeout_unit", label="Task timeout unit", type=SettingType.SELECT, default="minutes", options=units, group="timeouts"),
                SettingField(
                    key="model_load_timeout",
                    label="Model load timeout",
                    type=SettingType.INT,
                    default=2,
                    minimum=1,
                    maximum=999,
                    unit_key="model_load_timeout_unit",
                    group="timeouts",
                    description="How long to wait while a local model loads.",
                ),
                SettingField(key="model_load_timeout_unit", label="Model load timeout unit", type=SettingType.SELECT, default="minutes", options=units, group="timeouts"),
                SettingField(
                    key="model_unload_timeout",
                    label="Model unload timeout",
                    type=SettingType.INT,
                    default=1,
                    minimum=1,
                    maximum=999,
                    unit_key="model_unload_timeout_unit",
                    group="timeouts",
                    description="How long to wait while a local model unloads.",
                ),
                SettingField(key="model_unload_timeout_unit", label="Model unload timeout unit", type=SettingType.SELECT, default="minutes", options=units, group="timeouts"),
                SettingField(
                    key="vram_limit_percent",
                    label="VRAM limit",
                    type=SettingType.INT,
                    default=90,
                    minimum=10,
                    maximum=100,
                    group="limits",
                    description="Do not start another local agent at or above this percent of video memory. NVIDIA, AMD, and Intel are measured when the driver reports them.",
                ),
                SettingField(
                    key="ram_limit_percent",
                    label="RAM limit",
                    type=SettingType.INT,
                    default=90,
                    minimum=10,
                    maximum=100,
                    group="limits",
                    description="Do not start another local agent at or above this percent of memory.",
                ),
                SettingField(
                    key="agent_tools_mode",
                    label="Agent tools scope",
                    type=SettingType.SELECT,
                    default="all",
                    options=[
                        {"value": "all", "label": "All tools — agents can write, run commands, and use everything"},
                        {"value": "read_only", "label": "Read-only — agents can only read files and use read-only tools"},
                    ],
                    group="limits",
                    description="When 'read_only', agents receive only tools with risk_level low/read_only/readonly plus run_agents. When 'all', agents receive every tool from the registry.",
                ),
            ],
        )

    def _state_dir(self):
        config = getattr(self._context, "config", None)
        state = getattr(getattr(config, "storage", None), "state_dir", None)
        return Path(state) if state else None

    def settings(self) -> dict[str, Any]:
        schema = self.settings_schema()
        if self._settings_override is not None:
            merged = schema.defaults()
            merged.update(self._settings_override)
            return merged
        state = self._state_dir()
        if state is None:
            return schema.defaults()
        from Kerniq.settings.component_store import ComponentSettingsStore
        return ComponentSettingsStore(state).load("plugin", "multi_agent", schema)

    def normalize_settings(self, values: dict[str, Any] | None = None) -> dict[str, Any]:
        raw = dict(values if values is not None else self.settings())
        out = dict(raw)
        for key in ("task_timeout", "model_load_timeout", "model_unload_timeout"):
            unit = str(out.get(f"{key}_unit") or "")
            try:
                number = float(out.get(key) or 0)
            except (TypeError, ValueError):
                number = 0.0
            if unit == "minutes":
                number *= 60
            elif unit == "hours":
                number *= 3600
            if unit and number > 0:
                out[key] = number
        out["parallel"] = True
        out["reload_main"] = True
        return out

    def batch_deadline_seconds(self, values: dict[str, Any] | None = None) -> float:
        """How long one run_agents call may take. Kerniq's generic tool limit is 120s and is not used."""
        settings = self.normalize_settings(values if values is not None else self.settings())

        def seconds(key: str, fallback: float) -> float:
            try:
                number = float(settings.get(key) or fallback)
            except (TypeError, ValueError):
                number = fallback
            if number != number or number < 1:
                return fallback
            return number

        try:
            retries = int(settings.get("retry_attempts") or 0)
        except (TypeError, ValueError):
            retries = 0
        retries = max(0, min(retries, 5))
        total = seconds("model_load_timeout", 120) + seconds("model_unload_timeout", 60)
        total += seconds("task_timeout", 180) * (retries + 1)
        return max(1.0, min(total, 6 * 3600))

    def is_enabled(self) -> bool:
        try:
            return bool(self.settings().get("enabled"))
        except Exception:
            return False

    def _offers_command(self) -> bool:
        """True only when this process actually registered the plugin command."""
        registry = getattr(self._context, "tool_registry", None)
        getter = getattr(registry, "get_tool", None)
        if not callable(getter):
            return False
        try:
            return getter("run_agents") is not None
        except Exception:
            return False

    def system_note(self, mode: str) -> str:
        """Tell the main model how to delegate. Kerniq does not know this text."""
        if not self.is_enabled() or not self._offers_command():
            return ""
        values = self.settings()
        try:
            slots = max(1, int(values.get("maximum_agents") or 1))
        except (TypeError, ValueError):
            slots = 1
        try:
            context = int(values.get("worker_context") or 0)
        except (TypeError, ValueError):
            context = 0
        if str(mode or "act").lower() == "plan":
            return (
                "MULTI-AGENT is on, but this is Plan mode. run_agents is not available. "
                "Research only. Do not start workers."
            )
        context_line = (
            f"Each agent context is {context} tokens."
            if context > 0
            else "Each agent uses that model's maximum context."
        )
        tools_scope = str(values.get("agent_tools_mode") or "all")
        if tools_scope == "read_only":
            tools_note = "Agent tools scope is read_only. Workers can only read files and use read-only tools. They cannot write, run commands, or modify the workspace."
        else:
            tools_note = "Agent tools scope is all. Workers can write, run commands, and use every tool from the registry."
        return (
            "MULTI-AGENT is on. You do not edit, create, delete, move, or unpack files, and you do not run the shell. "
            "Those tools are not available. Nothing starts until you call the tool run_agents. "
            f"Up to {slots} agents run at the same time. {context_line} "
            f"{tools_note} "
            "Put every task in that one call, in the tasks array. Do not call run_agents once per task. "
            "Tasks that do not list depends_on run together. A task with depends_on waits for those tasks. "
            "Do not put download, unpack, edit, and pack in one layer. Unpack depends on download. "
            "Edit depends on unpack. Pack depends on edit. Agents stay loaded between layers and take the next ready task. "
            "You may pass max_iterations to change how many steps each agent gets. "
            "Do not set read_only. Agents can download, unpack, create, and edit inside the workspace. "
            "You write system_prompt. Workers do not see this chat, so the prompt and each task must carry every fact they need. "
            "Workers already receive the Kerniq host line: operating system and shell. "
            "Do not tell them to use bash, tar, or a GitHub tar.gz archive when that line says Windows and PowerShell. "
            "Tell them to download https://codeload.github.com/OWNER/REPO/zip/refs/heads/BRANCH and to unpack with unzip. "
            "Tell them that python and pip are already the workspace venv. "
            "Do not tell them to run .kerniq-venv, Activate.ps1, sitecustomize, python -c, or Invoke-WebRequest. "
            "The install command is python -m pip install PACKAGE. "
            "On Windows, separate PowerShell commands with ; and never with &&. "
            "You keep the strategy. A worker that says success is not proof. "
            "Do not call run_agents for one small edit, one calculation, or one file."
        )

    def filter_model_tools(self, specs, mode: str, tools=None):
        """Act keeps read-only tools plus run_agents. Plan hides that command. Workers are not filtered."""
        if not self.is_enabled() or not self._offers_command():
            return specs
        blocked = {
            "write_file",
            "edit_file",
            "create_file",
            "delete_file",
            "move_file",
            "copy_file",
            "unzip",
            "zip",
            "rename_file",
            "create_directory",
            "run_command",
            "terminal",
            "git_commit",
            "update_plan",
            "mail_send",
            "mail_forward",
            "mail_delete",
            "mail_move",
            "mail_mark",
            "mail_download",
        }
        readonly = {"low", "read_only", "readonly"}
        plan = str(mode or "act").lower() == "plan"
        kept = []
        for spec in specs or []:
            name = _spec_name(spec)
            if plan:
                if name != "run_agents":
                    kept.append(spec)
                continue
            if name == "run_agents":
                kept.append(spec)
                continue
            if name in blocked:
                continue
            tool = (tools or {}).get(name)
            risk = str(getattr(tool, "risk_level", "medium") if tool is not None else "medium")
            if risk.lower() in readonly:
                kept.append(spec)
        return kept

    def apply_settings(self, values: dict[str, Any] | None) -> None:
        if isinstance(values, dict) and values:
            current = self.settings()
            current.update(values)
            self._settings_override = current

    async def initialize(self, context: PluginContext) -> bool:
        self._context = context
        state = self._state_dir()
        if state is not None:
            _session_bridge = _import_submodule("integration.session_bridge")
            _session_bridge.recover(state)
        return True

    async def shutdown(self) -> None:
        return None

    async def run_action(self, action_id: str, tool_context: Any) -> dict[str, Any]:
        if action_id != "status":
            raise ValueError(f"Unknown action {action_id}")
        _session_bridge = _import_submodule("integration.session_bridge")
        current_user_id = _session_bridge.current_user_id
        queue_counts = _session_bridge.queue_counts
        _providers_local = _import_submodule("providers.local")
        is_local = _providers_local.is_local
        _capacity_planner = _import_submodule("resources.capacity_planner")
        plan_capacity = _capacity_planner.plan_capacity
        _model_estimator = _import_submodule("resources.model_estimator")
        estimate_model = _model_estimator.estimate_model
        _monitor = _import_submodule("resources.monitor")
        format_report = _monitor.format_report
        snapshot = _monitor.snapshot

        settings = self.settings()
        if isinstance(tool_context, dict) and isinstance(tool_context.get("values"), dict):
            settings = {**settings, **tool_context["values"]}
        settings = self.normalize_settings(settings)
        snap = snapshot()
        model = str(settings.get("background_model") or "").strip()
        provider_id = str(settings.get("background_provider") or "").strip()
        local = is_local(provider_id) if provider_id else True
        estimate = estimate_model(model, int(settings.get("worker_context") or 0) or 8192) if model else None
        plan = plan_capacity(snap, settings, estimate, local=local, shared_instance=local) if estimate else None
        counts = queue_counts(self._state_dir(), current_user_id(tool_context))
        text = format_report(snap, settings, plan, counts)
        return {"summary": text, "monitor": snap, "capacity": plan.to_dict() if plan else None}
