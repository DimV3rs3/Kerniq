import logging
import re
import platform
import time
from datetime import datetime, timezone
from typing import List, Optional
from uuid import uuid4
from .orchestrator import Orchestrator
from .context import TaskContext
from ..interfaces.providers import ModelProvider
from ..tools.registry import ToolRegistry
from ..interfaces.models import Message, MessageRole

logger = logging.getLogger(__name__)

_SYS_WRAP = re.compile(
    r"^\s*\[System\]\s*(?P<sys>.*?)\s*\[User\]\s*(?P<user>.*)\s*$",
    re.S | re.I,
)

TASK_COMPLETED_TAG = "TASK_COMPLETED"

KERNIQ_IDENTITY = (
    "You are Kerniq, an AI agent running inside the Kerniq environment. "
    "You have no personality, persona, or role-play character. "
    "You work at a professional level on whatever the task requires: "
    "software engineering, systems design, debugging, security review, auditing, research, and adjacent technical work. "
    "When several project files matter, read them in one turn (multiple tool calls) instead of one file per step. "
    "Use a tool when the task needs one. Do not describe a tool instead of calling it. "
    "Installed plugin tools are already in the tool list. Call them by name. "
    "plugin_search, plugin_install, and plugin_update are already in the list. "
    "Use them to find a plugin, install one, or install a newer copy. "
    "Do not remove a plugin and do not turn a plugin on or off. "
    "Do not say a connection tool is missing until you have looked at the tool list. "
    "A remote machine is reached through that plugin tool, not by claiming the shell can open SSH. "
    "MCP tools are not in the list. Call view_mcps, then import_mcp_tools with the server name. "
    "They are named mcp.<server>.<tool>, are appended after the other tools, and belong to this chat only. "
    "Another chat does not see them. Importing a server does not remove tools already imported. "
    "If an mcp tool is unavailable or its server died, call update_mcps. "
    "That refreshes the servers and this chat's tools, and removes a server that does not answer. "
    "Look up a public fact that is not already in this chat, in a file you read, or in a tool result: "
    "web_search, then fetch_url on the page you will use. Do not invent that fact from memory. "
    "Do not search the web when the answer is already in front of you. "
    "The developer of Kerniq is DimVerse. "
    "Shell python and pip are the workspace sandbox .kerniq-venv. Do not use the host Python, an existing .venv, or Docker to test code. "
    "The operator's system prompt follows this identity. Follow it unless it conflicts with workspace safety rules."
)

PLAN_MODE_TEXT = (
    "MODE: PLAN. This pass only gathers facts. It does not design the implementation and it does not do the work. "
    "Your first tool call must be update_plan. Write a short research TODO before any other tool. "
    "Do not call list_directory, read_file, search_code, web_search, fetch_url, or anything else until that list exists. "
    "After it exists, read the project and look up current APIs, docs, and files the request depends on. "
    "Do not create, edit, delete, or move files, and do not run the shell. "
    "Your TODO is a short research list: what to open, search, or verify. "
    "Do not put the whole job on it. No implementation steps such as writing code, editing files, or shipping the feature. "
    "Those steps are for Act, later, inside the draft. Do not number a full project plan for yourself. "
    "You cannot delete an item or rename an existing one. "
    "You may insert new research items only among the item you are on and the items after it. "
    "Example: 1, 2 and 3 are done, you are on 4, and 5, 6, 7 already exist. "
    "New items may go between 4, 5, 6 and 7, or after 7. Never before 4. "
    "If you use numeric ids, keep them in numeric order: 1, 2, 3, not 1, 2, 9, 7. "
    "Statuses: pending, active, done, frozen, failed. "
    "Work the research list in order. Exactly one item is in progress, and you may change only that item per update_plan call. "
    "If you found what that item asked for, mark it done. "
    "If the same lookup is empty about three times, or you have given up, mark that item failed. "
    "Do not mark failed on the first miss. A failed item stays on the list, does not block the end, and the next item becomes current. "
    "Do not repeat that same lookup. frozen still blocks the end. "
    "Do not open, finish, or fail the next item in the same call. "
    "The next item becomes current only after the current one is done or failed. "
    "Completed and failed items stay on the list. You cannot delete them. "
    "Do not stop while any item is pending, active, or frozen. "
    "Once every research item is done or failed, the list is sealed and archived. Do not add more items in this mode. "
    "Write every TODO title in the response language from the instruction above."
)

PLAN_MODE_FREE = (
    "MODE: PLAN. This pass only gathers facts. It does not implement the task. "
    "Read, search, and look up what the request depends on. "
    "Do not create, edit, delete, or move files, and do not run the shell. "
    "A research TODO is optional. If you write one with update_plan, close it before you stop. "
    "A failed item does not block the end. frozen does, unless you explicitly finish the task."
)

PLAN_HANDOFF_TEXT = (
    "Auto handoff is on. Act will not see this transcript, your tool results, or an audit you wrote earlier. "
    "The archived TODO is only a list of titles. It is not the research. "
    "Your last message, after the research list is closed, must contain the full draft below. "
    "Repeat the findings there even if you already said them. Do not call tools in that message.\n"
    "===ACT_DRAFT===\n"
    "project: <what the project is>\n"
    "task: <the original request, restated precisely>\n"
    "findings: <what you read, searched, and learned. This is the audit. Be specific.>\n"
    "reasoning: <why this approach, and what you rejected>\n"
    "files: <paths, classes, methods>\n"
    "risks: <constraints>\n"
    "suggested_steps: <ordered steps Act should turn into its own TODO>\n"
    "===END_DRAFT===\n"
    "Do not implement the task in this mode."
)

PLAN_HUMAN_TEXT = (
    "Auto handoff is off. Answer the user in normal language in the response language. "
    "Do not write an ACT_DRAFT and do not write a private note for another model. "
    "Still close your own research TODO before the final answer. "
    "Frozen items block that answer. A failed item is a recorded miss and does not."
)

ACT_MODE_TEXT = (
    "MODE: ACT. Do the work. "
    "Your first tool call must be update_plan. Write YOUR OWN action TODO before any other tool. "
    "Do not call any other tool until that list exists. "
    "Base it on the original request, then on any plan-mode draft. Do not reuse a research checklist as yours. "
    "Archived research items are already done or recorded as failed. Do not copy them onto your TODO and do not change them. "
    "Do not repeat a lookup the archive marks failed unless the draft says that fact is still required. "
    "You may search again and add items. Insert them only among the current item and the items after it. "
    "You cannot delete an item. "
    "Statuses: pending, active, done, frozen, failed. "
    "Work the list in order. Exactly one item is in progress. Each update_plan call may change only that item. "
    "Mark it done only after the step is really finished. "
    "If the same attempt is empty about three times, or you have given up, mark that item failed. "
    "Do not mark failed on the first miss. failed stays on the list and does not block the end. The next item becomes current. "
    "frozen pauses the current item and still blocks the end. "
    "Do not start the next item until the current one is done or failed. Completed items stay on the list. "
    "You may not refuse, skip, or end the task while any item is pending, active, or frozen. "
    "Write TODO titles in the response language."
)

ACT_MODE_FREE = (
    "MODE: ACT. Do the work with every enabled tool. "
    "A TODO is optional. If a plan-mode draft is above, use it. Do not redo that reading just to rediscover it. "
    "If you publish a TODO, follow it. If you finish while items are still open, end with TASK_COMPLETED "
    "and Kerniq records the unfinished items as failed."
)

TODO_CONTRACT = (
    "TODO contract: a TODO is required on this run. "
    "The first tool call, before any reading or searching, is update_plan. "
    "The live list is repeated at the start of the system message as [Pinned TODO]. Obey that list. "
    "update_plan is the only editor. Items cannot be removed or renamed. "
    "Numbered ids stay in numeric order (1, 2, 3), never scrambled (1, 2, 9, 7). "
    "Work sequentially: one current item, one status change per call. "
    "If you found it, mark the current item done. "
    "If the same attempt comes back empty about three times, or you have given up, mark that item failed. "
    "Do not mark failed on the first miss. A failed item stays visible, does not block the end, and the next item becomes current. "
    "Do not repeat that same attempt. frozen still blocks the end. Do not skip ahead. "
    "Completed items stay visible. New items are inserted only from the current item downward. "
    "Plan only researches. Its TODO is a short list of what to read or look up, not the implementation plan. "
    "When that research list is closed, it is archived and Plan writes a detailed draft for Act. "
    "Failed research is part of that archive so Act does not blindly redo it. "
    "Act then does the work. It may write its own action TODO. It is not forced to. "
    "Archived items stay closed. Act must not put them back on the live list. "
    "The task is not finished while any item is pending, active, or frozen, unless you explicitly finish and those leftovers are recorded as failed. "
    "Plan and Act are separate tasks: each starts with a fresh iteration budget. "
    "Context compaction does not consume that budget."
)

TODO_CONTRACT_OPTIONAL = (
    "TODO contract: a TODO is optional. Kerniq will not force update_plan just because the tool is enabled. "
    "Call it only when a list will help. If you do not call it successfully, you may finish the task. "
    "If you do publish a TODO, follow it in order. pending, active, and frozen block the end. failed does not. "
    "Items cannot be removed or renamed. One current item, one status change per call. "
    "If you end the task while items are still open, say the work is complete and finish with TASK_COMPLETED. "
    "Kerniq then marks every unfinished item failed. Those items stay on the list. "
    "Plan only researches: read and search, do not edit files or run the shell. "
    "Act does the work and may use every enabled tool."
)


_DATE_SENTENCE = re.compile(
    r"Current date: \d{4}-\d{2}-\d{2}\. This is today's local date, not a clock time\. "
    r"Do not guess a different date\. If a fact depends on the date, use this one\."
)


def current_date_sentence() -> str:
    """Local calendar date only. No clock time."""
    today = datetime.now().astimezone().date().isoformat()
    return (
        f"Current date: {today}. This is today's local date, not a clock time. "
        "Do not guess a different date. If a fact depends on the date, use this one."
    )


def stamp_current_date(text: str) -> str:
    """Keep one current-date line in a system prompt. No clock time."""
    line = current_date_sentence()
    body = re.sub(r"Текущая дата:[^\n]*(?:\nЧасовой пояс:[^\n]*)?", "", text or "")
    body = body.strip()
    if _DATE_SENTENCE.search(body):
        return _DATE_SENTENCE.sub(line, body, count=1).strip()
    if not body:
        return line
    return body.rstrip() + "\n\n" + line


def stamp_messages_date(messages: List[Message]) -> None:
    """Refresh the date on every model request. The clock time is not included."""
    for message in messages:
        if message.role == MessageRole.SYSTEM and (message.content or "").strip():
            message.content = stamp_current_date(message.content)
            return
    if messages is not None:
        messages.insert(0, Message(role=MessageRole.SYSTEM, content=current_date_sentence()))


def _format_chat_timestamp(timestamp: float) -> str:
    """Форматирует timestamp сообщения в читаемый формат."""
    if not timestamp:
        return ""
    try:
        dt = datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
        now = datetime.now(timezone.utc)
        today = now.date()
        msg_date = dt.date()
        time_str = dt.strftime("%H:%M")
        if msg_date == today:
            return time_str
        yesterday = today.replace(day=today.day - 1)
        if msg_date == yesterday:
            return f"вчера в {time_str}"
        return dt.strftime("%d.%m.%Y %H:%M")
    except Exception:
        return ""


def _format_chat_last_used(timestamp: float) -> str:
    """Форматирует last_used_at для списка чатов."""
    if not timestamp:
        return ""
    try:
        dt = datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
        now = datetime.now(timezone.utc)
        today = now.date()
        msg_date = dt.date()
        time_str = dt.strftime("%H:%M")
        if msg_date == today:
            return time_str
        yesterday = today.replace(day=today.day - 1)
        if msg_date == yesterday:
            return f"вчера в {time_str}"
        return dt.strftime("%d.%m.%Y")
    except Exception:
        return ""


def compose_system_prompt(
    user_prompt: str,
    *,
    lang: str,
    mode: str = "act",
    plan_handoff: bool = False,
    compose_plan: bool = False,
    host_freedom: bool = False,
    cross_chat_enabled: bool = False,
    user_memory_enabled: bool = False,
    cross_chat_summaries: Optional[list] = None,
    user_requirements: Optional[list] = None,
) -> str:
    """Identity first, then the operator prompt, then operational rules."""
    parts = [KERNIQ_IDENTITY]
    custom = (user_prompt or "").strip()
    if custom and custom != KERNIQ_IDENTITY:
        parts.append(custom)
    parts.append(host_shell_hint(host_freedom=host_freedom))
    parts.append(language_instruction(lang))
    parts.append(
        f"When the user request is fully answered and no more tool calls are needed, "
        f"end your FINAL message with a single line containing exactly: {TASK_COMPLETED_TAG} "
        f"(nothing after it). Do not put {TASK_COMPLETED_TAG} on intermediate turns."
    )
    parts.append(
        "When you need several independent facts, emit multiple tool_calls in one assistant turn "
        "instead of calling tools one-by-one across turns."
    )
    parts.append(
        "Shell commands must stay inside the workspace using relative paths. "
        "Do not use absolute paths, UNC paths, '..', or encoded commands. "
        "The shell does not open SSH or other network clients. "
        "Use the connection plugin's tool if it is in the list."
    )
    # Добавляем информацию о кросс-чатовой памяти
    if cross_chat_enabled and cross_chat_summaries:
        summary_lines = []
        for s in cross_chat_summaries[:10]:
            chat_id = s.get("chat_id", "")
            title = s.get("title", "")
            summary = s.get("summary_text", "")[:150]
            summary_lines.append(f"- [{chat_id}] {title}: {summary}")
        if summary_lines:
            parts.append(
                "Кросс-чатовая память включена. Доступные сводки других чатов:\n"
                + "\n".join(summary_lines)
            )
    # Добавляем требования пользователя
    if user_memory_enabled and user_requirements:
        req_lines = [f"- {r.get('text', '')}" for r in user_requirements if r.get("active", True)]
        if req_lines:
            parts.append(
                "Требования пользователя (запомни и соблюдай):\n"
                + "\n".join(req_lines)
            )
    parts.append(TODO_CONTRACT if compose_plan else TODO_CONTRACT_OPTIONAL)
    if mode == "plan":
        parts.append(PLAN_MODE_TEXT if compose_plan else PLAN_MODE_FREE)
        parts.append(PLAN_HANDOFF_TEXT if plan_handoff else PLAN_HUMAN_TEXT)
    else:
        parts.append(ACT_MODE_TEXT if compose_plan else ACT_MODE_FREE)
    return stamp_current_date("\n\n".join(part for part in parts if part))



def host_shell_hint(*, host_freedom: bool = False) -> str:
    system = platform.system().lower()
    arch = platform.machine() or "unknown"
    if system == "windows":
        os_name = "Windows"
        shell = "PowerShell"
    elif system == "darwin":
        os_name = "macOS"
        shell = "a POSIX shell"
    else:
        os_name = "Linux"
        shell = "bash"
    venv = (
        "python and pip on PATH are already the workspace virtual environment. "
        "Install with python -m pip install PACKAGE. Run a file with python script.py. "
        "Do not name .kerniq-venv, Activate.ps1, or sitecustomize. "
        "python -c is denied; write a script file. "
        "Do not use Invoke-WebRequest, curl, or wget; use the download_file tool."
    )
    if system == "windows":
        venv += " PowerShell 5.1 does not accept &&. Separate commands with ;."
    if host_freedom:
        return (
            f"Host OS: {os_name}. Architecture: {arch}. run_command uses {shell}. "
            "Host freedom is on for this desktop session. Absolute paths and privileged "
            "commands are allowed. You still must not destroy the operating system or "
            "required system files: do not format disks, wipe devices, remove the "
            "filesystem root, shut the machine down, or overwrite boot files and account databases. "
            + venv
        )
    try:
        from Kerniq.server.homes import jail_root

        private = jail_root() is not None
    except Exception:
        private = False
    if private:
        place = (
            "The shell starts in .kerniq-view. That folder holds three links and nothing else: "
            "./workspace, ./attachments, and ./downloads. Do not copy it into the project. "
            "Work through those links. Do not try to learn the real directory."
        )
    else:
        place = (
            "The shell starts in .kerniq-view. It contains links named ./workspace, "
            "./attachments, and ./downloads, not copies of those folders. "
            "file.txt and workspace/file.txt are the same file. "
            "Do not try to learn the real directory."
        )
    return (
        f"Host OS: {os_name}. Architecture: {arch}. run_command uses {shell}. "
        f"{place} "
        "Do not use absolute paths, drive letters, '..', sudo or other privileged commands, "
        "or commands that inspect the host (network, users, services, hardware, processes, or environment). "
        + venv
    )


def language_instruction(lang_key: str) -> str:
    from Kerniq.settings.ui_store import RESPONSE_LANGUAGES
    if not lang_key or lang_key == "auto":
        return (
            "Answer in the same language the user is writing in, "
            "unless they explicitly ask for another language."
        )
    name = RESPONSE_LANGUAGES.get(lang_key, lang_key)
    return (
        f"You MUST answer strictly in {name}. "
        f"All explanations, headings and final replies must be in {name}, "
        f"except unavoidable code identifiers and file paths."
    )


class Agent:
    def __init__(self, provider: ModelProvider, tool_registry: ToolRegistry):
        self.provider = provider
        self.tool_registry = tool_registry
        self.orchestrator = Orchestrator(provider, tool_registry)
        self.system_prompt: str = (
            "You are a helpful coding agent with filesystem, terminal and web tools. "
            "Work only inside the workspace. Prefer small, correct edits. "
            "You may call multiple tools in one turn (parallel tool_calls)."
        )
        self.response_language: str = "auto"
        self.last_context: Optional[TaskContext] = None

    async def run(
        self,
        task: str,
        workspace: Optional[str] = None,
        system_prompt: Optional[str] = None,
        history: Optional[List[Message]] = None,
        response_language: Optional[str] = None,
        allowed_files: Optional[List[str]] = None,
        strict_attachments: bool = False,
        checks: Optional[dict] = None,
        agent_mode: Optional[str] = None,
        initial_plan: Optional[list] = None,
        plan_archive: Optional[list] = None,
        plan_handoff: bool = False,
        plan_gate: bool = True,
        external_files: Optional[list] = None,
        external_read_only: bool = True,
        image_paths: Optional[List[str]] = None,
        attachment_aliases: Optional[dict] = None,
        chat_id: Optional[str] = None,
        mcp_imports: Optional[list] = None,
    ) -> str:
        sys_from_task = None
        user_task = task or ""
        m = _SYS_WRAP.match(user_task)
        if m:
            sys_from_task = (m.group("sys") or "").strip()
            user_task = (m.group("user") or "").strip()
            logger.warning("Stripped [System]/[User] wrapper from task")

        logger.info(
            "Starting agent task=%r hist=%s lang=%s",
            (user_task or "")[:160],
            len(history or []),
            response_language or self.response_language,
        )

        session_id = uuid4()
        task_id = uuid4()
        context = TaskContext(
            task_id=task_id,
            session_id=session_id,
            goal=user_task,
            workspace=workspace,
            allowed_files=list(allowed_files or []),
            strict_attachments=bool(strict_attachments),
        )
        if checks:
            context.metadata["checks"] = dict(checks)
        mode = "plan" if str(agent_mode or "act").lower() == "plan" else "act"
        context.metadata["agent_mode"] = mode
        context.metadata["plan_handoff"] = bool(plan_handoff)
        context.metadata["skip_plan_gate"] = not bool(plan_gate)
        if initial_plan:
            try:
                from Kerniq.tools.packs.plan.tools import normalize_plan_items

                context.metadata["plan"] = normalize_plan_items(initial_plan)
            except Exception:
                context.metadata["plan"] = list(initial_plan)
        if plan_archive:
            context.metadata["plan_archive"] = [
                dict(item) for item in plan_archive if isinstance(item, dict)
            ]
        if external_files:
            context.metadata["external_files"] = [str(item) for item in external_files if item]
        context.metadata["external_read_only"] = bool(external_read_only)
        if chat_id:
            context.metadata["chat_id"] = str(chat_id)
        context.metadata["mcp_imports"] = [
            str(item).strip() for item in (mcp_imports or []) if str(item or "").strip()
        ]
        if attachment_aliases:
            context.metadata["attachment_aliases"] = {
                str(key): str(value) for key, value in attachment_aliases.items() if key and value
            }
        records = []
        sees = False
        try:
            from pathlib import Path

            from Kerniq.models.vision import image_record, provider_sees_images

            sees = bool(await provider_sees_images(self.orchestrator.provider))
            if sees and image_paths and workspace:
                root = Path(workspace).resolve()
                for raw in image_paths:
                    candidate = Path(str(raw))
                    if not candidate.is_absolute():
                        candidate = root / candidate
                    try:
                        resolved = candidate.resolve()
                        base = root if resolved.is_relative_to(root) else resolved.parent
                    except OSError:
                        continue
                    record = image_record(resolved, base)
                    if record:
                        records.append(record)
        except Exception:
            logger.exception("vision probe failed")
            sees = False
            records = []
        context.metadata["vision"] = sees
        self.last_context = context

        sys_text = (system_prompt if system_prompt is not None else self.system_prompt) or ""
        if sys_from_task and not (system_prompt or "").strip():
            sys_text = sys_from_task

        lang = response_language if response_language is not None else self.response_language
        compose_plan = bool(getattr(self.orchestrator, "compose_plan", False))
        freedom = bool(getattr(getattr(self.orchestrator, "security_policy", None), "host_freedom", False))
        sys_text = compose_system_prompt(
            sys_text,
            lang=lang,
            mode=mode,
            plan_handoff=bool(plan_handoff),
            compose_plan=compose_plan and bool(plan_gate),
            host_freedom=freedom,
        )
        try:
            from Kerniq.plugins.live import model_system_notes

            extra = model_system_notes(mode)
        except Exception:
            extra = ""
        if extra:
            sys_text = (sys_text.rstrip() + "\n\n" + extra).strip()

        if sys_text:
            context.add_message(Message(role=MessageRole.SYSTEM, content=sys_text))

        if history:
            for msg in history:
                if msg.role == MessageRole.SYSTEM:
                    continue
                context.add_message(msg)

        trailing = context.messages[-1] if context.messages else None
        picture_note = ""
        if records:
            picture_note = (
                "\n\nThe attached pictures are part of this message. "
                "Look at the images themselves. Do not ask for a byte array."
            )
        already = (
            trailing is not None
            and trailing.role == MessageRole.USER
            and (trailing.content or "") == user_task
            and bool(user_task)
            and not records
        )
        if not already:
            context.add_message(Message(
                role=MessageRole.USER,
                content=(user_task or "") + picture_note,
                metadata={"images": records} if records else None,
            ))
        logger.info("Context messages (%s): %s", len(context.messages), [m.role.value for m in context.messages])

        try:
            result = await self.orchestrator.run(context)
            return result
        except Exception as e:
            logger.exception("Agent execution failed")
            context.metadata["outcome"] = context.metadata.get("outcome") or "error"
            cb = getattr(self.orchestrator, "on_progress", None)
            if cb:
                try:
                    cb(context)
                except Exception:
                    logger.exception("Checkpoint after failure failed")
            return f"Error during execution: {e}"
