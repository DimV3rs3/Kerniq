import asyncio
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from Kerniq.interfaces.models import Message, MessageRole, ModelResponse
from Kerniq.plugins.base import PluginContext
from Kerniq.plugins.distribution import security_scan
from Kerniq.plugins.manager import PluginManager
from Kerniq.tools.registry import ToolRegistry

from multi_agent.core.orchestrator import output_token_cap, run_delegation, _fill_instances
from multi_agent.core.task_manager import TaskRecord
from multi_agent.integration.plan_mode import briefs_from_plan
from multi_agent.integration.session_bridge import load_user, recover, save_parent
from multi_agent.main import PluginImpl
from multi_agent.tools import RunAgentsTool


def _task(task_id="a", instructions="do the small job"):
    return TaskRecord(task_id=task_id, parent_id="parent", goal="goal", instructions=instructions, created_at="t")


def _settings(**extra):
    base = {
        "enabled": True,
        "background_model": "small-model",
        "background_provider": "lm_studio",
        "parallel": True,
        "maximum_agents": 2,
        "retry_attempts": 0,
        "retry_delay": 0,
        "task_timeout": 5,
        "auto_scale": True,
        "worker_context": 1024,
        "model_strategy": "keep",
        "unload_main": False,
        "reload_main": True,
        "model_load_timeout": 5,
        "model_unload_timeout": 5,
        "vram_limit_percent": 90,
        "ram_limit_percent": 90,
        "api_parallel": 2,
        "api_rpm": 0,
        "spend_limit": 0,
    }
    base.update(extra)
    return base


class Local:
    provider_id = "lm_studio"
    main_model = "main-model"

    def __init__(self):
        self.model = "main-model"
        self.log = []

    async def unload_model_instances(self, model_id):
        self.log.append(("unload", model_id))
        return []

    async def load_model(self, model_key, context_length=None):
        self.log.append(("load", model_key))
        if getattr(self, "fail_load", None) == model_key:
            raise RuntimeError("load failed")
        return {"ok": True}

    async def generate(self, request):
        self.log.append(("gen", self.model))
        blob = "\n".join(message.content for message in request.messages)
        assert "SECRET_OTHER" not in blob
        return ModelResponse(
            messages=[Message(role=MessageRole.ASSISTANT, content='{"status":"completed","summary":"did it","detail":"","created_files":[],"changed_files":["a.py"],"problems":[],"errors":[],"needs_more_work":false}')],
            finish_reason="stop",
        )


class Cloud(Local):
    provider_id = "openai"

    async def unload_model_instances(self, model_id):
        self.log.append(("unload", model_id))
        raise AssertionError("cloud unload")


def test_plugin_is_off_and_hidden_until_enabled():
    root = Path(__file__).resolve().parents[2]
    registry = ToolRegistry()
    manager = PluginManager(lambda: PluginContext(logger=None, config=None, event_bus=None, tool_registry=registry))

    async def load():
        await manager.discover_and_load(root)
        return manager.plugins.get("multi_agent")

    plugin = asyncio.run(load())
    assert plugin is not None
    assert plugin.manifest.version == "0.1.13"
    names = [tool.name for tool in registry.agent_tools()]
    assert "run_agents" not in names
    hidden = [tool for tool in registry._tools_by_id.values() if tool.name == "run_agents"]
    assert hidden and hidden[0].agent_visible is False
    assert plugin.contributions() == []
    assert plugin.actions()[0]["id"] == "status"
    assert not (Path("/tmp/kerniq-src/Kerniq/plugins") / "multi_agent").exists()


def test_the_plugin_owns_the_prompt_and_the_main_model_filter():
    from Kerniq.core.agent import compose_system_prompt

    core = compose_system_prompt("OPERATOR", lang="en", mode="act")
    assert "MULTI-AGENT" not in core
    assert "run_agents" not in core
    plugin = PluginImpl()

    class Reg:
        def get_tool(self, name):
            return object() if name == "run_agents" else None

    plugin._context = SimpleNamespace(tool_registry=Reg())
    plugin._settings_override = {"enabled": True, "maximum_agents": 6, "worker_context": 32768}
    text = plugin.system_note("act")
    assert "Up to 6 agents" in text
    assert "32768 tokens" in text
    assert "Do not call run_agents once per task." in text
    assert "Do not set read_only." in text
    assert "python -m pip install" in text
    assert "&&" in text
    plan = plugin.system_note("plan")
    assert "not available" in plan
    assert "32768" not in plan
    specs = [
        {"type": "function", "function": {"name": name}}
        for name in ("write_file", "read_file", "run_agents", "update_plan", "git_status")
    ]

    class Risk:
        def __init__(self, risk):
            self.risk_level = risk

    tools = {
        "write_file": Risk("high"),
        "read_file": Risk("low"),
        "run_agents": Risk("medium"),
        "update_plan": Risk("low"),
        "git_status": Risk("low"),
    }
    act = [spec["function"]["name"] for spec in plugin.filter_model_tools(specs, "act", tools)]
    assert act == ["read_file", "run_agents", "git_status"]
    plan_names = [spec["function"]["name"] for spec in plugin.filter_model_tools(specs, "plan", tools)]
    assert "run_agents" not in plan_names
    assert "write_file" in plan_names
    plugin._settings_override["enabled"] = False
    assert plugin.system_note("act") == ""
    assert plugin.filter_model_tools(specs, "act", tools) == specs
    plugin._settings_override["enabled"] = True
    plugin._context = SimpleNamespace(tool_registry=None)
    assert plugin.system_note("act") == ""
    assert plugin.filter_model_tools(specs, "act", tools) == specs
    assert plugin.settings_schema().translate is False


def test_disabled_execute_does_not_call_a_provider():
    plugin = PluginImpl()

    def factory(**kwargs):
        raise AssertionError("provider opened")

    plugin._provider_factory = factory
    tool = RunAgentsTool(plugin)

    async def run():
        return await tool.execute({"tasks": [{"goal": "g", "instructions": "i"}]}, SimpleNamespace())

    result = asyncio.run(run())
    assert result.success is False
    assert "off" in result.human_readable.lower()


def test_enabled_without_a_model_does_not_call_a_provider():
    plugin = PluginImpl()
    plugin._settings_override = {"enabled": True, "background_model": "", "model_strategy": "swap"}

    def factory(**kwargs):
        raise AssertionError("provider opened")

    plugin._provider_factory = factory
    tool = RunAgentsTool(plugin)
    result = asyncio.run(tool.execute({
        "system_prompt": "You only do the assigned task.",
        "tasks": [{"goal": "g", "instructions": "i"}],
    }, SimpleNamespace()))
    assert result.success is False
    assert "model" in result.human_readable.lower()


def test_the_saved_timeouts_replace_the_120_second_tool_limit():
    plugin = PluginImpl()
    saved = {
        "enabled": True,
        "task_timeout": 30,
        "task_timeout_unit": "minutes",
        "model_load_timeout": 20,
        "model_load_timeout_unit": "minutes",
        "model_unload_timeout": 10,
        "model_unload_timeout_unit": "minutes",
        "retry_attempts": 1,
        "model_strategy": "swap",
        "background_model": "nvidia/nemotron-3-nano-4b",
    }
    seconds = plugin.batch_deadline_seconds(saved)
    assert seconds == 1200 + 600 + 1800 * 2
    plugin._settings_override = saved
    tool = RunAgentsTool(plugin)
    assert tool.cfg_timeout_from_settings is True
    assert tool.cfg_default_timeout == seconds
    assert tool.cfg_timeout_ceiling == seconds


def test_missing_system_prompt_does_not_open_a_provider():
    plugin = PluginImpl()
    plugin._settings_override = {"enabled": True, "model_strategy": "keep", "background_model": "small-model"}

    def factory(**kwargs):
        raise AssertionError("provider opened")

    plugin._provider_factory = factory
    tool = RunAgentsTool(plugin)
    result = asyncio.run(tool.execute({"tasks": [{"goal": "g", "instructions": "i"}]}, SimpleNamespace()))
    assert result.success is False
    assert "system_prompt" in result.human_readable


def test_minutes_become_seconds_and_parallel_stays_on():
    plugin = PluginImpl()
    out = plugin.normalize_settings({
        "task_timeout": 3,
        "task_timeout_unit": "minutes",
        "parallel": False,
        "reload_main": False,
    })
    assert out["task_timeout"] == 180
    assert out["parallel"] is True
    assert out["reload_main"] is True
    raw = plugin.normalize_settings({"task_timeout": 5})
    assert raw["task_timeout"] == 5


def test_swap_restores_the_main_model_and_cloud_is_not_unloaded():
    local = Local()
    report = asyncio.run(run_delegation(
        [_task()],
        _settings(model_strategy="swap"),
        provider=local,
        provider_id="lm_studio",
        main_model="main-model",
        background_model="small-model",
        goal="ship",
        session_id=uuid4(),
        slots_override=(1, ""),
    ))
    assert report["status"] == "completed"
    assert report["session_id"]
    assert ("unload", "main-model") in local.log
    assert ("load", "small-model") in local.log
    assert ("load", "main-model") in local.log
    assert local.model == "main-model"
    assert any("restored" in note.lower() for note in report["notes"])
    assert report["tasks"][0]["changed_files"] == ["a.py"]

    cloud = Cloud()
    cloud.model = "gpt"
    report = asyncio.run(run_delegation(
        [_task(instructions="cloud job")],
        _settings(model_strategy="swap", background_provider="openai"),
        provider=cloud,
        provider_id="openai",
        main_model="gpt",
        background_model="gpt-mini",
        goal="ship",
        session_id=uuid4(),
        slots_override=(1, ""),
    ))
    assert report["status"] == "completed"
    assert not any(item[0] == "unload" for item in cloud.log)
    assert any("not unloaded" in note.lower() or "is not unloaded" in note.lower() for note in report["notes"])


def test_a_failed_model_switch_reloads_the_main_model_and_skips_workers():
    local = Local()
    local.fail_load = "small-model"
    report = asyncio.run(run_delegation(
        [_task()],
        _settings(model_strategy="swap"),
        provider=local,
        provider_id="lm_studio",
        main_model="main-model",
        background_model="small-model",
        goal="ship",
        session_id=uuid4(),
        slots_override=(1, ""),
    ))
    assert report["status"] == "failed"
    assert ("load", "main-model") in local.log
    assert not any(item[0] == "gen" for item in local.log)
    assert report["session_id"]


def test_two_users_do_not_see_each_other_and_a_crash_is_interrupted(tmp_path):
    save_parent(tmp_path, "user-a", {
        "parent_id": "job",
        "status": "running",
        "tasks": [{"task_id": "1", "status": "running", "instructions": "SECRET_A"}],
    })
    save_parent(tmp_path, "user-b", {
        "parent_id": "job",
        "status": "completed",
        "tasks": [{"task_id": "1", "status": "completed", "instructions": "SECRET_B"}],
    })
    seen = load_user(tmp_path, "user-a")
    assert len(seen) == 1
    assert "SECRET_B" not in str(seen)
    assert "SECRET_A" in str(seen)
    assert recover(tmp_path) == 1
    again = load_user(tmp_path, "user-a")[0]
    assert again["status"] == "interrupted"
    assert again["tasks"][0]["status"] == "interrupted"
    other = load_user(tmp_path, "user-b")[0]
    assert other["status"] == "completed"
    assert "SECRET_A" not in str(other)


def test_output_cap_follows_the_loaded_context_and_does_not_invent_4096():
    assert output_token_cap({"worker_context": 32768}) == 32768
    assert output_token_cap({"worker_context": 32768, "max_tokens": 100000}) == 32768
    assert output_token_cap({"worker_context": 32768, "max_tokens": 1024}) == 1024
    assert output_token_cap({}) is None


def test_one_task_does_not_load_a_second_copy_when_the_first_is_invisible():
    class Provider:
        def __init__(self):
            self.extra = 0

        async def loaded_instances(self):
            return []

        async def load_additional(self, model, context_length=None):
            self.extra += 1
            return model + ":2"

    provider = Provider()
    notes = []
    ids = asyncio.run(_fill_instances(provider, "nvidia/nemotron-3-nano-4b", 1, 32768, notes))
    assert provider.extra == 0
    assert ids == []


def test_a_second_copy_is_loaded_only_when_two_agents_are_needed_and_the_first_is_visible():
    class Provider:
        def __init__(self):
            self.extra = 0

        async def loaded_instances(self):
            return [{"model": "small", "instance_id": "small"}]

        async def load_additional(self, model, context_length=None):
            self.extra += 1
            return "small:2"

    provider = Provider()
    one = asyncio.run(_fill_instances(provider, "small", 1, 32768, []))
    assert provider.extra == 0
    assert one == ["small"]
    two = asyncio.run(_fill_instances(provider, "small", 2, 32768, []))
    assert provider.extra == 1
    assert "small:2" in two


def test_plan_rows_are_not_delegated_unless_marked():
    briefs = briefs_from_plan([
        {"id": "1", "title": "Look", "text": "Read the loader"},
        {"id": "2", "title": "Write", "instructions": "Edit b.py", "delegate": True, "files": ["b.py"], "read_only": False},
    ])
    assert len(briefs) == 1
    assert briefs[0]["task_id"] == "2"
    assert briefs[0]["read_only"] is False


def test_keep_mode_leaves_the_chat_model_and_does_not_load_another_copy():
    local = Local()
    local.model = "qwen/qwen3.6-35b-a3b"

    async def load_additional(model, context_length=None):
        raise AssertionError("keep mode loaded another copy")

    local.load_additional = load_additional
    report = asyncio.run(run_delegation(
        [_task(), _task("b", instructions="second job")],
        _settings(model_strategy="keep", maximum_agents=2, background_model="agent"),
        provider=local,
        provider_id="lm_studio",
        main_model="qwen/qwen3.6-35b-a3b",
        background_model="",
        goal="ship",
        session_id=uuid4(),
    ))
    assert report["status"] == "completed"
    assert local.model == "qwen/qwen3.6-35b-a3b"
    assert not any("'agent'" in note or note.endswith(" 'agent'.") for note in report["notes"])
    assert not any("Not enough memory" in note for note in report["notes"])
    assert ("gen", "qwen/qwen3.6-35b-a3b") in local.log


def test_scan_has_no_critical_findings():
    report = security_scan(Path(__file__).resolve().parents[1])
    assert report["risk"] != "critical"
    assert report["findings"] == []


def test_status_action_returns_a_monitor():
    plugin = PluginImpl()
    result = asyncio.run(plugin.run_action("status", {}))
    assert "RESOURCE MONITOR" in result["summary"]
    assert "monitor" in result


def test_the_worker_uses_the_chat_auto_approve_not_the_config_default(tmp_path):
    from Kerniq.security.policy import SecurityPolicy
    from Kerniq.settings.ui_store import UiSettingsStore

    store = UiSettingsStore(tmp_path)
    ui = store.load()
    ui.chat.auto_approve_up_to = "all"
    ui.agent.host_freedom = True
    ui.agent.use_venv = False
    store.save(ui)
    plugin = PluginImpl()
    plugin._context = SimpleNamespace(
        config=SimpleNamespace(
            security=SimpleNamespace(
                auto_approve_up_to="low",
                disallowed_terminal_commands=[],
                require_approval_for_high_risk=True,
                allow_terminal_network=False,
            ),
            server=SimpleNamespace(enabled=False),
            storage=SimpleNamespace(state_dir=tmp_path),
        )
    )
    tool = RunAgentsTool(plugin)
    policy = tool._policy(str(tmp_path))
    assert policy.bypass_all is True
    assert policy.host_freedom is True
    assert policy.use_venv is False

    class Held:
        _security_policy = SecurityPolicy(".", auto_approve_up_to="high")

    class Reg:
        def list_tools(self):
            return [Held()]

    live = tool._live_policy(Reg())
    assert live is Held._security_policy
    assert str(live.auto_approve_up_to.value if hasattr(live.auto_approve_up_to, "value") else live.auto_approve_up_to) == "high"


def test_agent_tools_mode_all_passes_every_tool():
    from multi_agent.core.worker import _tool_specs

    class ToolItem:
        def __init__(self, name, risk="high"):
            self.name = name
            self.description = name
            self.input_schema = {"type": "object"}
            self.risk_level = risk

    class Reg:
        def __init__(self):
            self.tools = [
                ToolItem("read_file", "low"),
                ToolItem("write_file", "high"),
                ToolItem("run_command", "critical"),
                ToolItem("git_status", "low"),
            ]

        def agent_tools(self):
            return self.tools

    reg = Reg()
    specs_all = _tool_specs(reg, agent_tools_mode="all")
    names_all = [s["function"]["name"] for s in specs_all]
    assert "read_file" in names_all
    assert "write_file" in names_all
    assert "run_command" in names_all
    assert "git_status" in names_all
    assert "run_agents" not in names_all


def test_agent_tools_mode_read_only_filters_out_high_risk():
    from multi_agent.core.worker import _tool_specs

    class ToolItem:
        def __init__(self, name, risk="high"):
            self.name = name
            self.description = name
            self.input_schema = {"type": "object"}
            self.risk_level = risk

    class Reg:
        def __init__(self):
            self.tools = [
                ToolItem("read_file", "low"),
                ToolItem("write_file", "high"),
                ToolItem("run_command", "critical"),
                ToolItem("git_status", "low"),
                ToolItem("zip", "medium"),
                ToolItem("delete_file", "high"),
            ]

        def agent_tools(self):
            return self.tools

    reg = Reg()
    specs_ro = _tool_specs(reg, agent_tools_mode="read_only")
    names_ro = [s["function"]["name"] for s in specs_ro]
    assert "read_file" in names_ro
    assert "git_status" in names_ro
    assert "write_file" not in names_ro
    assert "run_command" not in names_ro
    assert "zip" not in names_ro
    assert "delete_file" not in names_ro
    assert "run_agents" not in names_ro


def test_agent_tools_mode_read_only_allows_read_only_risk():
    from multi_agent.core.worker import _tool_specs

    class ToolItem:
        def __init__(self, name, risk="low"):
            self.name = name
            self.description = name
            self.input_schema = {"type": "object"}
            self.risk_level = risk

    class Reg:
        def __init__(self):
            self.tools = [
                ToolItem("read_file", "read_only"),
                ToolItem("list_directory", "readonly"),
                ToolItem("get_file_info", "low"),
            ]

        def agent_tools(self):
            return self.tools

    reg = Reg()
    specs_ro = _tool_specs(reg, agent_tools_mode="read_only")
    names_ro = [s["function"]["name"] for s in specs_ro]
    assert "read_file" in names_ro
    assert "list_directory" in names_ro
    assert "get_file_info" in names_ro


def test_agent_tools_mode_default_is_all():
    from multi_agent.core.worker import _tool_specs

    class ToolItem:
        def __init__(self, name, risk="high"):
            self.name = name
            self.description = name
            self.input_schema = {"type": "object"}
            self.risk_level = risk

    class Reg:
        def __init__(self):
            self.tools = [ToolItem("write_file", "high")]

        def agent_tools(self):
            return self.tools

    reg = Reg()
    # Default (empty string) should behave like "all"
    specs = _tool_specs(reg, agent_tools_mode="")
    names = [s["function"]["name"] for s in specs]
    assert "write_file" in names


def test_system_note_mentions_tools_scope():
    plugin = PluginImpl()

    class Reg:
        def get_tool(self, name):
            return object() if name == "run_agents" else None

    plugin._context = SimpleNamespace(tool_registry=Reg())

    # Default: all
    plugin._settings_override = {"enabled": True, "maximum_agents": 2, "worker_context": 0}
    text = plugin.system_note("act")
    assert "scope is all" in text

    # Read-only
    plugin._settings_override = {"enabled": True, "maximum_agents": 2, "worker_context": 0, "agent_tools_mode": "read_only"}
    text = plugin.system_note("act")
    assert "scope is read_only" in text
    assert "cannot write" in text.lower() or "read-only" in text.lower()
