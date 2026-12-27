"""One background worker. It sees its brief, not the main chat and not another worker's mail."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from typing import Any
from uuid import uuid4

from Kerniq.interfaces.models import GenerationOptions, Message, MessageRole, ModelRequest
from Kerniq.interfaces.tools import ToolResult
from Kerniq.security.policy import PolicyDecision

def _import_submodule(name: str):
    plug_dir = os.path.dirname(os.path.abspath(__file__))
    parent_dir = os.path.dirname(plug_dir)
    parts = name.split(".")
    path = os.path.join(parent_dir, *parts) + ".py"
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

_scheduler = _import_submodule("core.scheduler")
FileLocks = _scheduler.FileLocks
_task_manager = _import_submodule("core.task_manager")
TaskRecord = _task_manager.TaskRecord

WRITE_TOOLS = frozenset({
    "write_file",
    "edit_file",
    "create_file",
    "delete_file",
    "move_file",
    "unzip",
    "copy_file",
    "rename_file",
    "create_directory",
    "zip",
})


def _is_chat_title_task(task: TaskRecord, system_prompt: str = "") -> bool:
    """The chat name is not a worker job. Kerniq asks the main model before the run."""
    blob = "\n".join((
        str(getattr(task, "goal", "") or ""),
        str(getattr(task, "instructions", "") or ""),
        system_prompt or "",
    )).lower()
    if "chat title" not in blob and "name this chat" not in blob and "название чата" not in blob:
        return False
    cleaned_goal = _without_title_lines(str(getattr(task, "goal", "") or ""))
    cleaned_steps = _without_title_lines(str(getattr(task, "instructions", "") or ""))
    return not cleaned_goal and not cleaned_steps


def _without_title_lines(text: str) -> str:
    kept = []
    for line in (text or "").splitlines():
        low = line.lower()
        if "chat title" in low or "name this chat" in low or "название чата" in low:
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def _strip_leaked_tool_args(text: str) -> str:
    """A truncated tool-call argument sometimes continues into the system prompt."""
    raw = text or ""
    cut = len(raw)
    for marker in ('", "goal"', '", "tasks"', '", "max_iterations"', '", "system_prompt"'):
        at = raw.find(marker)
        if at >= 0:
            cut = min(cut, at)
    if cut < len(raw):
        raw = raw[:cut].rstrip().rstrip(",").rstrip()
    return raw.strip()


def kerniq_host_note(policy: Any = None) -> str:
    """The same host line Kerniq gives the main model, plus the archive rule."""
    freedom = bool(getattr(policy, "host_freedom", False))
    try:
        from Kerniq.core.agent import host_shell_hint

        host = host_shell_hint(host_freedom=freedom).strip()
    except Exception:
        host = ""
    rule = (
        "This host line comes from Kerniq. Follow it. Do not assume Linux. "
        "Do not run sh, bash, tar, or GNU coreutils unless that line says the shell is POSIX. "
        "On Windows, run_command is PowerShell. Download a GitHub repository as "
        "https://codeload.github.com/OWNER/REPO/zip/refs/heads/BRANCH. Never download the tar.gz URL on Windows. "
        "Pack and unpack with the zip and unzip tools. They read zip, tar, tar.gz, tgz, tar.bz2, tar.xz, gz, bz2, and xz. "
        "Do not unpack with the shell."
    )
    return (host + "\n\n" + rule).strip() if host else rule


def build_messages(
    task: TaskRecord,
    *,
    goal: str,
    dependency_results: dict[str, Any] | None,
    system_prompt: str = "",
    policy: Any = None,
) -> list[Message]:
    """Only this brief and the summaries of tasks this one depends on."""
    system = _strip_leaked_tool_args(_without_title_lines((system_prompt or "").strip())) or "Follow the user message. Do only that task."
    host = kerniq_host_note(policy)
    if host and host not in system:
        system = system.rstrip() + "\n\n" + host
    instructions = _without_title_lines(task.instructions)
    own_goal = _without_title_lines(task.goal) or task.goal
    overall = _without_title_lines(goal) or goal or own_goal
    lines = [
        f"Overall goal (do not redesign it): {overall}",
        f"Your task id: {task.task_id}",
        f"Your goal: {own_goal}",
        f"Instructions: {instructions or task.instructions}",
    ]
    if task.files:
        lines.append("Files: " + ", ".join(task.files))
    if task.materials:
        lines.append("Materials:\n" + task.materials[:6000])
    if task.acceptance:
        lines.append("Done when: " + "; ".join(task.acceptance))
    lines.append(
        "You may create, edit, unpack, move, and download inside the workspace. "
        "Do not repeat a tool call that just failed. Change it or stop. "
        "A shell directory must already exist and stay inside the workspace. "
        "When you finish, reply with JSON only: "
        '{"status":"completed or failed","summary":"what happened","problems":[]}'
    )
    for dep_id, raw in (dependency_results or {}).items():
        if not isinstance(raw, dict):
            continue
        summary = str(raw.get("summary") or "")[:800]
        changed = ", ".join(raw.get("changed_files") or [])
        lines.append(f"Dependency {dep_id} status {raw.get('status')}: {summary}")
        if changed:
            lines.append(f"Dependency {dep_id} changed: {changed}")
    return [
        Message(role=MessageRole.SYSTEM, content=system),
        Message(role=MessageRole.USER, content="\n".join(lines)),
    ]


def _extract_json(content: str) -> dict[str, Any] | None:
    text = (content or "").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


def parse_output(
    content: str,
    *,
    tools_used: list[str],
    created: list[str],
    changed: list[str],
    problems: list[str],
    usage: dict[str, Any],
) -> dict[str, Any]:
    data = _extract_json(content) or {}
    status = str(data.get("status") or ("completed" if content else "failed")).lower()
    if status not in ("completed", "failed", "cancelled"):
        status = "completed"

    def as_list(key: str) -> list[str]:
        value = data.get(key) or []
        if isinstance(value, str):
            return [value] if value.strip() else []
        if not isinstance(value, list):
            return []
        return [str(item) for item in value if str(item).strip()]

    merged_problems = list(dict.fromkeys(problems + as_list("problems")))
    errors = as_list("errors")
    if any(
        item == "cancelled" or item.startswith("stopped after") or item == "tool call limit reached"
        for item in merged_problems
    ):
        status = "failed"
    return {
        "status": status,
        "summary": str(data.get("summary") or (content or "")[:400])[:500],
        "detail": str(data.get("detail") or content or "")[:4000],
        "created_files": list(dict.fromkeys(as_list("created_files") + created)),
        "changed_files": list(dict.fromkeys(as_list("changed_files") + changed)),
        "problems": merged_problems,
        "errors": errors,
        "tools_used": list(dict.fromkeys(tools_used)),
        "needs_more_work": bool(data.get("needs_more_work")) or status != "completed",
        "usage": usage or (data.get("usage") if isinstance(data.get("usage"), dict) else {}),
    }


_READONLY = frozenset({"low", "read_only", "readonly"})


def _tool_specs(registry: Any, agent_tools_mode: str = "all") -> list[dict[str, Any]]:
    """Build tool specs for the agent.

    When ``agent_tools_mode`` is "read_only", only tools whose risk_level
    is low / read_only / readonly are included (plus run_agents which is
    always excluded — workers cannot call it).  When "all" every tool
    from the registry is passed through.
    """
    specs = []
    if registry is None:
        return specs
    for tool in registry.agent_tools():
        name = getattr(tool, "name", "")
        if name == "run_agents":
            continue
        if agent_tools_mode == "read_only":
            risk = str(getattr(tool, "risk_level", "medium") or "medium").lower()
            if risk not in _READONLY:
                continue
        specs.append({
            "type": "function",
            "function": {
                "name": name,
                "description": getattr(tool, "description", "") or name,
                "parameters": getattr(tool, "input_schema", None) or {"type": "object", "properties": {}},
            },
        })
    return specs


def _paths_of(arguments: dict[str, Any]) -> list[str]:
    _tm = _import_submodule("core.task_manager")
    norm_path = _tm.norm_path
    found = []
    for key in ("path", "destination", "dst", "target", "src", "source"):
        raw = (arguments or {}).get(key)
        if raw:
            found.append(norm_path(str(raw)))
    return [path for path in found if path]


def _call_key(name: str, arguments: dict[str, Any]) -> str:
    try:
        blob = json.dumps(arguments or {}, sort_keys=True, default=str)
    except (TypeError, ValueError):
        blob = str(arguments)
    return name + "\n" + blob[:500]


def _usage(response: Any) -> dict[str, Any]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return {}
    return {
        "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
        "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
    }


async def run_worker(
    task: TaskRecord,
    provider: Any,
    *,
    goal: str,
    dependency_results: dict[str, Any] | None = None,
    registry: Any = None,
    policy: Any = None,
    locks: FileLocks | None = None,
    session_id: Any = None,
    cancel_check: Any = None,
    system_prompt: str = "",
    max_rounds: int = 15,
    max_tokens: int | None = None,
    workspace: str = ".",
    agent_tools_mode: str = "all",
) -> dict[str, Any]:
    if _is_chat_title_task(task, system_prompt):
        return {
            "status": "failed",
            "summary": "Agents do not name the chat.",
            "detail": "",
            "created_files": [],
            "changed_files": [],
            "problems": ["not an agent task"],
            "errors": [],
            "tools_used": [],
            "needs_more_work": False,
            "usage": {},
        }
    messages = build_messages(
        task,
        goal=goal,
        dependency_results=dependency_results,
        system_prompt=system_prompt,
        policy=policy,
    )
    specs = _tool_specs(registry, agent_tools_mode=agent_tools_mode)
    tools_used: list[str] = []
    created: list[str] = []
    changed: list[str] = []
    problems: list[str] = []
    usage: dict[str, Any] = {}
    failed_calls: dict[str, int] = {}
    content = ""
    sid = session_id or uuid4()
    limit = task.max_context if task.max_context > 0 else None
    rounds = max(1, int(max_rounds or 15))
    token_cap: int | None = None
    if max_tokens not in (None, "", 0):
        try:
            token_cap = int(max_tokens)
        except (TypeError, ValueError):
            token_cap = None
        if token_cap is not None and token_cap < 1:
            token_cap = None
    if token_cap is not None and limit and token_cap > limit:
        token_cap = int(limit)
    last_calls: list[Any] = []
    for _round in range(rounds):
        if cancel_check is not None and cancel_check():
            problems.append("cancelled")
            break
        request = ModelRequest(
            messages=messages,
            options=GenerationOptions(temperature=0.2, max_tokens=token_cap),
            tools=specs or None,
            session_id=sid,
            metadata={"worker_id": task.worker_id, "task_id": task.task_id, "context_limit": limit},
        )
        response = await provider.generate(request)
        piece = _usage(response)
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            usage[key] = int(usage.get(key) or 0) + int(piece.get(key) or 0)
        reply = response.messages[-1] if response.messages else Message(role=MessageRole.ASSISTANT, content="")
        content = reply.content or ""
        calls = list(reply.tool_calls or [])
        last_calls = calls
        if not calls:
            break
        messages.append(reply)
        stop_worker = False
        for index, call in enumerate(calls):
            if index >= 16:
                problems.append("tool call limit reached")
                stop_worker = True
                break
            name = str(call.name or "")
            arguments = call.arguments or {}
            key = _call_key(name, arguments)
            if failed_calls.get(key, 0) >= 1:
                failed_calls[key] += 1
                problems.append("repeated a call that already failed")
                messages.append(Message(
                    role=MessageRole.TOOL,
                    content="Execution error: that exact call already failed. Do not repeat it. Change the arguments or finish.",
                    tool_call_id=call.id,
                    name=name,
                ))
                if failed_calls[key] >= 3:
                    problems.append("stopped after the same failed call")
                    stop_worker = True
                    break
                continue
            if name == "run_agents":
                problems.append("workers cannot call run_agents")
                failed_calls[key] = 1
                messages.append(Message(role=MessageRole.TOOL, content="Execution error: workers cannot call run_agents.", tool_call_id=call.id, name=name))
                continue
            paths = _paths_of(arguments)
            owner = task.worker_id or task.task_id
            if locks is not None and paths and not locks.acquire(owner, paths, read_only=name not in WRITE_TOOLS):
                problems.append("locked by another worker")
                failed_calls[key] = 1
                messages.append(Message(role=MessageRole.TOOL, content="Execution error: locked by another worker.", tool_call_id=call.id, name=name))
                continue
            tool = registry.get_tool(name) if registry is not None else None
            if tool is None:
                problems.append(f"{name} is not available")
                failed_calls[key] = 1
                messages.append(Message(role=MessageRole.TOOL, content=f"Execution error: {name} is not available.", tool_call_id=call.id, name=name))
                continue
            if policy is not None:
                decision = policy.evaluate_tool_call(name, arguments, getattr(tool, "risk_level", "medium"), tool=tool)
                if decision == PolicyDecision.DENY:
                    reason = ""
                    if name in ("run_command", "terminal"):
                        ask = getattr(policy, "terminal_block_reason", None)
                        if callable(ask):
                            reason = str(ask(str((arguments or {}).get("command") or "")) or "")
                    text = reason or f"{name} is denied by policy. It was not run."
                    problems.append(text)
                    failed_calls[key] = 1
                    messages.append(Message(role=MessageRole.TOOL, content=f"Execution error: {text}", tool_call_id=call.id, name=name))
                    continue
            try:
                from types import SimpleNamespace
                from Kerniq.core.silence import suppress_tool_cards
                ctx = SimpleNamespace(
                    last_tool_call_id=getattr(call, "id", None) or "worker",
                    workspace=workspace,
                    session_id=sid,
                    cancelled=bool(cancel_check and cancel_check()),
                    metadata={},
                    task_id=task.task_id,
                )
                token = suppress_tool_cards.set(True)
                try:
                    result = await tool.execute(arguments, ctx)
                finally:
                    suppress_tool_cards.reset(token)
            except Exception as exc:
                problems.append(str(exc))
                failed_calls[key] = 1
                messages.append(Message(role=MessageRole.TOOL, content=f"Execution error: {exc}", tool_call_id=call.id, name=name))
                continue
            failed = isinstance(result, ToolResult) and not result.success
            if failed:
                failed_calls[key] = 1
            tools_used.append(name)
            text = result.to_model_content() if isinstance(result, ToolResult) else str(result)
            if isinstance(result, ToolResult) and result.success:
                if name in ("write_file", "edit_file", "move_file", "copy_file", "rename_file"):
                    changed.extend(paths)
                elif name in ("create_file", "create_directory", "unzip"):
                    created.extend(paths)
            messages.append(Message(role=MessageRole.TOOL, content=text[:4000], tool_call_id=call.id, name=name))
        else:
            continue
        break
    else:
        if last_calls:
            problems.append(f"stopped after {rounds} steps")
    return parse_output(content, tools_used=tools_used, created=created, changed=changed, problems=problems, usage=usage)
