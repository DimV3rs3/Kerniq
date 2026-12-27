"""The only model command this plugin adds: run_agents. Hidden while the plugin is off."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from Kerniq.interfaces.tools import Tool, ToolResult

_PARENT = str(Path(__file__).resolve().parents[1].parent)
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

_DESCRIPTION = (
    "Run background agents. Nothing starts until you call this once. "
    "Put every task in this one call, in tasks. Do not call this tool once per task. "
    "Tasks without depends_on run at the same time, up to the agent limit named in the system prompt. "
    "A task with depends_on waits until those tasks finish. Do not put download, unpack, edit, and pack in one layer. "
    "Unpack depends on download. Edit depends on unpack. Pack depends on edit. "
    "You may pass max_iterations to change how many steps each agent gets for this batch. "
    "You write system_prompt. That text is the only system prompt the agents see. "
    "They do not see the chat. Put every fact they need in system_prompt and in each task. "
    "Each task needs goal and instructions. Do not set read_only. "
    "Agents can download, unpack, create, and edit inside the workspace. "
    "Do not use this for one small edit, one calculation, or one file. "
    "An agent saying success is not proof; you check the files. "
    "This tool is not available in Plan mode. When Multi-agent is on, you do not edit files yourself."
)


def _err(tool: Tool, context: Any, text: str) -> ToolResult:
    return ToolResult(
        tool_call_id=getattr(context, "last_tool_call_id", "unknown"),
        tool_id=tool.tool_id,
        status="error",
        success=False,
        output={"error": text},
        human_readable=text,
        error="MULTI_AGENT",
    )


class RunAgentsTool(Tool):
    def __init__(self, plugin: Any) -> None:
        self._plugin = plugin
        self._include_in_plan = False
        self.cfg_timeout_from_settings = True

    @property
    def cfg_default_timeout(self) -> float:
        try:
            return float(self._plugin.batch_deadline_seconds())
        except Exception:
            return 1800.0

    @property
    def cfg_timeout_ceiling(self) -> float:
        return self.cfg_default_timeout

    @property
    def tool_id(self) -> str:
        return "run_agents"

    @property
    def name(self) -> str:
        return "run_agents"

    @property
    def description(self) -> str:
        return _DESCRIPTION

    @property
    def risk_level(self) -> str:
        return "medium"

    @property
    def category(self) -> str:
        return "agents"

    @property
    def display_phrase(self) -> str:
        return "agent runs"

    @property
    def agent_visible(self) -> bool:
        try:
            return bool(self._plugin.is_enabled())
        except Exception:
            return False

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "system_prompt": {
                    "type": "string",
                    "description": "System prompt for the agents. You write it. Required. They do not see the chat.",
                },
                "goal": {"type": "string", "description": "One line for the whole job. Agents see this, not the chat."},
                "max_iterations": {
                    "type": "integer",
                    "description": "Steps each agent may take for this batch. Omit it to use the plugin setting.",
                },
                "from_plan": {"type": "boolean", "description": "Use plan rows you already marked delegate. Still does not invent a split."},
                "tasks": {
                    "type": "array",
                    "description": "Explicit briefs. Required unless from_plan finds rows you marked.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "task_id": {"type": "string"},
                            "goal": {"type": "string"},
                            "instructions": {"type": "string"},
                            "files": {"type": "array", "items": {"type": "string"}},
                            "depends_on": {"type": "array", "items": {"type": "string"}},
                            "read_only": {
                                "type": "boolean",
                                "description": "Leave this unset. Agents can change the workspace. Setting it does not block workspace writes.",
                            },
                            "priority": {"type": "integer"},
                            "materials": {"type": "string"},
                            "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["goal", "instructions"],
                    },
                },
            },
            "required": ["system_prompt", "tasks"],
        }

    async def execute(self, arguments: dict[str, Any], context: Any) -> ToolResult:
        plugin = self._plugin
        if not plugin.is_enabled():
            return _err(self, context, "Multi-agent is off. Nothing ran. Turn it on in the plugin settings. If this command is missing, restart Kerniq once.")
        settings = plugin.normalize_settings(plugin.settings())
        arguments = arguments or {}
        system_prompt = str(arguments.get("system_prompt") or "").strip()
        if not system_prompt:
            return _err(self, context, "Pass system_prompt. You write the system prompt for the agents. Nothing started.")
        strategy = str(settings.get("model_strategy") or "keep")
        model = str(settings.get("background_model") or "").strip()
        if strategy == "swap" and not model:
            return _err(self, context, "Pick the agents' model in Multi-agent settings. Nothing started.")
        if strategy != "swap":
            # Keep uses the chat model that is already loaded. Do not invent an id.
            model = ""
        raw_tasks = arguments.get("tasks")
        if not raw_tasks and arguments.get("from_plan"):
            from multi_agent.integration.act_mode import delegated_briefs
            raw_tasks = delegated_briefs(context, goal=str(arguments.get("goal") or ""))
        if not raw_tasks:
            return _err(self, context, "Pass tasks. Each one needs a goal and instructions. The plugin does not split the chat for you.")
        try:
            limit = int(settings.get("max_queue") or 50)
        except (TypeError, ValueError):
            limit = 50
        if isinstance(raw_tasks, list) and len(raw_tasks) > limit:
            return _err(self, context, f"The queue limit is {limit}. Send a smaller batch.")
        parent_id = str(getattr(context, "task_id", "") or uuid4())
        from multi_agent.core.task_graph import TaskGraphError, validate_graph
        from multi_agent.core.task_manager import normalize_tasks
        try:
            tasks = normalize_tasks(raw_tasks, parent_id)
            validate_graph(tasks)
        except (TaskGraphError, ValueError, TypeError) as exc:
            return _err(self, context, str(exc))
        try:
            provider, provider_id, main_model = self._open_provider(settings, model)
        except Exception as exc:
            return _err(self, context, "The provider did not answer. Open the Agent tab in Kerniq and set it up there. Nothing started. " + str(exc))
        # NOTE: Do NOT override `model` here when strategy is "keep". The orchestrator's
        # `_maybe_swap()` already sets provider.model correctly for both modes. Overriding
        # it here would point generation back to the main model and break agent routing.
        chosen = arguments.get("max_iterations")
        if chosen not in (None, ""):
            try:
                settings = dict(settings)
                settings["agent_iterations"] = max(1, int(chosen))
            except (TypeError, ValueError):
                return _err(self, context, "max_iterations must be a positive number. Nothing started.")
        return await self._run(context, settings, tasks, provider, provider_id, main_model, model, str(arguments.get("goal") or ""), system_prompt)

    def _open_provider(self, settings: dict[str, Any], model: str):
        factory = getattr(self._plugin, "_provider_factory", None)
        if callable(factory):
            opened = factory(settings=settings, model=model)
            if isinstance(opened, tuple):
                return opened
            provider_id = str(getattr(opened, "provider_id", "") or settings.get("background_provider") or "")
            main_model = str(getattr(opened, "main_model", "") or "")
            return opened, provider_id, main_model
        from multi_agent.providers.base import open_provider
        from Kerniq.settings.loader import SettingsProvider
        from Kerniq.settings.ui_store import UiSettingsStore
        config = getattr(getattr(self._plugin, "_context", None), "config", None) or SettingsProvider().config
        state = config.storage.state_dir
        ui = UiSettingsStore(state).load()
        provider_id = str(settings.get("background_provider") or "").strip() or str(getattr(getattr(ui, "api", None), "provider", "") or "")
        main_model = str(getattr(getattr(ui, "api", None), "model", "") or "")
        timeout = max(
            float(settings.get("model_load_timeout") or 120),
            float(settings.get("model_unload_timeout") or 60),
            float(settings.get("task_timeout") or 180),
        )
        provider = open_provider(provider_id, ui, config, model, timeout)
        return provider, provider_id, main_model

    async def _run(self, context, settings, tasks, provider, provider_id, main_model, model, goal, system_prompt):
        import asyncio
        from multi_agent.core.orchestrator import run_delegation
        from multi_agent.core.result_manager import render
        from multi_agent.integration.session_bridge import current_user_id, save_parent
        from Kerniq.security.policy import SecurityPolicy

        user_id = current_user_id(context)
        parent_id = tasks[0].parent_id
        session_id = getattr(context, "session_id", None) or uuid4()
        state = self._plugin._state_dir()
        meta = getattr(context, "metadata", None)
        if isinstance(meta, dict):
            meta["multi_agent"] = {"parent_id": parent_id, "user_id": user_id, "session_id": str(session_id)}
        cancel = asyncio.Event()
        if getattr(context, "cancelled", False):
            cancel.set()

        def persist(live, status: str) -> None:
            if state is None:
                return
            save_parent(state, user_id, {
                "parent_id": parent_id,
                "user_id": user_id,
                "session_id": str(session_id),
                "goal": goal,
                "status": status,
                "model": model,
                "tasks": [task.to_dict() for task in live],
            })

        workspace = getattr(context, "workspace", None) or "."
        registry = getattr(getattr(self._plugin, "_context", None), "tool_registry", None)
        policy = self._live_policy(registry) or self._policy(workspace)
        budget = dict(settings)
        rounds, tokens = self._kerniq_budget(budget)
        budget["max_rounds"] = rounds
        if tokens > 0:
            budget["max_tokens"] = tokens
        else:
            budget.pop("max_tokens", None)
        meta = getattr(context, "metadata", None) or {}
        chat_model = str(meta.get("chat_model") or main_model or "").strip()
        try:
            report = await run_delegation(
                tasks,
                budget,
                provider=provider,
                provider_id=provider_id,
                main_model=chat_model,
                background_model=model,
                goal=goal,
                registry=registry,
                policy=policy,
                session_id=session_id,
                cancel=cancel,
                persist=persist,
                slots_override=settings.get("_slots"),
                system_prompt=system_prompt,
                workspace=str(workspace or "."),
            )
        except Exception as exc:
            return _err(self, context, f"Background run failed: {exc}")
        persist(tasks, report.get("status") or "finished")
        text = render(report)
        ok = report.get("status") in ("completed", "partial")
        return ToolResult(
            tool_call_id=getattr(context, "last_tool_call_id", "unknown"),
            tool_id=self.tool_id,
            status="success" if ok else "error",
            success=ok,
            output=report,
            human_readable=text,
            error=None if ok else "MULTI_AGENT",
        )

    def _kerniq_budget(self, settings: dict[str, Any] | None = None) -> tuple[int, int]:
        """Plugin iterations first, then Kerniq's. 0 tokens means do not invent a 4096 cap."""
        rounds = 15
        tokens = 0
        raw_plugin = (settings or {}).get("agent_iterations")
        if raw_plugin:
            try:
                rounds = max(1, int(raw_plugin))
            except (TypeError, ValueError):
                rounds = 15
        try:
            from Kerniq.settings.ui_store import UiSettingsStore
            state = self._plugin._state_dir()
            if state is None:
                return rounds, tokens
            agent = getattr(UiSettingsStore(state).load(), "agent", None)
            if not raw_plugin:
                raw_rounds = getattr(agent, "max_iterations", None)
                if raw_rounds:
                    rounds = max(1, int(raw_rounds))
            raw_tokens = getattr(agent, "max_tokens", None)
            if raw_tokens:
                tokens = max(1, int(raw_tokens))
        except Exception:
            return rounds, tokens
        return rounds, tokens

    def _live_policy(self, registry):
        """The policy Kerniq already built for this run, including Auto-approve."""
        if registry is None or not hasattr(registry, "list_tools"):
            return None
        try:
            listed = list(registry.list_tools() or [])
        except Exception:
            return None
        for tool in listed:
            policy = getattr(tool, "_security_policy", None)
            if policy is not None:
                return policy
        return None

    def _policy(self, workspace: str):
        from Kerniq.security.policy import SecurityPolicy
        try:
            config = getattr(getattr(self._plugin, "_context", None), "config", None)
            security = getattr(config, "security", None)
            server_on = bool(getattr(getattr(config, "server", None), "enabled", False))
            host = False
            auto = getattr(security, "auto_approve_up_to", "low") if security is not None else "low"
            commands = list(getattr(security, "disallowed_terminal_commands", []) or []) if security is not None else []
            require = bool(getattr(security, "require_approval_for_high_risk", True)) if security is not None else True
            network = bool(getattr(security, "allow_terminal_network", False)) if security is not None else False
            use_venv = True
            from Kerniq.settings.ui_store import UiSettingsStore
            state = self._plugin._state_dir()
            if state is not None:
                ui = UiSettingsStore(state).load()
                chosen = getattr(getattr(ui, "chat", None), "auto_approve_up_to", None)
                if chosen:
                    auto = chosen
                host = bool(getattr(getattr(ui, "agent", None), "host_freedom", False)) and not server_on
                if server_on:
                    use_venv = True
                    if str(auto).strip().lower() == "all":
                        auto = "low"
                else:
                    use_venv = bool(getattr(getattr(ui, "agent", None), "use_venv", True))
            policy = SecurityPolicy(
                Path(workspace or "."),
                disallowed_commands=commands,
                require_approval_for_high_risk=require,
                allow_terminal_network=network,
                auto_approve_up_to=auto,
                host_freedom=host,
            )
            policy.use_venv = use_venv
            return policy
        except Exception:
            return SecurityPolicy(Path(workspace or "."))


def create_tools(plugin):
    return [RunAgentsTool(plugin)]
