"""AI Agent Platform CLI."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import Optional
from uuid import UUID

from Kerniq.bootstrap import (
    ensure_dependencies,
    format_bootstrap_report,
    install_plugin_dependencies,
    check_plugin_dependencies
)
from Kerniq.core.agent import Agent
from Kerniq.models.factory import build_provider
from Kerniq.models.catalog import provider_ids
from Kerniq.models.providers.lm_studio import LMStudioProvider
from Kerniq.models.system_info import collect_system_info, recommend_for_lm_studio
from Kerniq.tools.registry import ToolRegistry
from Kerniq.tools.settings import ToolSettingsStore
from Kerniq.assembly import build_tool_registry
from Kerniq.settings.loader import SettingsProvider
from Kerniq.core.verifier import BasicVerifier
from Kerniq.storage.json_store import JsonStorage
from Kerniq.persistence.manager import SessionManager
from Kerniq.mcp.server import MCPServerAdapter
from Kerniq.plugins.manager import PluginManager
from Kerniq.devtools.paths import anchored_dir, find_plugins_dirs, find_project_root
from Kerniq.plugins.base import PluginContext

# Import plugin dependencies management functions
from Kerniq.interfaces_runtime.cli.dependencies import (
    cmd_deps_check,
    cmd_deps_install
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


async def maybe_auto_update(argv: Optional[list] = None) -> Optional[int]:
    """Check once, in the background for a long command. Restart only if something installed.

    Skipped for uninstall, the manual update command, and help. A second check
    in the same process is skipped. Settings decide Kerniq and plugins separately.
    """
    import os
    import sys
    if os.environ.get("KERNIQ_NO_AUTO_UPDATE", "").strip().lower() in {"1", "true", "yes"}:
        return None
    if os.environ.get("KERNIQ_UPDATING") == "1":
        return None
    args = list(argv) if argv is not None else sys.argv[1:]
    if not args:
        return None
    if args[0] in {"uninstall", "remove", "update", "upgrade", "--help", "-h", "--version"}:
        return None
    from Kerniq.devtools.update_check import maintain

    long_running = args[0] in {"server", "run"} or (args[0] == "plugins" and "ui" in args)
    if long_running:
        import threading
        threading.Thread(target=maintain, name="kerniq-update", daemon=True).start()
        return None
    try:
        await asyncio.to_thread(maintain)
    except Exception:
        return None
    return None



def _plugin_list_flags(config, plugin_id: str) -> dict:
    try:
        from Kerniq.settings.component_store import ComponentSettingsStore

        store = ComponentSettingsStore(config.storage.state_dir)
        data = store.load("plugin", plugin_id)
        if not isinstance(data, dict):
            return {"enabled": True, "listed": True}
        return {
            "enabled": data.get("enabled", True) is not False,
            "listed": data.get("listed", True) is not False,
        }
    except Exception:
        return {"enabled": True, "listed": True}


def _apply_ui_log_level():
    """Use Web UI plugin log_level when running plugins ui (default: warning)."""
    try:
        from Kerniq.settings.component_store import ComponentSettingsStore
        from Kerniq.settings.loader import SettingsProvider
        from Kerniq.interfaces.settings_schema import SettingsSchema, SettingField, SettingType
        store = ComponentSettingsStore(SettingsProvider().config.storage.state_dir)
        # minimal schema for key
        sch = SettingsSchema(
            component_id="plugin_web_ui",
            component_type="plugin",
            title="Web UI",
            fields=[SettingField(key="log_level", label="log", type=SettingType.SELECT, default="warning")],
        )
        vals = store.load("plugin", "plugin_web_ui", sch) or {}
        lvl = str(vals.get("log_level") or "warning").upper()
        level = getattr(logging, lvl, logging.WARNING)
        logging.getLogger().setLevel(level)
        for name in ("httpx", "httpcore", "Kerniq", "plugin", "plugin.web_ui", "cli", "Kerniq.models.providers.lm_studio"):
            logging.getLogger(name).setLevel(level)
    except Exception:
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)

def _quiet_mcp_logs(state_dir: Path) -> None:
    """LM Studio shows MCP stderr as errors. INFO goes to a file, not stderr."""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in list(root.handlers):
        if isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler):
            handler.setLevel(logging.ERROR)
    try:
        folder = Path(state_dir)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "mcp.log"
        if not any(isinstance(handler, logging.FileHandler) and getattr(handler, "baseFilename", "") == str(path) for handler in root.handlers):
            handle = logging.FileHandler(path, encoding="utf-8")
            handle.setLevel(logging.INFO)
            handle.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)-5s %(name)s: %(message)s", datefmt="%H:%M:%S")
            )
            root.addHandler(handle)
    except Exception:
        logger.debug("MCP file log was not created", exc_info=True)
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


logger = logging.getLogger("cli")


def _config_path(config, root) -> Path:
    """Path of the platform config file that holds [[mcp.servers]]."""
    try:
        from Kerniq.settings.loader import SettingsProvider

        return Path(SettingsProvider().config_path)
    except Exception:
        if root is not None:
            return Path(root) / "state" / "platform.toml"
        return Path("state") / "platform.toml"


def _build_registry(config, workspace: Path, tool_settings_store: ToolSettingsStore):
    del tool_settings_store
    return build_tool_registry(
        workspace,
        config=config,
        state_dir=config.storage.state_dir,
        auto_approve_up_to=getattr(config.security, "auto_approve_up_to", "low"),
    )


async def run_agent(args: argparse.Namespace, config) -> int:
    from Kerniq.core.runtime_flow import (
        act_followup_task,
        apply_runtime,
        attach_compactor,
        handoff_archive,
        plan_research_record,
        open_plan_items,
        probe_context_limit,
        route_mode,
        strip_draft,
        system_prompt_from_settings,
        use_model_for_mode,
    )
    from Kerniq.settings.ui_store import UiSettingsStore

    ui = UiSettingsStore(anchored_dir(config.storage.state_dir)).load()
    raw_ws = Path(args.workspace or ui.agent.workspace or str(config.application.workspace_root))
    workspace_path = raw_ws.expanduser().resolve() if raw_ws.is_absolute() else anchored_dir(raw_ws)
    workspace_path.mkdir(parents=True, exist_ok=True)
    ceiling = getattr(ui.chat, "auto_approve_up_to", None) or getattr(
        config.security, "auto_approve_up_to", "low"
    )
    freedom = bool(getattr(ui.agent, "host_freedom", False)) and not bool(
        getattr(config.server, "enabled", False)
    )
    registry, policy = build_tool_registry(
        workspace_path,
        config=config,
        state_dir=config.storage.state_dir,
        auto_approve_up_to=ceiling,
        host_freedom=freedom,
    )
    if bool(getattr(config.server, "enabled", False)):
        policy.use_venv = True
    else:
        policy.use_venv = bool(getattr(ui.agent, "use_venv", True))

    provider_name = args.provider or ui.api.provider or config.models.default_provider
    timeout = float(ui.agent.timeout_seconds or getattr(config.runtime, "timeout_seconds", None) or 600)
    try:
        provider = build_provider(
            provider_name,
            api=ui.api,
            config=config,
            timeout=timeout,
        )
    except Exception as exc:
        logger.error("Cannot build provider %s: %s", provider_name, exc)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if provider_name not in ("mock", "mock_provider"):
        if not await provider.check_connection():
            if provider_name == "lm_studio" and not args.provider and ui.api.provider == "lm_studio":
                logger.warning("LM Studio not reachable – falling back to mock")
                from Kerniq.models.providers.mock import MockProvider
                provider = MockProvider()
                provider_name = "mock"
            else:
                print(
                    f"ERROR: provider '{provider_name}' is not reachable. "
                    "Check the key, URL, or CLI path.",
                    file=sys.stderr,
                )
                return 1

    agent = Agent(provider, registry)
    agent.orchestrator.security_policy = policy
    agent.orchestrator.verifier = BasicVerifier(check_files=list(getattr(args, "expect_file", None) or []))
    agent.orchestrator.provider_retries = int(config.runtime.retry_limit or 0)
    apply_runtime(agent.orchestrator, ui)
    await attach_compactor(agent.orchestrator, config)
    model_for_window = str(ui.api.model or getattr(args, "model", "") or "").strip()
    if not model_for_window and hasattr(provider, "resolve_auto_model"):
        try:
            model_for_window = str(await provider.resolve_auto_model() or "")
        except Exception:
            model_for_window = ""
    window = await probe_context_limit(provider, model_for_window)
    from Kerniq.core.runtime_flow import clamp_output_tokens

    agent.orchestrator.context_limit = window
    agent.orchestrator.model_context_limit = int(window or 0)
    agent.orchestrator.user_output_cap = ui.api.max_tokens
    cap = clamp_output_tokens(ui.api.max_tokens, window)
    agent.orchestrator.generation_options = agent.orchestrator.generation_options.model_copy(
        update={"max_tokens": cap}
    )
    from Kerniq.interfaces.approvals import ConsoleApprovalProvider
    agent.orchestrator.approval_provider = ConsoleApprovalProvider()

    storage = JsonStorage(anchored_dir(config.storage.sessions_dir))
    sessions = SessionManager(storage)

    def _checkpoint(ctx):
        transcript = (ctx.metadata or {}).get("transcript") or [
            m.model_dump(mode="json") for m in ctx.messages
        ]
        sessions.save_task_sync(
            session_id=ctx.session_id,
            task_id=ctx.task_id,
            goal=ctx.goal,
            status=str((ctx.metadata or {}).get("outcome") or "running"),
            result="",
            workspace=str(workspace_path),
            messages=transcript,
            metadata={"provider": provider_name, "outcome": (ctx.metadata or {}).get("outcome")},
        )

    agent.orchestrator.on_progress = _checkpoint
    visible = registry.agent_tools() if hasattr(registry, "agent_tools") else registry.list_tools()
    system = system_prompt_from_settings(ui, [t.name for t in visible])
    lang = ui.chat.response_language or "auto"
    mode = str(ui.chat.agent_mode or "act").lower()
    if mode not in ("plan", "act"):
        mode = "act"
    if ui.chat.mode_auto:
        mode = await route_mode(
            provider,
            args.task,
            compose_plan=bool(getattr(agent.orchestrator, "compose_plan", False)),
        )
    auto_act = bool(ui.chat.auto_act_after_plan)
    switched = await use_model_for_mode(provider, ui.api, mode)
    if switched:
        print(f"Could not load the {mode} model: {switched}", file=sys.stderr)
    print(f"Provider: {provider_name} | Model: {getattr(provider, 'model', None) or ui.api.model or '(auto)'} | Workspace: {workspace_path}")
    print(f"Mode: {mode} | Tools: {[t.name for t in visible]}")
    result = await agent.run(
        args.task,
        workspace=str(workspace_path),
        system_prompt=system,
        response_language=lang,
        agent_mode=mode,
        plan_handoff=bool(mode == "plan" and auto_act),
    )
    outcome = ""
    if agent.last_context is not None:
        outcome = str((agent.last_context.metadata or {}).get("outcome") or "")
    failed = outcome in {
        "provider_error", "verification_failed", "tool_loop", "content_loop",
        "empty_response", "max_iterations",
    }
    if mode == "plan" and auto_act and not failed and not open_plan_items(agent.last_context):
        print("Plan finished. Starting Act with a fresh iteration budget.")
        switched = await use_model_for_mode(provider, ui.api, "act")
        if switched:
            print(f"Could not load the act model: {switched}", file=sys.stderr)
        draft = plan_research_record(
            agent.last_context.messages if agent.last_context is not None else [],
            result if isinstance(result, str) else "",
        )
        research = handoff_archive(agent.last_context)
        act_system = (system or "") + "\n\n" + act_followup_task(
            args.task, draft, max_iterations=agent.orchestrator.max_iterations
        )
        result = await agent.run(
            args.task,
            workspace=str(workspace_path),
            system_prompt=act_system,
            response_language=lang,
            agent_mode="act",
            plan_archive=research or None,
            plan_gate=False,
        )
        if agent.last_context is not None:
            outcome = str((agent.last_context.metadata or {}).get("outcome") or "")
    elif mode == "plan" and not auto_act and isinstance(result, str):
        result = strip_draft(result)
    ctx = agent.last_context
    if ctx is not None:
        transcript = (ctx.metadata or {}).get("transcript") or [
            m.model_dump(mode="json") for m in ctx.messages
        ]
        await sessions.save_task(
            session_id=ctx.session_id,
            task_id=ctx.task_id,
            goal=ctx.goal,
            status=str((ctx.metadata or {}).get("outcome") or "unknown"),
            result=result,
            workspace=str(workspace_path),
            messages=transcript,
            metadata={
                "outcome": (ctx.metadata or {}).get("outcome"),
                "provider": provider_name,
            },
        )
    print(f"\nAgent Result:\n{result}")
    return 0


async def cmd_doctor(config) -> int:
    print("=== Agent Platform Doctor ===")
    report = ensure_dependencies(auto_install=config.application.auto_install_deps)
    print(format_bootstrap_report(report))

    sysinfo = collect_system_info()
    print("\n--- System ---")
    for k, v in sysinfo.to_dict().items():
        print(f"  {k}: {v}")

    ls_cfg = config.models.providers.get("lm_studio", {})
    ls = LMStudioProvider(
        base_url=ls_cfg.get("base_url", "http://localhost:1234"),
        api_key=ls_cfg.get("api_key"),
        model=ls_cfg.get("model") or config.models.default_model or None,
    )
    print("\n--- LM Studio ---")
    health = await ls.health_report()
    print(f"  Host: {health.get('host') or health.get('base_url')}")
    print(f"  Models URL: {health.get('models_url')}")
    print(f"  Chat URL: {health.get('chat_url')}")
    print(f"  Auth token set: {health.get('auth')}")
    print(f"  Reachable: {health['reachable']}")
    if health.get("models"):
        print(f"  Models ({len(health['models'])}):")
        for m in health["models"]:
            print(f"    - {m.get('id')}")
    if health.get("error"):
        print(f"  Error: {health['error']}")
    if health.get("hint"):
        print(f"  Hint: {health['hint']}")

    rec = recommend_for_lm_studio(sysinfo, health.get("models") or [])
    print("\n--- Recommendations ---")
    print(f"  Size hint: {rec['size_hint']}")
    if rec.get("preferred_model"):
        print(f"  Preferred model: {rec['preferred_model']}")
    for line in rec["recommendations"]:
        print(f"  • {line}")

    store = ToolSettingsStore(config.storage.state_dir)
    ts = store.settings
    print("\n--- Tool settings ---")
    print(
        f"  fs={ts.fs_enabled} terminal={ts.terminal_enabled} "
        f"web_search={ts.web_search_enabled} fetch_url={ts.fetch_url_enabled}"
    )
    print(f"  state file: {store.path}")
    print(f"\nWorkspace: {config.application.workspace_root}")
    print(f"Default provider: {config.models.default_provider}")
    print("Doctor finished.")
    return 0 if report.ok else 1


async def async_main(argv: Optional[list] = None) -> int:
    from Kerniq.devtools.paths import pin_process_root

    pin_process_root()
    parser = argparse.ArgumentParser(description="AI Agent Platform CLI")
    parser.add_argument("--version", action="store_true")
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="Run an agent task")
    run_parser.add_argument("--task", type=str, required=True)
    run_parser.add_argument("--workspace", type=str)
    run_parser.add_argument("--provider", type=str, help="Provider id (kerniq models list)")
    run_parser.add_argument(
        "--server",
        default=None,
        help="Remote Kerniq address, for example http://10.0.0.8:8765. Required on another PC.",
    )
    run_parser.add_argument(
        "--api-key",
        default=None,
        help="API key for --server. The key does not replace the address.",
    )

    subparsers.add_parser("doctor", help="System health, deps, LM Studio")

    config_parser = subparsers.add_parser("config")
    config_sub = config_parser.add_subparsers(dest="action")
    config_sub.add_parser("validate")

    model_parser = subparsers.add_parser("models")
    model_parser.add_argument("action", choices=["list", "check", "loaded", "load", "unload-all"])
    model_parser.add_argument("--model", default=None, help="Model key for load")
    model_parser.add_argument("--alongside", action="store_true", help="Load next to the models already in memory")
    model_parser.add_argument("--unload", action="store_true", help="Unload idle models, then load this one")

    tool_parser = subparsers.add_parser("tools")
    tool_sub = tool_parser.add_subparsers(dest="action")
    tool_sub.add_parser("list")
    tool_sub.add_parser("settings")
    set_parser = tool_sub.add_parser("set")
    set_parser.add_argument("key")
    set_parser.add_argument("value")

    plugin_parser = subparsers.add_parser("plugins")
    plugin_sub = plugin_parser.add_subparsers(dest="action")
    plugin_sub.add_parser("list")
    plugin_sub.add_parser("validate")
    plugin_sub.add_parser("updates", help="Show which installed plugins have a newer version")
    plugin_defaults = plugin_sub.add_parser(
        "install-defaults",
        help="Copy the four base plugins from optional/base into plugins/",
    )
    plugin_defaults.add_argument(
        "--force",
        action="store_true",
        help="Replace already installed standard plugins",
    )
    plugin_deps_check = plugin_sub.add_parser("dependencies-check", help="Check plugin dependencies")
    plugin_deps_check.add_argument("plugin", help="Plugin name to check")
    plugin_deps_install = plugin_sub.add_parser("dependencies-install", help="Install missing plugin dependencies")
    plugin_deps_install.add_argument("plugin", help="Plugin name to install dependencies for")
    plugin_deps = plugin_sub.add_parser("dependencies", help="Manage plugin dependencies (check/install)")
    plugin_deps_sub = plugin_deps.add_subparsers(dest="dep_action")
    plugin_deps_sub.add_parser("check", help="Check if plugin dependencies are installed")
    plugin_deps_sub.add_parser("install", help="Install missing dependencies for a plugin")
    plugin_deps_sub.add_parser("all", help="Check/install dependencies for all plugins")
    plugin_check = plugin_sub.add_parser("check", help="Check that a folder is a standalone Kerniq plugin")
    plugin_check.add_argument("path")
    plugin_install = plugin_sub.add_parser("install", help="Install a plugin from GitHub or from a folder")
    plugin_install.add_argument("repo", nargs="?", default=None, help="owner/repo or a GitHub URL")
    plugin_install.add_argument("--path", default=None, help="Install this folder instead of a GitHub repo")
    plugin_install.add_argument("--force", action="store_true", help="Replace an installed copy")
    plugin_remove = plugin_sub.add_parser("remove", help="Remove an installed add-on plugin")
    plugin_remove.add_argument("name")
    plugin_remove.add_argument("--yes", action="store_true")
    plugin_set = plugin_sub.add_parser("set", help="Set one plugin value: plugins set ID -s name value")
    plugin_set.add_argument("plugin_id")
    plugin_set.add_argument(
        "-s", "--set",
        dest="settings",
        nargs=2,
        action="append",
        metavar=("NAME", "VALUE"),
        help="Setting name and value. Repeat -s for more than one. Invalid values are refused.",
    )
    ui_parser = plugin_sub.add_parser("ui")
    ui_parser.add_argument("--host", default=None)
    ui_parser.add_argument("--port", type=int, default=None)
    ui_parser.add_argument(
        "--background",
        action="store_true",
        help="On Linux, start the UI in the background and return. Log: logs/ui.log",
    )
    ui_parser.add_argument(
        "-s", "--set",
        dest="settings",
        nargs=2,
        action="append",
        metavar=("NAME", "VALUE"),
        help="Save a Web UI setting before the server starts, for example -s host 0.0.0.0",
    )

    session_parser = subparsers.add_parser("sessions")
    session_sub = session_parser.add_subparsers(dest="action")
    session_sub.add_parser("list")
    show_session = session_sub.add_parser("show")
    show_session.add_argument("id", type=str)

    server_parser = subparsers.add_parser("server", help="Server mode address, storage, and API key")
    server_sub = server_parser.add_subparsers(dest="action")
    server_sub.add_parser("show", help="Show bind, storage, and whether an API key exists")
    server_key = server_sub.add_parser("key", help="Print the API key a remote console must send")
    server_key.add_argument("--rotate", action="store_true", help="Replace the current API key")
    server_sub.add_parser("init", help="Database, UI port, user folders, and the optional Linux account.")
    server_debug = server_sub.add_parser("debug", help="Admin UI unlock. Host freedom stays off.")
    server_debug.add_argument("switch", nargs="?", default="status", choices=["on", "off", "status"])
    server_db = server_sub.add_parser("db", help="Create a MySQL database and save its URL")
    server_db.add_argument("--host", default="127.0.0.1")
    server_db.add_argument("--port", type=int, default=3306)
    server_db.add_argument("--user", default="")
    server_db.add_argument("--password", default="")
    server_db.add_argument("--name", default="kerniq")
    server_set = server_sub.add_parser(
        "set",
        help="Set users-root, quota-gb, or model-url. Run this on the server, not in the browser.",
    )
    server_set.add_argument("key", choices=["users-root", "quota-gb", "model-url"])
    server_set.add_argument("value")

    settings_parser = subparsers.add_parser("settings", help="Manage component settings")
    settings_sub = settings_parser.add_subparsers(dest="action")
    settings_sub.add_parser("reset", help="Reset tool/plugin settings to defaults")
    settings_sub.add_parser("show", help="Show the shared settings file")
    settings_set = settings_sub.add_parser(
        "set",
        help="Set one shared setting: settings set agent.max_iterations 20",
    )
    settings_set.add_argument("key", help="section.name, for example api.model or chat.mode_auto")
    settings_set.add_argument("value", help="Use null to clear an optional number such as api.max_tokens")
    lang_list = settings_sub.add_parser("languages", help="List response languages")
    lang_set = settings_sub.add_parser("language", help="Get/set response language (english name or code)")
    lang_set.add_argument("value", nargs="?", default=None, help="e.g. Russian, ru, English, auto")

    mcp_parser = subparsers.add_parser("mcp", help="MCP client/server")
    mcp_sub = mcp_parser.add_subparsers(dest="action")
    mcp_sub.add_parser("validate", help="Check MCP SDK and config")
    mcp_servers = mcp_sub.add_parser(
        "servers",
        help="Manage external MCP servers ([[mcp.servers]] in the platform config)",
    )
    mcp_srv_sub = mcp_servers.add_subparsers(dest="server_action")
    srv_list = mcp_srv_sub.add_parser("list", help="List configured external MCP servers")
    srv_list.add_argument("--probe", action="store_true",
                          help="Connect to each server and report live tool counts")
    srv_add = mcp_srv_sub.add_parser("add", help="Add (or replace) an external MCP server")
    srv_add.add_argument("name")
    srv_add.add_argument("--command", default=None, help="Executable for a stdio server")
    srv_add.add_argument("--args", nargs="*", default=[], help="Arguments for the command")
    srv_add.add_argument("--env", action="append", default=None,
                         help="Environment variable K=V (repeatable)")
    srv_add.add_argument("--url", default=None, help="URL for a streamable-HTTP server")
    srv_rm = mcp_srv_sub.add_parser("remove", help="Remove an external MCP server")
    srv_rm.add_argument("name")
    mcp_serve = mcp_sub.add_parser("serve", help="Run MCP server on stdio")
    mcp_serve.add_argument(
        "--workspace",
        type=str,
        default=None,
        help="Workspace root for tool execution (default: config workspace)",
    )
    mcp_sub.add_parser(
        "install",
        help="Write a portable MCP client config for this machine (and LM Studio if present)",
    )

    def _package_flags(parser: argparse.ArgumentParser, *, check: bool) -> None:
        parser.add_argument("-y", "--yes", action="store_true", help="Install without asking")
        parser.add_argument("--repo", default="DimV3rs3/Kerniq", help="GitHub owner/repo for Kerniq")
        scope = parser.add_mutually_exclusive_group()
        scope.add_argument("-a", "--all", action="store_true", help="Kerniq first, then installed plugins")
        scope.add_argument("-p", "--plugin", metavar="PLUGIN", help="Only this plugin")
        if check:
            parser.add_argument(
                "--check",
                action="store_true",
                help="Exit 2 when something newer exists. Still does not install.",
            )

    update_parser = subparsers.add_parser(
        "update",
        help="Check for a newer Kerniq release. Does not install it",
    )
    _package_flags(update_parser, check=True)
    upgrade_parser = subparsers.add_parser(
        "upgrade",
        help="Install a newer release and restart Kerniq",
    )
    _package_flags(upgrade_parser, check=False)

    autostart_parser = subparsers.add_parser(
        "autostart",
        help="Start the Web UI in the background at the next sign-in",
    )
    autostart_sub = autostart_parser.add_subparsers(dest="action")
    autostart_sub.add_parser("on", help="Enable the sign-in entry. Does not start a second server now")
    autostart_sub.add_parser("off", help="Remove the sign-in entry")
    autostart_sub.add_parser("status", help="Show whether autostart is on")

    un_parser = subparsers.add_parser(
        "uninstall",
        aliases=["remove"],
        help="Uninstall Kerniq from this Python env (pip + console script cleanup)",
    )
    un_parser.add_argument(
        "--yes", "-y",
        action="store_true",
        help="Confirm uninstall without interactive prompt",
    )
    un_parser.add_argument(
        "--purge",
        action="store_true",
        help="Also delete local sessions/logs/state and __pycache__ under project root",
    )
    un_parser.add_argument(
        "--wipe-project",
        action="store_true",
        help="Also permanently delete the Kerniq project source tree(s) from disk",
    )
    un_parser.add_argument(
        "--deferred",
        action="store_true",
        help=argparse.SUPPRESS,  # internal: spawned after kerniq.exe exits
    )

    args = parser.parse_args(argv)

    if args.version or args.command is None:
        from Kerniq import __version__
        if args.version:
            print(__version__)
            return 0
        parser.print_help()
        return 0

    if args.command in ("uninstall", "remove"):
        from Kerniq.devtools.uninstall import uninstall as do_uninstall
        return do_uninstall(
            purge=bool(getattr(args, "purge", False)),
            wipe_project=bool(getattr(args, "wipe_project", False)),
            yes=bool(getattr(args, "yes", False)),
            deferred=bool(getattr(args, "deferred", False)),
        )

    if args.command == "repair":
        from Kerniq.devtools.repair import repair as do_repair
        report = do_repair()
        print(report.summary())
        return 1 if report.errors else 0

    # Soft auto-update (skip uninstall/update itself)
    await maybe_auto_update(argv)

    try:
        config = SettingsProvider().config
    except Exception as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        return 1

    ui_launch = args.command == "plugins" and getattr(args, "action", None) == "ui"
    if not ui_launch:
        try:
            from Kerniq.storage.binding import maybe_ask

            maybe_ask(config.storage.state_dir)
        except Exception:
            logger.debug("database prompt skipped", exc_info=True)
    if config.application.auto_install_deps and args.command in ("run", "doctor", "plugins") and not ui_launch:
        ensure_dependencies(auto_install=True)

    if not (args.command == "mcp" and getattr(args, "action", None) == "serve"):
        try:
            from Kerniq.mcp.launch import write_local_mcp_config

            write_local_mcp_config(
                Path(config.application.workspace_root),
                anchored_dir(config.storage.state_dir),
            )
        except Exception as exc:
            logger.debug("mcp config not written: %s", exc)

    storage = JsonStorage(anchored_dir(config.storage.sessions_dir))
    sm = SessionManager(storage)
    tool_store = ToolSettingsStore(anchored_dir(config.storage.state_dir))

    def plugin_ctx_factory():
        return PluginContext(
            logger=logging.getLogger("plugin"),
            config=config,
            event_bus=None,
            tool_registry=ToolRegistry(),
        )

    pm = PluginManager(context_factory=plugin_ctx_factory)

    if args.command in ("update", "upgrade"):
        from Kerniq.devtools.update_check import run_packages

        return await run_packages(
            action=args.command,
            yes=bool(getattr(args, "yes", False)),
            all_targets=bool(getattr(args, "all", False)),
            plugin=getattr(args, "plugin", None),
            repo=getattr(args, "repo", None) or "DimV3rs3/Kerniq",
            strict_check=bool(getattr(args, "check", False)),
        )

    if args.command == "autostart":
        from Kerniq.devtools.autostart import configure, current

        root = find_project_root() or Path.cwd()
        action = getattr(args, "action", None)
        if action == "on":
            info = configure(True, project=root)
        elif action == "off":
            info = configure(False, project=root)
        elif action == "status":
            info = current(project=root)
        else:
            autostart_parser.print_help()
            return 0
        print(info["message"])
        if info.get("path"):
            print(info["path"])
        return 0 if info.get("ok", True) else 1

    if args.command == "run":
        import os

        remote = (getattr(args, "server", None) or os.environ.get("KERNIQ_SERVER") or "").strip()
        key = (getattr(args, "api_key", None) or os.environ.get("KERNIQ_API_KEY") or "").strip()
        if remote or getattr(args, "api_key", None):
            from Kerniq.server.remote import run_remote

            return await run_remote(remote, key, args.task or "", args.workspace)
        return await run_agent(args, config)
    if args.command == "doctor":
        return await cmd_doctor(config)
    if args.command == "config":
        if args.action == "validate":
            print("Configuration is valid.")
            print(f"  default_provider={config.models.default_provider}")
            print(f"  workspace={config.application.workspace_root}")
            print(f"  auto_install_deps={config.application.auto_install_deps}")
            return 0
        print("Usage: config validate")
        return 1
    if args.command == "models":
        if args.action == "list":
            print("Providers:")
            for pid in provider_ids():
                mark = " (default)" if pid == config.models.default_provider else ""
                print(f"  - {pid}{mark}")
            print("Tools are loaded from discovered packs, not a hardcoded list in the CLI.")
            ls_cfg = config.models.providers.get("lm_studio", {})
            ls = LMStudioProvider(
                base_url=ls_cfg.get("base_url", "http://localhost:1234"),
                model=ls_cfg.get("model") or config.models.default_model or None,
            )
            if await ls.check_connection():
                models = await ls.list_models()
                print(f"LM Studio models ({len(models)}):")
                for m in models:
                    print(f"  - {m.get('id')}")
            else:
                print("LM Studio: unreachable")
            return 0
        if args.action == "check":
            return await cmd_doctor(config)
        ls_cfg = config.models.providers.get("lm_studio", {})
        ls = LMStudioProvider(
            base_url=ls_cfg.get("base_url", "http://localhost:1234"),
            model=ls_cfg.get("model") or config.models.default_model or None,
            timeout=float(ls_cfg.get("timeout", config.runtime.timeout_seconds or 600)),
        )
        if args.action == "loaded":
            loaded = await ls.loaded_instances()
            if not loaded:
                print("No models loaded")
            for item in loaded:
                print(f"  {item.get('model')}  instance={item.get('instance_id') or item.get('id')}")
            return 0
        if args.action == "unload-all":
            res = await ls.unload_all()
            print(f"Unloaded: {len(res)}")
            return 0
        if args.action == "load":
            from Kerniq.models.load_policy import plan_model_load
            from Kerniq.settings.ui_store import UiSettingsStore

            ui = UiSettingsStore(config.storage.state_dir).load()
            model = args.model or ui.api.model or ls_cfg.get("model") or config.models.default_model
            if not model:
                print("Specify --model")
                return 1
            loaded = await ls.loaded_instances()
            loaded_ids = [str(item.get("model") or item.get("id") or "").strip() for item in loaded]
            loaded_ids = [item for item in loaded_ids if item]
            plan = plan_model_load(str(model), loaded_ids, busy=False)
            choice = ""
            if args.alongside:
                choice = "alongside"
            elif args.unload:
                choice = "unload"
            if plan.status == "foreign" and not choice:
                print(plan.prompt())
                for item in loaded_ids:
                    print(f"  {item}")
                print("Choose:")
                for index, item in enumerate(plan.choices, start=1):
                    print(f"  {index}. {item.label}")
                if not sys.stdin.isatty():
                    print("Pass --alongside or --unload. A non-interactive shell does not guess.")
                    return 2
                answer = input("> ").strip()
                picked = None
                if answer.isdigit() and 1 <= int(answer) <= len(plan.choices):
                    picked = plan.choices[int(answer) - 1]
                else:
                    for item in plan.choices:
                        if answer == item.id or answer.lower() == item.label.lower():
                            picked = item
                            break
                if picked is None or picked.id == "cancel":
                    print("Cancelled.")
                    return 2
                choice = picked.id
            if choice == "unload":
                from Kerniq.models.identity import same_model

                for mid in loaded_ids:
                    if not same_model(mid, str(model)):
                        await ls.unload_model_instances(mid)
            print(f"Loading {model}...")
            res = await ls.load_model(str(model))
            print(res)
            return 0
    if args.command == "tools":
        if args.action == "list":
            ws = Path(config.application.workspace_root)
            reg, _ = _build_registry(config, ws, tool_store)
            for t in reg.list_tools():
                if getattr(t, "user_hidden", False):
                    continue
                phrase = getattr(t, "display_phrase", "") or "calls"
                print(f"  {t.name:22} {phrase}")
            return 0
        if args.action == "settings":
            ts = tool_store.settings
            for k, v in ts.model_dump().items():
                print(f"  {k} = {v}")
            print(f"\nSaved at: {tool_store.path}")
            return 0
        if args.action == "set":
            key, value = args.key, args.value
            if value.lower() in ("true", "1", "yes"):
                parsed: object = True
            elif value.lower() in ("false", "0", "no"):
                parsed = False
            else:
                try:
                    parsed = int(value)
                except ValueError:
                    try:
                        parsed = float(value)
                    except ValueError:
                        parsed = value
            tool_store.update(**{key: parsed})
            print(f"Updated {key} = {parsed}")
            return 0
    if args.command == "plugins":
        plugin_dirs = find_plugins_dirs()
        if args.action in ("check", "install", "remove", "updates"):
            from Kerniq.plugins.distribution import (
                check_updates,
                inspect_plugin,
                install_github,
                install_tree,
                remove_plugin,
            )

            dest = plugin_dirs[0] if plugin_dirs else Path("plugins")
            if args.action == "check":
                report = inspect_plugin(args.path)
                if report.get("kit"):
                    print(f"{report.get('plugin_id')} is part of the Kerniq kit, not a separate plugin.")
                elif report.get("standalone"):
                    print(f"OK {report.get('plugin_id')} {report.get('version')} – standalone plugin.")
                else:
                    print("Not a standalone plugin.")
                for err in report.get("errors") or []:
                    print(f"  {err}")
                return 0 if report.get("ok") else 1
            if args.action == "install":
                if args.path:
                    result = install_tree(args.path, force=bool(args.force), plugins_dir=dest)
                elif args.repo:
                    result = install_github(args.repo, force=bool(args.force), plugins_dir=dest)
                else:
                    print("Give owner/repo or --path FOLDER.", file=sys.stderr)
                    return 1
                print(result.get("message") or result.get("error") or result)
                return 0 if result.get("ok") else 1
            if args.action == "remove":
                result = remove_plugin(args.name, confirm=bool(args.yes), plugins_dir=dest)
                print(result.get("message") or result.get("error") or result)
                return 0 if result.get("ok") else 1
            for row in check_updates(dest):
                if row.get("kind") == "kit":
                    print(f"  {row['plugin_id']:24} kit")
                elif row.get("update"):
                    print(f"  {row['plugin_id']:24} update {row.get('note')}")
                elif row.get("error"):
                    print(f"  {row['plugin_id']:24} check failed: {row['error']}")
                else:
                    print(f"  {row['plugin_id']:24} {row.get('note') or row.get('kind')}")
            return 0
        if args.action == "install-defaults":
            from Kerniq.plugins.distribution import BASE_PLUGINS, install_local_bases

            dest = plugin_dirs[0] if plugin_dirs else Path("plugins")
            folders = [folder for folder, _plugin_id in BASE_PLUGINS]
            force = bool(getattr(args, "force", False))
            try:
                rows = install_local_bases(folders, plugins_dir=dest, force=force)
            except Exception as exc:
                print(f"Could not install base plugins: {exc}", file=sys.stderr)
                return 1
            failed = 0
            for row in rows:
                folder = row.get("folder") or row.get("plugin_id")
                if row.get("ok"):
                    print(row.get("message") or f"{folder}: installed")
                else:
                    failed += 1
                    print(f"{folder}: {row.get('error')}", file=sys.stderr)
            if failed:
                print(
                    "CLI and MCP keep working. Re-run with --force, or install one folder "
                    "from optional/base into plugins/.",
                    file=sys.stderr,
                )
            return 1 if failed else 0
        if args.action == "dependencies":
            # Handle the new 'dependencies' subcommand
            dep_action = getattr(args, "dep_action", None)
            if dep_action == "check":
                # Check all plugins
                from Kerniq.bootstrap import check_plugin_dependencies
                all_ok = True
                for d in plugin_dirs:
                    for plugin_dir in sorted(d.iterdir()):
                        if not plugin_dir.is_dir() or plugin_dir.name.startswith("."):
                            continue
                        if not (plugin_dir / "manifest.toml").is_file():
                            continue
                        result = check_plugin_dependencies(plugin_dir)
                        if result['missing'] > 0:
                            print(f"\n{plugin_dir.name}: {result['missing']} missing dependency(-ies)")
                            all_ok = False
                        else:
                            print(f"{plugin_dir.name}: OK")
                return 0 if all_ok else 1
            elif dep_action == "install":
                # Install dependencies for all plugins
                from Kerniq.bootstrap import install_plugin_dependencies
                for d in plugin_dirs:
                    for plugin_dir in sorted(d.iterdir()):
                        if not plugin_dir.is_dir() or plugin_dir.name.startswith("."):
                            continue
                        if not (plugin_dir / "manifest.toml").is_file():
                            continue
                        result = install_plugin_dependencies(plugin_dir)
                        if result['failed'] > 0:
                            print(f"{plugin_dir.name}: {result['failed']} failed")
                        else:
                            print(f"{plugin_dir.name}: OK")
                return 0
            elif dep_action == "all":
                # Check and install all
                from Kerniq.bootstrap import check_plugin_dependencies, install_plugin_dependencies
                all_ok = True
                for d in plugin_dirs:
                    for plugin_dir in sorted(d.iterdir()):
                        if not plugin_dir.is_dir() or plugin_dir.name.startswith("."):
                            continue
                        if not (plugin_dir / "manifest.toml").is_file():
                            continue
                        result = check_plugin_dependencies(plugin_dir)
                        if result['missing'] > 0:
                            print(f"\n{plugin_dir.name}: installing {result['missing']} dependency(-ies)...")
                            install_result = install_plugin_dependencies(plugin_dir)
                            if install_result['failed'] > 0:
                                print(f"  {install_result['failed']} failed")
                                all_ok = False
                            else:
                                print(f"  OK")
                        else:
                            print(f"{plugin_dir.name}: OK")
                return 0 if all_ok else 1
            else:
                print("Usage: kerniq plugins dependencies check|install|all")
                return 1
        if args.action == "list":
            for d in plugin_dirs:
                await pm.discover_and_load(d)
            plugins = pm.list_plugins()
            if not plugins:
                print("No plugins discovered.")
                if plugin_dirs:
                    print("Searched:", ", ".join(str(d) for d in plugin_dirs))
                else:
                    print("Hint: run from the Kerniq repo, or set KERNIQ_ROOT to the project folder.")
                return 0
            shown = 0
            for p in plugins:
                name = p["manifest"].name if p["manifest"] else "Unknown"
                flags = _plugin_list_flags(config, p["id"])
                if flags.get("listed") is False:
                    continue
                shown += 1
                state = "on" if flags.get("enabled", True) else "off"
                status = p["status"]
                status_bit = "" if str(status) in ("available", "PluginStatus.AVAILABLE") else f" | {status}"
                err = p.get("error")
                err_bit = f" | {err}" if err else ""
                print(f"ID: {p['id']} | {state}{status_bit}{err_bit} | {name}")
            if not shown:
                print("No plugins to list. Hidden plugins stay out of this list until Show in plugin list is on.")
            return 0
        if args.action == "validate":
            from Kerniq.plugins.cli_settings import validate_installed_defaults

            code = validate_installed_defaults(anchored_dir(config.storage.state_dir), plugin_dirs)
            for d in plugin_dirs:
                await pm.discover_and_load(d)
            if pm.errors:
                for pid, err in pm.errors.items():
                    print(f"  {pid}: {err}")
                return 1
            return code
        if args.action == "set":
            from Kerniq.plugins.cli_settings import apply_named_settings

            code, lines = apply_named_settings(
                anchored_dir(config.storage.state_dir),
                args.plugin_id,
                [(name, value) for name, value in (args.settings or [])],
                plugin_dirs,
            )
            for line in lines:
                print(line, file=sys.stderr if code else sys.stdout)
            return code
        if args.action == "ui":
            import os

            if getattr(args, "background", False):
                import subprocess

                root = pin_process_root() or Path.cwd()
                log_dir = anchored_dir(config.storage.state_dir).parent / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                log_path = log_dir / "ui.log"
                cmd = [sys.executable, "-m", "Kerniq", "plugins", "ui"]
                if args.host:
                    cmd.extend(["--host", str(args.host)])
                if args.port:
                    cmd.extend(["--port", str(args.port)])
                log_handle = open(log_path, "ab", buffering=0)
                subprocess.Popen(
                    cmd,
                    cwd=str(root),
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                print(f"Kerniq UI is starting in the background. Log: {log_path}")
                return 0

            _apply_ui_log_level()
            state_dir = anchored_dir(config.storage.state_dir)
            if getattr(args, "settings", None):
                from Kerniq.plugins.cli_settings import apply_named_settings

                code, lines = apply_named_settings(
                    state_dir,
                    "plugin_web_ui",
                    [(name, value) for name, value in args.settings],
                    plugin_dirs,
                )
                for line in lines:
                    print(line, file=sys.stderr if code else sys.stdout)
                if code:
                    return code
            from Kerniq.server.listen import resolve_listen
            from Kerniq.server.settings import load_server_settings
            from Kerniq.settings.component_store import ComponentSettingsStore

            plugin_values = ComponentSettingsStore(state_dir).load("plugin", "plugin_web_ui")
            core = load_server_settings(state_dir, config)
            if args.host:
                os.environ["KERNIQ_CLI_HOST"] = str(args.host)
            else:
                os.environ.pop("KERNIQ_CLI_HOST", None)
            if args.port:
                os.environ["KERNIQ_CLI_PORT"] = str(args.port)
            else:
                os.environ.pop("KERNIQ_CLI_PORT", None)
            resolved = resolve_listen(
                config_host=str(getattr(config.ui, "host", "127.0.0.1")),
                config_port=int(getattr(config.ui, "port", 8765)),
                plugin=plugin_values,
                core=core,
                cli_host=args.host,
                cli_port=args.port,
            )
            host = str(resolved["host"])
            port = int(resolved["port"])
            config.ui.host = host
            config.ui.port = port
            ui_dir = None
            for d in plugin_dirs:
                cand = d / "web_ui"
                if cand.is_dir() and (cand / "manifest.toml").exists():
                    ui_dir = cand
                    break
            if ui_dir is None:
                print(
                    "Web UI is not installed. The CLI and MCP server work without it.\n"
                    "Install the base set: python -m Kerniq plugins install-defaults\n"
                    "Or only this plugin: copy optional/base/web_ui to plugins/web_ui\n"
                    "Searched:\n  "
                    + "\n  ".join(str(d) for d in plugin_dirs),
                    file=sys.stderr,
                )
                return 1
            for d in plugin_dirs:
                await pm.discover_and_load(d)
            # Report load status
            plugins = {p["id"]: p for p in pm.list_plugins()}
            web = plugins.get("plugin_web_ui") or plugins.get("web_ui")
            if not web or str(web.get("status")) not in (
                "PluginStatus.AVAILABLE",
                "available",
            ):
                # status may be enum
                st = getattr(web, "get", lambda k, d=None: None)("status") if web else None
                st_val = getattr(st, "value", st)
                errs = getattr(pm, "errors", {})
                if st_val != "available":
                    print(
                        f"Web UI plugin failed to start (status={st_val}). "
                        f"errors={errs}",
                        file=sys.stderr,
                    )
                    # still continue if server thread might have started
            # Give server thread a moment
            await asyncio.sleep(0.3)
            from Kerniq.server.firewall import announce_listen, lan_ipv4s, try_open_port

            ips = lan_ipv4s()
            lan = ips[0] if ips else "127.0.0.1"
            note = try_open_port(port) if host in ("0.0.0.0", "::") else ""
            for line in announce_listen(host, port, firewall_note=note):
                print(line)
            if resolved.get("server_mode"):
                from Kerniq.server.settings import JSON_STORAGE_WARNING, load_server_settings

                print("Server mode: one Kerniq. Browser users are a cookie id. Chats stay separated.")
                print("A remote console must know the address. The API key only authenticates.")
                print(f"  kerniq run --server http://{lan if host in ('0.0.0.0', '::') else host}:{port} --api-key KEY --task \"...\"")
                core_now = load_server_settings(state_dir, config)
                if not str(core_now.get("database_url") or "").strip():
                    print(JSON_STORAGE_WARNING)
            print("Press Ctrl+C to stop.")
            try:
                while True:
                    await asyncio.sleep(3600)
            except (KeyboardInterrupt, asyncio.CancelledError):
                await pm.shutdown_all()
            return 0
    if args.command == "server":
        from Kerniq.server.listen import resolve_listen
        from Kerniq.server.settings import (
            JSON_STORAGE_WARNING,
            ensure_api_key,
            load_server_settings,
            save_server_settings,
        )
        from Kerniq.settings.component_store import ComponentSettingsStore

        state_dir = anchored_dir(config.storage.state_dir)
        if args.action == "key":
            if getattr(args, "rotate", False):
                import secrets

                key = secrets.token_urlsafe(24)
                save_server_settings(state_dir, {"api_key": key})
                print(key)
                return 0
            key, _created = ensure_api_key(state_dir)
            print(key)
            return 0
        if args.action == "show":
            plugin_values = ComponentSettingsStore(state_dir).load("plugin", "plugin_web_ui")
            core = load_server_settings(state_dir, config)
            resolved = resolve_listen(
                config_host=str(getattr(config.ui, "host", "127.0.0.1")),
                config_port=int(getattr(config.ui, "port", 8765)),
                plugin=plugin_values,
                core=core,
            )
            print(f"server_mode={'on' if resolved['server_mode'] else 'off'}")
            print(f"listen={resolved['host']}:{resolved['port']}")
            print(f"api_key={'set' if core.get('api_key') else 'missing'}")
            from Kerniq.server.homes import users_root

            root = users_root(state_dir, core)
            print(f"users_root={root}")
            quota = int(core.get("user_quota_bytes") or 0)
            print(f"user_quota_gb={quota / (1024 * 1024 * 1024):.1f}")
            print(f"model_base_url={core.get('model_base_url') or 'http://127.0.0.1:1234'}")
            print("debug=" + ("on" if core.get("debug_enabled") else "off"))
            extras = core.get("users_roots") or []
            if extras:
                print("users_roots=" + ", ".join(str(item) for item in extras))
            if core.get("database_url"):
                print("storage=mysql")
            else:
                print("storage=json")
                print(JSON_STORAGE_WARNING)
            print("A remote console must know the address. Example:")
            print(f"  kerniq run --server http://HOST:{resolved['port']} --api-key KEY --task \"...\"")
            return 0
        if args.action == "init":
            from Kerniq.server.database import init_server_database

            return init_server_database(state_dir)
        if args.action == "debug":
            from Kerniq.server.debug import arm, status

            switch = getattr(args, "switch", "status") or "status"
            if switch == "status":
                row = status(state_dir)
                print("debug=" + ("on" if row["enabled"] else "off"))
                print("Host freedom stays off. The unlock is one browser cookie, not a privilege for the model.")
                return 0
            row = arm(state_dir, switch == "on")
            if not row["enabled"]:
                print("Debug mode is off. Existing unlock cookies stop working.")
                return 0
            port = int(row.get("port") or 8765)
            token = row["token"]
            print("Debug mode is on for the admin browser only.")
            print("Host freedom stays off. The model still sees ./workspace and ./attachments.")
            print("Open this once, on the server machine, then remove it from the address bar:")
            print(f"  http://127.0.0.1:{port}/?debug={token}")
            return 0
        if args.action == "db":
            from Kerniq.server.database import provision_mysql

            result = provision_mysql(
                host=args.host,
                port=args.port,
                user=args.user,
                password=args.password,
                name=args.name,
            )
            if not result.get("ok"):
                print(result.get("error") or "Database was not created.", file=sys.stderr)
                return 1
            save_server_settings(state_dir, {"database_url": result["url"], "enabled": True})
            print(f"Database {result['database']} is ready. Restart the Web UI so chats use it.")
            print("Kerniq created the database if it did not exist. The password is not printed.")
            return 0
        if args.action == "set":
            from Kerniq.server.homes import assert_users_root

            key = str(args.key)
            value = str(args.value or "").strip()
            if key == "users-root":
                try:
                    root = assert_users_root(value)
                except ValueError as exc:
                    print(str(exc), file=sys.stderr)
                    return 1
                save_server_settings(state_dir, {"users_root": str(root)})
                print(f"User folders: {root}")
                print("Restart the Web UI so new users are created there. Existing folders stay where they are.")
                return 0
            if key == "quota-gb":
                try:
                    gib = float(value)
                except ValueError:
                    print("quota-gb must be a number, for example 8.", file=sys.stderr)
                    return 1
                if gib < 1 or gib > 10240:
                    print("quota-gb must be from 1 to 10240.", file=sys.stderr)
                    return 1
                save_server_settings(state_dir, {"user_quota_bytes": int(gib * 1024 * 1024 * 1024)})
                print(f"Each user can use {gib:g} GB. Restart is not required.")
                return 0
            if key == "model-url":
                if not (value.startswith("http://") or value.startswith("https://")):
                    print("model-url must start with http:// or https://", file=sys.stderr)
                    return 1
                save_server_settings(state_dir, {"model_base_url": value.rstrip("/")})
                print(f"Local models are reached at {value.rstrip('/')}")
                print("This is LM Studio or Ollama on the server machine, usually http://127.0.0.1:1234.")
                return 0
        print("Usage: server show | server key [--rotate] | server init | server debug on|off|status | server db --user USER --password PASS | server set users-root|quota-gb|model-url VALUE")
        return 1
    if args.command == "sessions":
        if args.action == "list":
            sessions = await sm.list_sessions()
            if not sessions:
                print("No sessions found.")
            for s in sessions:
                print(f"ID: {s['session_id']} | Goal: {s['goal']} | Status: {s['status']}")
            return 0
        if args.action == "show":
            session = await sm.get_session(UUID(args.id))
            if session:
                print(session)
            else:
                print(f"Session {args.id} not found.")
                return 1
            return 0
    if args.command == "settings":
        from Kerniq.settings.ui_store import UiSettingsStore, RESPONSE_LANGUAGES
        from Kerniq.settings.file import read_state_file, settings_path

        state_dir = anchored_dir(config.storage.state_dir)
        ui_store = UiSettingsStore(state_dir)
        if args.action == "languages":
            for code, name in RESPONSE_LANGUAGES.items():
                print(f"  {code:8} {name}")
            return 0
        if args.action == "language":
            ui = ui_store.load()
            if not args.value:
                code = getattr(ui.chat, "response_language", "auto")
                print(f"{code} – {RESPONSE_LANGUAGES.get(code, code)}")
                return 0
            raw = args.value.strip()
            code = None
            low = raw.lower()
            if raw in RESPONSE_LANGUAGES:
                code = raw
            else:
                for k, v in RESPONSE_LANGUAGES.items():
                    if v.lower() == low or k.lower() == low:
                        code = k
                        break
            if not code:
                print(f"Unknown language: {raw}. Use: settings languages")
                return 1
            ui.chat.response_language = code
            ui_store.save(ui)
            print(f"Response language set to {code} – {RESPONSE_LANGUAGES[code]}")
            return 0

        from Kerniq.settings.component_store import ComponentSettingsStore
        store = ComponentSettingsStore(state_dir)
        if args.action == "reset":
            n = store.reset_all()
            print(f"Cleared {n} tool/plugin block(s).")
            print("Main settings stay in settings.json. Tool and plugin values stay in tools.json and plugins.json.")
            print("Defaults are written again the next time those components are validated.")
            return 0
        if args.action == "show":
            from Kerniq.settings.file import PLUGINS_FILE, TOOLS_FILE, state_file

            ui = ui_store.load()
            print(f"Main: {settings_path(state_dir)}")
            data = ui.model_dump()
            for section, values in data.items():
                print(f"  [{section}]")
                if isinstance(values, dict):
                    for key, value in values.items():
                        if key in ("api_token",) and value:
                            value = "***"
                        print(f"    {key} = {value}")
            for label, filename, kind in (
                ("Tools", TOOLS_FILE, "tool"),
                ("Plugins", PLUGINS_FILE, "plugin"),
            ):
                print(f"{label}: {state_file(state_dir, filename)}")
                raw_part = read_state_file(state_dir, filename)
                names = raw_part.get("components") if isinstance(raw_part.get("components"), dict) else {}
                if not names:
                    print("    (none yet – run plugins validate or open settings)")
                for name in sorted(names):
                    print(f"    {name}")
            return 0
        if args.action == "set":
            section, _, name = str(args.key).partition(".")
            if not section or not name:
                print("Use section.name, for example: settings set api.temperature 0.4")
                return 1
            raw = str(args.value)
            low = raw.strip().lower()
            if low in ("null", "none"):
                parsed: object = None
            elif low in ("true", "yes", "on"):
                parsed = True
            elif low in ("false", "no", "off"):
                parsed = False
            else:
                try:
                    parsed = int(raw)
                except ValueError:
                    try:
                        parsed = float(raw)
                    except ValueError:
                        parsed = raw
            current = ui_store.load()
            if not hasattr(current, section):
                print(f"Unknown section: {section}")
                return 1
            block = getattr(current, section)
            if not hasattr(block, name):
                print(f"Unknown setting: {section}.{name}")
                return 1
            try:
                setattr(block, name, parsed)
                current = type(current).model_validate(current.model_dump())
            except Exception as exc:
                print(f"Rejected {section}.{name} = {parsed}: {exc}")
                return 1
            ui_store.save(current)
            print(f"{section}.{name} = {getattr(getattr(current, section), name)}")
            return 0
        print("Usage: settings show | settings set section.name value | settings reset | settings language")
        return 1
    if args.command == "mcp":
        if getattr(args, "action", None) == "servers":
            from Kerniq.mcp.servers import TomlServerStore

            store = TomlServerStore(_config_path(config, find_project_root()))
            server_action = getattr(args, "server_action", None)
            if server_action in (None, "list"):
                entries = store.list_entries()
                if not entries:
                    print("No external MCP servers configured.")
                    print(f"Add one: kerniq mcp servers add NAME --command CMD [--args ...] | --url URL")
                    return 0
                probe_bridge = None
                live: dict = {}
                if getattr(args, "probe", False):
                    try:
                        from Kerniq.mcp.bridge import ExternalMCPBridge, _slug as _srv_slug, specs_from_config

                        specs = specs_from_config(config)
                        probe_bridge = ExternalMCPBridge(specs)
                        tools = await probe_bridge.connect_all()
                        for t in tools:
                            srv = t.category.split(":", 1)[-1]
                            live[_srv_slug(srv)] = live.get(_srv_slug(srv), 0) + 1
                    except Exception as exc:  # pragma: no cover - diagnostics only
                        print(f"Probe failed: {type(exc).__name__}: {exc}", file=sys.stderr)
                for entry in entries:
                    name = str(entry.get("name") or "?")
                    target = entry.get("url") or f"{entry.get('command', '')} {' '.join(map(str, entry.get('args') or []))}".strip()
                    kind = "http" if entry.get("url") else "stdio"
                    suffix = ""
                    if probe_bridge is not None:
                        err = probe_bridge.errors.get(_srv_slug(name))
                        suffix = f"  [ERROR {err}]" if err else f"  [{live.get(_srv_slug(name), 0)} tools]"
                    print(f"{name} ({kind}): {target}{suffix}")
                if probe_bridge is not None:
                    await probe_bridge.close()
                return 0
            if server_action == "add":
                env_map = {}
                for item in getattr(args, "env", None) or []:
                    if "=" in str(item):
                        k, v = str(item).split("=", 1)
                        env_map[k.strip()] = v
                    else:
                        print(f"Ignoring --env without '=': {item}", file=sys.stderr)
                spec = {
                    "name": args.name,
                    "command": args.command or "",
                    "args": list(args.args or []),
                    "env": env_map,
                    "url": args.url or "",
                }
                if not spec["command"] and not spec["url"]:
                    print("ERROR: provide --command (stdio) or --url (http).", file=sys.stderr)
                    return 1
                store.add_entry(spec)
                print(f"Added mcp.servers entry {args.name!r} -> {store.path}")
                print("Restart 'kerniq mcp serve' (or use the mcp_bridge_add_server MCP tool) to connect.")
                return 0
            if server_action == "remove":
                ok = store.remove_entry(args.name)
                print(f"Removed {args.name!r} from config." if ok else f"Server {args.name!r} not configured.", file=sys.stderr if not ok else sys.stdout)
                return 0 if ok else 1
            print("Usage: kerniq mcp servers list [--probe] | add NAME ... | remove NAME")
            return 1
        if args.action == "validate":
            try:
                import mcp  # noqa: F401
                mcp_ok = True
            except ImportError:
                mcp_ok = False
            print(f"MCP enabled in config: {config.mcp.enabled}")
            print(f"MCP SDK installed: {mcp_ok}")
            print(f"published_tools: {config.mcp.published_tools or '(none)'}")
            from Kerniq.mcp.bridge import specs_from_config

            specs = specs_from_config(config)
            print(f"configured servers: {len(specs)}")
            if specs:
                from Kerniq.mcp.bridge import ExternalMCPBridge, _slug

                bridge = ExternalMCPBridge(specs)
                tools = await bridge.connect_all()
                by_server: dict = {}
                for t in tools:
                    by_server[_slug(t.category.split(":", 1)[-1])] = by_server.get(_slug(t.category.split(":", 1)[-1]), 0) + 1
                for spec in specs:
                    key = _slug(spec.name)
                    err = bridge.errors.get(key)
                    if err:
                        print(f"  {spec.name}: ERROR {err}", file=sys.stderr)
                    else:
                        print(f"  {spec.name}: OK ({by_server.get(key, 0)} tools)")
                await bridge.close()
            if not mcp_ok:
                print("Install: pip install 'Kerniq[mcp]'  or  pip install mcp", file=sys.stderr)
                return 1
            return 0
        if args.action == "serve":
            try:
                import mcp  # noqa: F401
            except ImportError:
                print(
                    "MCP SDK missing. Install with:\n"
                    "  pip install 'Kerniq[mcp]'\n"
                    "  or: pip install mcp",
                    file=sys.stderr,
                )
                return 1
            # Prefer project root so relative config/workspace resolve when LMS spawns us
            root = find_project_root()
            if root:
                try:
                    import os
                    os.chdir(root)
                except Exception:
                    pass
            workspace_path = Path(
                getattr(args, "workspace", None) or str(config.application.workspace_root)
            )
            if not workspace_path.is_absolute() and root:
                workspace_path = (root / workspace_path).resolve()
            else:
                workspace_path = workspace_path.resolve()
            workspace_path.mkdir(parents=True, exist_ok=True)
            _quiet_mcp_logs(Path(config.storage.state_dir))
            store = ToolSettingsStore(config.storage.state_dir)
            registry, policy = _build_registry(config, workspace_path, store)
            # Load plugins so tools of enabled plugins join the same registry
            # and can be published over MCP. Disabled plugins (plugins.json) stay out.
            pm = None
            try:
                pm = PluginManager(
                    context_factory=lambda: PluginContext(
                        logger=logging.getLogger("plugin"),
                        config=config,
                        event_bus=None,
                        tool_registry=registry,
                    )
                )
                for d in find_plugins_dirs():
                    await pm.discover_and_load(d, skip_ids=["plugin_web_ui"])
            except Exception:
                logger.warning("Plugin loading for MCP server failed", exc_info=True)
            # Bridge external MCP servers declared under [mcp.servers].
            bridge = None
            try:
                from Kerniq.mcp.bridge import bridge_external_servers

                bridge = await bridge_external_servers(
                    config,
                    registry,
                    call_timeout=float(getattr(config.runtime, "timeout_seconds", 60) or 60),
                )
            except Exception:
                logger.warning("External MCP bridge failed to start", exc_info=True)
            # Register the bridge management meta-tools so an MCP client can
            # add/remove/probe external servers through Kerniq's own MCP.
            if bridge is not None:
                try:
                    from Kerniq.mcp.servers import build_bridge_meta_tools

                    for meta_tool in build_bridge_meta_tools(_config_path(config, root), registry, bridge):
                        registry.register_tool(meta_tool, replace=True)
                except Exception:
                    logger.warning("MCP bridge meta tools were not registered", exc_info=True)
            from Kerniq.mcp.publish import resolve_published_names

            published = resolve_published_names(registry, policy, config.mcp.published_tools)
            adapter = MCPServerAdapter(
                tool_registry=registry,
                allowed_tools=published,
                workspace=workspace_path,
                security_policy=policy,
            )
            plugin_tools = sorted(
                t.name for t in registry.list_tools() if str(getattr(t, "plugin_id", "") or "")
            )
            logger.info(
                "MCP server stdio. Published: %s workspace=%s plugin_tools_loaded=%s",
                published,
                workspace_path,
                plugin_tools,
            )
            try:
                await adapter.run_stdio()
            finally:
                if bridge is not None:
                    try:
                        await bridge.close()
                    except Exception:
                        pass
                if pm is not None:
                    try:
                        await pm.shutdown_all()
                    except Exception:
                        pass
            return 0
        if args.action == "install":
            from Kerniq.mcp.launch import install_lmstudio_mcp, write_local_mcp_config

            workspace_path = Path(config.application.workspace_root).resolve()
            local = write_local_mcp_config(workspace_path, Path(config.storage.state_dir))
            print(f"Wrote portable MCP config: {local}")
            ok, msg = install_lmstudio_mcp(workspace_path)
            print(msg if ok else f"LM Studio not updated ({msg}). Point a client at {local}.")
            return 0
        print("Usage: mcp validate | mcp serve [--workspace PATH] | mcp install")
        return 1

    parser.print_help()
    return 0


def main(argv: Optional[list] = None) -> int:
    return asyncio.run(async_main(argv))


if __name__ == "__main__":
    raise SystemExit(main())
