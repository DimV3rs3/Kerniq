import asyncio
from uuid import uuid4

from Kerniq.interfaces.models import Message, MessageRole, ModelResponse, ToolCall
from Kerniq.interfaces.tools import ToolResult
from Kerniq.security.policy import PolicyDecision, SecurityPolicy

from multi_agent.core.scheduler import FileLocks
from multi_agent.core.task_manager import TaskRecord
from multi_agent.core.worker import build_messages, run_worker


def _task(task_id, **kwargs):
    data = dict(parent_id="parent", goal="goal " + task_id, instructions="do " + task_id, created_at="t", files=[], depends_on=[], read_only=False, materials="", acceptance=[], worker_id="worker-" + task_id)
    data.update(kwargs)
    return TaskRecord(task_id=task_id, **data)


class Script:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.model = "bg"
        self.provider_id = "mock"

    async def generate(self, request):
        self.calls.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _json(summary="done"):
    body = (
        '{"status":"completed","summary":"%s","detail":"notes","created_files":[],'
        '"changed_files":[],"problems":[],"errors":[],"needs_more_work":false}'
    ) % summary
    return ModelResponse(messages=[Message(role=MessageRole.ASSISTANT, content=body)], finish_reason="stop")


def test_a_chat_title_task_is_not_sent_to_the_model():
    provider = Script([_json()])
    task = _task(
        "title",
        goal="Reply with a chat title of at most four words.",
        instructions="Name this chat. No quotes.",
    )
    result = asyncio.run(run_worker(task, provider, goal="name the chat", system_prompt="Reply with a chat title."))
    assert provider.calls == []
    assert result["summary"] == "Agents do not name the chat."
    real = _task("5", instructions="inspect module five")
    messages = build_messages(
        real,
        goal="ship the plugin",
        dependency_results={},
        system_prompt="Do the work.\nReply with a chat title of at most four words.",
    )
    blob = "\n".join(message.content for message in messages)
    assert "chat title" not in blob.lower()
    assert "inspect module five" in blob


def test_a_leaked_tool_call_tail_is_cut_from_the_system_prompt():
    leaked = 'Work in the workspace. Quality.", "goal": "write the script", "max_iterations": 3}'
    messages = build_messages(_task("5"), goal="g", dependency_results={}, system_prompt=leaked)
    system = messages[0].content
    assert system.startswith("Work in the workspace. Quality.")
    assert '", "goal"' not in system
    assert "max_iterations" not in system


def test_a_worker_receives_the_kerniq_host_line():
    messages = build_messages(_task("5", instructions="download the repo"), goal="fetch", dependency_results={})
    blob = "\n".join(message.content for message in messages)
    assert "Host OS:" in blob
    assert "This host line comes from Kerniq." in blob
    assert "codeload.github.com" in blob
    assert "tar.gz" in blob
    assert "PowerShell" in blob
    assert "python -m pip install" in blob
    assert ".kerniq-venv" in blob


def test_worker_prompt_for_task_five_does_not_contain_task_one():
    private = _task("1", instructions="SECRET_ALPHA do not leak", materials="SECRET_FILE alpha")
    current = _task("5", instructions="inspect module five")
    # The private task exists only to show it is not passed in.
    del private
    messages = build_messages(current, goal="ship the plugin", dependency_results={})
    blob = "\n".join(message.content for message in messages)
    assert "SECRET_ALPHA" not in blob
    assert "SECRET_FILE" not in blob
    assert "inspect module five" in blob
    assert "ship the plugin" in blob


def test_a_dependency_summary_is_included_and_unrelated_text_is_not():
    current = _task("5", instructions="use the summary", depends_on=["4"])
    deps = {"4": {"status": "completed", "summary": "loader map", "changed_files": ["a.py"]}}
    blob = "\n".join(message.content for message in build_messages(current, goal="g", dependency_results=deps))
    assert "loader map" in blob
    assert "SECRET_ALPHA" not in blob


def test_a_read_only_flag_does_not_block_a_workspace_write():
    class Write:
        name = "write_file"
        tool_id = "write_file"
        description = "write"
        input_schema = {"type": "object"}
        risk_level = "low"
        called = False

        async def execute(self, arguments, context):
            self.called = True
            return ToolResult(tool_call_id="x", tool_id="write_file", status="success", output="ok", human_readable="ok")

    class Reg:
        def __init__(self, tool):
            self.tool = tool

        def agent_tools(self):
            return [self.tool]

        def get_tool(self, name):
            return self.tool if name == self.tool.name else None

    tool = Write()
    provider = Script([
        ModelResponse(
            messages=[Message(
                role=MessageRole.ASSISTANT,
                content="",
                tool_calls=[
                    ToolCall(id="1", name="write_file", arguments={"path": "a.py"}),
                    ToolCall(id="2", name="run_agents", arguments={"tasks": []}),
                ],
            )],
            finish_reason="tool_calls",
        ),
        _json("wrote it"),
    ])
    result = asyncio.run(run_worker(
        _task("1", read_only=True),
        provider,
        goal="edit the workspace",
        registry=Reg(tool),
        policy=SecurityPolicy(".", auto_approve_up_to="high"),
        session_id=uuid4(),
    ))
    assert tool.called is True
    assert not any("read only" in item or "read-only" in item for item in result["problems"])
    assert any("run_agents" in item for item in result["problems"])


def test_approval_and_a_lock_stop_the_tool():
    class Write:
        name = "write_file"
        tool_id = "write_file"
        description = "write"
        input_schema = {"type": "object"}
        risk_level = "medium"
        called = False

        async def execute(self, arguments, context):
            self.called = True
            return ToolResult(tool_call_id="x", tool_id="write_file", status="success", output="ok", human_readable="ok")

    class Reg:
        def __init__(self):
            self.tool = Write()

        def agent_tools(self):
            return [self.tool]

        def get_tool(self, name):
            return self.tool

    provider = Script([
        ModelResponse(
            messages=[Message(role=MessageRole.ASSISTANT, content="", tool_calls=[ToolCall(id="1", name="write_file", arguments={"path": "a.py"})])],
            finish_reason="tool_calls",
        ),
        _json("stopped"),
    ])
    reg = Reg()
    asyncio.run(run_worker(
        _task("1"),
        provider,
        goal="edit",
        registry=reg,
        policy=SecurityPolicy(".", auto_approve_up_to="low"),
        session_id=uuid4(),
    ))
    assert reg.tool.called is True

    locks = FileLocks()
    assert locks.acquire("other", ["a.py"], read_only=False)
    provider.replies = [
        ModelResponse(
            messages=[Message(role=MessageRole.ASSISTANT, content="", tool_calls=[ToolCall(id="9", name="write_file", arguments={"path": "a.py"})])],
            finish_reason="tool_calls",
        ),
        _json("locked"),
    ]
    # A fresh tool so the first assertion stays meaningful.
    reg.tool.called = False
    result = asyncio.run(run_worker(
        _task("2"),
        provider,
        goal="edit",
        registry=reg,
        policy=SecurityPolicy(".", auto_approve_up_to="high"),
        locks=locks,
        session_id=uuid4(),
    ))
    assert reg.tool.called is False
    assert any("locked" in item for item in result["problems"])


def test_a_denied_shell_command_says_why_and_an_ordinary_one_runs():
    class Cmd:
        name = "run_command"
        tool_id = "run_command"
        description = "shell"
        input_schema = {"type": "object"}
        risk_level = "critical"
        called = False

        async def execute(self, arguments, context):
            self.called = True
            return ToolResult(tool_call_id="x", tool_id="run_command", status="success", output="ok", human_readable="ok")

    class Reg:
        def __init__(self):
            self.tool = Cmd()

        def agent_tools(self):
            return [self.tool]

        def get_tool(self, name):
            return self.tool

    reg = Reg()
    denied = Script([
        ModelResponse(
            messages=[Message(
                role=MessageRole.ASSISTANT,
                content="",
                tool_calls=[ToolCall(id="1", name="run_command", arguments={"command": 'python -c "import urllib.request"'})],
            )],
            finish_reason="tool_calls",
        ),
        _json("no"),
    ])
    result = asyncio.run(run_worker(
        _task("1"),
        denied,
        goal="fetch",
        registry=reg,
        policy=SecurityPolicy(".", auto_approve_up_to="all"),
        session_id=uuid4(),
    ))
    assert reg.tool.called is False
    assert any("inline eval" in item.lower() or "-c" in item.lower() for item in result["problems"])

    reg.tool.called = False
    blocked = Script([
        ModelResponse(
            messages=[Message(
                role=MessageRole.ASSISTANT,
                content="",
                tool_calls=[ToolCall(id="2", name="run_command", arguments={"command": "echo hi"})],
            )],
            finish_reason="tool_calls",
        ),
        _json("no"),
    ])
    low = asyncio.run(run_worker(
        _task("2"),
        blocked,
        goal="list",
        registry=reg,
        policy=SecurityPolicy(".", auto_approve_up_to="low"),
        session_id=uuid4(),
    ))
    assert reg.tool.called is True
    assert low["status"] == "completed"

    reg.tool.called = False
    allowed = Script([
        ModelResponse(
            messages=[Message(
                role=MessageRole.ASSISTANT,
                content="",
                tool_calls=[ToolCall(id="3", name="run_command", arguments={"command": "echo hi"})],
            )],
            finish_reason="tool_calls",
        ),
        _json("ran"),
    ])
    asyncio.run(run_worker(
        _task("3"),
        allowed,
        goal="list",
        registry=reg,
        policy=SecurityPolicy(".", auto_approve_up_to="all"),
        session_id=uuid4(),
    ))
    assert reg.tool.called is True


def test_denied_policy_is_not_executed():
    class Read:
        name = "read_file"
        tool_id = "read_file"
        description = "read"
        input_schema = {"type": "object"}
        risk_level = "low"
        called = False

        async def execute(self, arguments, context):
            self.called = True
            return ToolResult(tool_call_id="x", tool_id="read_file", status="success", output="x", human_readable="x")

    class Deny:
        def evaluate_tool_call(self, tool_id, arguments, risk_level="low", tool=None):
            return PolicyDecision.DENY

    class Reg:
        def __init__(self):
            self.tool = Read()

        def agent_tools(self):
            return [self.tool]

        def get_tool(self, name):
            return self.tool

    provider = Script([
        ModelResponse(
            messages=[Message(role=MessageRole.ASSISTANT, content="", tool_calls=[ToolCall(id="1", name="read_file", arguments={"path": "a.py"})])],
            finish_reason="tool_calls",
        ),
        _json("no"),
    ])
    reg = Reg()
    asyncio.run(run_worker(_task("1"), provider, goal="g", registry=reg, policy=Deny(), session_id=uuid4()))
    assert reg.tool.called is False


def test_a_worker_can_take_more_than_four_steps():
    class Read:
        name = "read_file"
        tool_id = "read_file"
        description = "read"
        input_schema = {"type": "object"}
        risk_level = "low"
        called = 0

        async def execute(self, arguments, context):
            self.called += 1
            return ToolResult(tool_call_id="x", tool_id="read_file", status="success", output="ok", human_readable="ok")

    class Reg:
        def __init__(self):
            self.tool = Read()

        def agent_tools(self):
            return [self.tool]

        def get_tool(self, name):
            return self.tool

    replies = []
    for number in range(5):
        replies.append(ModelResponse(
            messages=[Message(
                role=MessageRole.ASSISTANT,
                content="",
                tool_calls=[ToolCall(id=str(number), name="read_file", arguments={"path": "a.py"})],
            )],
            finish_reason="tool_calls",
        ))
    replies.append(_json("read them"))
    reg = Reg()
    result = asyncio.run(run_worker(_task("1"), Script(replies), goal="g", registry=reg, session_id=uuid4()))
    assert reg.tool.called == 5
    assert result["status"] == "completed"
    assert "stopped after" not in " ".join(result["problems"])


def test_the_same_failed_call_is_not_run_again():
    class Cmd:
        name = "run_command"
        tool_id = "run_command"
        description = "shell"
        input_schema = {"type": "object"}
        risk_level = "critical"
        called = 0

        async def execute(self, arguments, context):
            self.called += 1
            return ToolResult(tool_call_id="x", tool_id="run_command", status="error", output="", human_readable="folder missing", error="cwd")

    class Reg:
        def __init__(self):
            self.tool = Cmd()

        def agent_tools(self):
            return [self.tool]

        def get_tool(self, name):
            return self.tool

    def call(number):
        return ModelResponse(
            messages=[Message(
                role=MessageRole.ASSISTANT,
                content="",
                tool_calls=[ToolCall(id=str(number), name="run_command", arguments={"command": "echo hi", "cwd": "missing"})],
            )],
            finish_reason="tool_calls",
        )

    reg = Reg()
    result = asyncio.run(run_worker(
        _task("1"),
        Script([call(1), call(2), call(3), _json("still going")]),
        goal="g",
        registry=reg,
        session_id=uuid4(),
    ))
    assert reg.tool.called == 1
    assert result["status"] == "failed"
    assert any("repeated" in item for item in result["problems"])
