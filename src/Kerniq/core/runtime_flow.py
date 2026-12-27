"""Shared run policy for the CLI and the UI shell.

The UI does not own these decisions. It only displays what this module does.
"""

from __future__ import annotations

import logging
from typing import Optional
from uuid import uuid4

from Kerniq.interfaces.models import GenerationOptions, Message, MessageRole, ModelRequest

logger = logging.getLogger(__name__)

_OVERFLOW_MARKERS = (
    "context length",
    "maximum context",
    "context window",
    "context_length_exceeded",
    "too many tokens",
    "prompt is too long",
    "input is too long",
    "exceeds the context",
    "exceeds the model's context",
    "n_ctx",
    "tokens to keep",
    "requested tokens exceed",
)


def is_context_overflow(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(marker in text for marker in _OVERFLOW_MARKERS)


def compose_plan_allowed(registry) -> bool:
    """True when update_plan is enabled and included in Plan mode.

    A disabled tool is not in the registry. Opting the plan tool out of Plan
    also turns "Build a plan" off. Act can still use the tool when it is enabled.
    """
    if registry is None or not hasattr(registry, "list_tools"):
        return False
    try:
        tools = registry.list_tools() or []
    except Exception:
        return False
    for tool in tools:
        if str(getattr(tool, "name", "") or "") != "update_plan":
            continue
        if getattr(tool, "agent_visible", True) is False:
            continue
        if bool(getattr(tool, "include_in_plan", False)):
            return True
    return False


def apply_runtime(orchestrator, ui) -> None:
    """Copy agent/api/chat limits onto the orchestrator.

    ``max_tokens`` is not raised here. ``clamp_output_tokens`` applies the
    model window once that window is known.
    """
    agent = ui.agent
    api = ui.api
    chat = ui.chat
    if getattr(agent, "max_iterations", None) is not None:
        orchestrator.max_iterations = int(agent.max_iterations)
    retries = int(getattr(agent, "loop_retries", None) or 4)
    orchestrator.max_content_loop_hits = max(1, retries)
    orchestrator.max_identical_tool_streak = max(2, retries)
    orchestrator.max_plan_continuations = max(1, retries)
    want = bool(getattr(chat, "compose_plan", False))
    already = getattr(orchestrator, "compose_plan", None)
    if already is False:
        want = False
    if not compose_plan_allowed(getattr(orchestrator, "tool_registry", None)):
        want = False
    orchestrator.compose_plan = want
    orchestrator.finish_open_plan = False
    orchestrator.generation_options = GenerationOptions(
        temperature=api.temperature if api.temperature is not None else 0.7,
        max_tokens=api.max_tokens,
        streaming=bool(getattr(chat, "streaming", False)),
    )


# Empty context used to be omitted. LM Studio then loads the model's
# advertised maximum (262144) and several slots. That KV cache does not
# fit, fit aborts, and the first prompt dies with a CUDA error.
LM_STUDIO_SAFE_CONTEXT = 32768


def clamp_output_tokens(requested, context_limit: int):
    """Cap a reply.

    Empty or auto stays unset: the request omits max_tokens and the model
    uses its own maximum. A number the user typed is kept, but never above
    the loaded window. Do not invent an 8192 default – that is not the
    setting the user chose.
    """
    limit = int(context_limit or 0)
    if requested is None or requested == "":
        return None
    try:
        value = int(requested)
    except (TypeError, ValueError):
        return None
    if value < 1:
        return None
    if limit > 0 and value > limit:
        value = limit
    return value


async def probe_context_limit(provider, model: str) -> int:
    want = (model or "").strip()
    try:
        models = await provider.list_models() if hasattr(provider, "list_models") else []
    except Exception:
        return 0
    loaded_fallback = 0
    catalog_fallback = 0
    for item in models or []:
        mid = str(item.get("id") or item.get("key") or "")
        if "embed" in mid.lower() or "rerank" in mid.lower():
            continue
        limit = (
            item.get("loaded_context_length")
            or item.get("context_length")
            or item.get("max_context_length")
            or item.get("context")
        )
        if not limit:
            continue
        loaded = bool(item.get("loaded_instances") or item.get("loaded_context_length"))
        from Kerniq.models.identity import same_model

        if want and same_model(mid, want):
            return int(limit)
        if loaded and not loaded_fallback:
            loaded_fallback = int(limit)
        if not catalog_fallback:
            catalog_fallback = int(limit)
    if want:
        return 0
    return int(loaded_fallback or catalog_fallback or 0)


def _load_accepts_kw(provider, name: str) -> bool:
    """True when ``load_model`` accepts this keyword. Other providers must not see it."""
    import inspect

    fn = getattr(provider, "load_model", None)
    if fn is None:
        return False
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return any(
        param.kind is inspect.Parameter.VAR_KEYWORD or param.name == name
        for param in params.values()
    )


def _load_accepts_context(provider) -> bool:
    """True when ``load_model`` can take a context window. Other providers must not see the kwarg."""
    return _load_accepts_kw(provider, "context_length")


async def use_model_for_mode(provider, api, mode: str, context_length: int | None = None) -> Optional[str]:
    """Point the provider at the model for this mode.

    Plan uses ``api.model``. Act uses ``api.act_model`` when split models
    are on, otherwise the same model. Shells call this and only display
    the result. Returns an error string, or None when the switch worked
    or was not needed. LM Studio also reloads when the saved context
    length is not the one the model was loaded with.
    """
    plan_model = str(getattr(api, "model", "") or "").strip()
    act_model = str(getattr(api, "act_model", "") or "").strip()
    split = bool(getattr(api, "split_models", False))
    target = act_model if mode == "act" and split and act_model else plan_model
    provider_id = str(getattr(api, "provider", "") or getattr(provider, "provider_id", "") or "")
    if not target:
        if hasattr(provider, "resolve_auto_model") and not str(getattr(provider, "model", "") or "").strip():
            try:
                resolved = await provider.resolve_auto_model()
            except Exception:
                logger.exception("auto model resolve failed")
                resolved = None
            if resolved and hasattr(provider, "model"):
                provider.model = str(resolved)
                logger.info("auto model for %s mode is %s", mode, resolved)
        return None
    already = False
    if hasattr(provider, "model_is_loaded"):
        try:
            already = bool(await provider.model_is_loaded(target))
        except Exception:
            logger.exception("loaded-model check failed")
            already = False
    requested = context_length
    if requested is None:
        requested = getattr(api, "context_length", None)
    try:
        requested = int(requested) if requested else None
    except (TypeError, ValueError):
        requested = None
    if requested is not None and requested < 1:
        requested = None
    explicit_context = requested is not None
    temperature = getattr(api, "temperature", None)
    try:
        temperature = float(temperature) if temperature is not None else None
    except (TypeError, ValueError):
        temperature = None
    accepts_context = provider_id == "lm_studio" and _load_accepts_context(provider)
    # Empty means the model's own maximum. Do not substitute a fixed window.
    # Temperature stays on the chat request. LM Studio's load endpoint rejects
    # the field, and reloading just to send it replaces a working model.
    needs_load = accepts_context and explicit_context
    if already and not needs_load:
        if hasattr(provider, "model"):
            provider.model = target
        logger.info("Model for %s mode is already loaded: %s", mode, target)
        return None
    current = str(getattr(provider, "model", "") or "").strip()
    if current == target and not hasattr(provider, "load_model") and provider_id != "lm_studio":
        return None
    try:
        if hasattr(provider, "load_model"):
            if accepts_context:
                await provider.load_model(target, context_length=requested)
            else:
                await provider.load_model(target)
        elif provider_id == "ollama":
            import httpx

            base = str(getattr(provider, "base_url", "") or getattr(api, "base_url", "") or "http://127.0.0.1:11434").rstrip("/")
            if base.endswith("/v1"):
                base = base[:-3]
            body = {"model": target, "keep_alive": "10m"}
            if requested:
                body["options"] = {"num_ctx": requested}
            async with httpx.AsyncClient(timeout=30) as client:
                await client.post(base + "/api/generate", json=body)
        if hasattr(provider, "model"):
            provider.model = target
        logger.info(
            "Model for %s mode is %s (context=%s temperature=%s)",
            mode,
            target,
            requested or "model max",
            temperature if temperature is not None else "model default",
        )
        return None
    except Exception as exc:
        logger.exception("model switch failed")
        return str(exc)


async def route_mode(provider, task: str, *, compose_plan: bool) -> str:
    """Ask the model whether the request needs a research plan. Core, not the UI.

    A thinking model often leaves the word in reasoning and the content empty.
    An empty or unclear verdict is ACT. Reading, reviewing, and finding bugs
    are ACT even when they open many files. The call is not capped at a handful
    of tokens: that cut the thought off before the model could answer.
    """
    if not compose_plan:
        return "act"
    from Kerniq.core.agent import stamp_current_date

    request = ModelRequest(
        messages=[
            Message(
                role=MessageRole.SYSTEM,
                content=stamp_current_date(
                    "You route one user request. You may think first. "
                    "The last line of your answer must be a single word: PLAN or ACT. "
                    "ACT if the user wants an answer, a review, a bug list, an explanation, "
                    "a summary, or one change. Reading or searching many files is still ACT. "
                    "PLAN only if the user wants a design or a multi-step implementation "
                    "that must be studied before any file is changed. "
                    "If unsure, the last line is ACT."
                ),
            ),
            Message(role=MessageRole.USER, content=side_task_text(task)),
        ],
        session_id=uuid4(),
        tools=None,
        options=GenerationOptions(
            temperature=0,
            max_tokens=None,
            streaming=False,
            extra_params={},
        ),
        metadata={"kerniq_internal": "route"},
    )
    try:
        response = await provider.generate(request)
    except Exception:
        logger.exception("plan/act verdict failed")
        return "act"
    verdict = route_word(response)
    if verdict == "PLAN":
        return "plan"
    return "act"


def side_task_text(text: str, limit: int = 16000) -> str:
    """Keep the start and the end of a long user request.

    A cut that keeps only the opening drops the actual ask when it is at the end.
    """
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw
    tail = min(5000, max(1000, limit // 3))
    head = max(0, limit - tail - 24)
    return raw[:head].rstrip() + "\n\n[middle omitted]\n\n" + raw[-tail:].lstrip()


def chat_title_request(text: str) -> ModelRequest:
    """One short naming call. No token cap, so a thinking model can finish."""
    from Kerniq.core.agent import stamp_current_date

    body = side_task_text(text) or "New chat"
    return ModelRequest(
        messages=[
            Message(
                role=MessageRole.SYSTEM,
                content=stamp_current_date(
                    "Name this chat. You may think first. "
                    "The last line must be the title alone: at most four words, no quotes. "
                    "Name what the user wants, not the first words of the message."
                ),
            ),
            Message(role=MessageRole.USER, content=body),
        ],
        session_id=uuid4(),
        tools=None,
        options=GenerationOptions(
            temperature=0.2,
            max_tokens=None,
            streaming=False,
            extra_params={},
        ),
        metadata={"kerniq_internal": "title"},
    )


def clean_chat_title(raw: str) -> str:
    line = (raw or "").strip().strip("\"'`").strip()
    if not line or len(line) > 80:
        return ""
    noisy = sum(ch.isdigit() or ch in ".,-eE" for ch in line)
    if noisy > len(line) * 0.5:
        return ""
    words = line.split()
    if len(words) > 6:
        line = " ".join(words[:4])
    return line


def title_from_response(response) -> str:
    """Last short line of the answer, then of the reasoning. Thinking is not the title."""
    content = ""
    reasoning = ""
    if response is not None:
        for msg in getattr(response, "messages", None) or []:
            content = (getattr(msg, "content", None) or content or "")
            meta = getattr(msg, "metadata", None) or {}
            if isinstance(meta, dict) and meta.get("reasoning"):
                reasoning = str(meta.get("reasoning"))
        meta = getattr(response, "metadata", None) or {}
        if isinstance(meta, dict) and meta.get("reasoning"):
            reasoning = str(meta.get("reasoning"))
    for source in (content, reasoning):
        lines = [line.strip() for line in (source or "").splitlines() if line.strip()]
        for line in reversed(lines):
            title = clean_chat_title(line)
            if title:
                return title
    return ""


def route_word(response) -> str:
    """Last standalone PLAN or ACT in content or reasoning. Empty if neither."""
    import re

    chunks: list[str] = []
    if response is not None:
        for msg in getattr(response, "messages", None) or []:
            chunks.append(getattr(msg, "content", None) or "")
            meta = getattr(msg, "metadata", None) or {}
            if isinstance(meta, dict) and meta.get("reasoning"):
                chunks.append(str(meta.get("reasoning")))
        meta = getattr(response, "metadata", None) or {}
        if isinstance(meta, dict) and meta.get("reasoning"):
            chunks.append(str(meta.get("reasoning")))
    hits = re.findall(r"\b(PLAN|ACT)\b", "\n".join(chunks).upper())
    return hits[-1] if hits else ""


def promote_reasoning(response) -> bool:
    """Copy a long reasoning trace into empty assistant content.

    Thinking models leave the actual reply in reasoning and content blank.
    That used to be stored as an empty finish and the answer was dropped.
    """
    if response is None:
        return False
    meta = getattr(response, "metadata", None) or {}
    fallback = str(meta.get("reasoning") or "").strip() if isinstance(meta, dict) else ""
    changed = False
    for msg in getattr(response, "messages", None) or []:
        if getattr(msg, "tool_calls", None):
            continue
        if (getattr(msg, "content", None) or "").strip():
            continue
        reasoning = ""
        msg_meta = getattr(msg, "metadata", None) or {}
        if isinstance(msg_meta, dict):
            reasoning = str(msg_meta.get("reasoning") or "").strip()
        if len(reasoning) < 80:
            reasoning = fallback if len(fallback) >= 80 else ""
        if len(reasoning) < 80:
            continue
        msg.content = reasoning
        changed = True
    return changed


def extract_draft(text: str, *, strict: bool = False) -> str:
    raw = text or ""
    start = raw.find("===ACT_DRAFT===")
    end = raw.find("===END_DRAFT===")
    if start >= 0 and end > start:
        return raw[start + len("===ACT_DRAFT==="):end].strip()
    if strict:
        return ""
    prose = raw.split("===ACT_DRAFT===")[0].strip()
    return prose[:4000]


def strip_draft(text: str) -> str:
    raw = text or ""
    start = raw.find("===ACT_DRAFT===")
    if start < 0:
        return raw.strip()
    return raw[:start].strip()


def plan_research_record(messages, final: str = "") -> str:
    """What Act actually needs from Plan.

    The archived TODO is only titles. The audit is often written before the
    list exists, so the last message alone is not the research. Prefer a real
    ACT_DRAFT, and keep earlier findings when that block is missing or thin.
    """
    drafts: list[str] = []
    prose: list[str] = []
    seen = set()
    rows = list(messages or [])
    if final:
        rows.append(Message(role=MessageRole.ASSISTANT, content=final))
    for msg in rows:
        if getattr(msg, "role", None) != MessageRole.ASSISTANT:
            continue
        text = (msg.content or "").strip()
        if not text or text.startswith("[kerniq]"):
            continue
        drafted = extract_draft(text, strict=True)
        if drafted and drafted not in seen:
            seen.add(drafted)
            drafts.append(drafted)
        clean = strip_draft(text)
        if clean and "===ACT_DRAFT===" not in text and clean not in seen:
            seen.add(clean)
            prose.append(clean)
    notes = "\n\n".join(prose).strip()
    if len(notes) > 14000:
        notes = notes[:7000] + "\n\n…[middle omitted]…\n\n" + notes[-7000:]
    if drafts:
        body = drafts[-1]
        if len(body) < 400 and notes and notes not in body:
            return body + "\n\nEarlier findings from the same plan run:\n" + notes
        return body
    if not notes:
        return ""
    return (
        "Plan mode did not write an ACT_DRAFT. "
        "These are the findings it did write. Use them. Do not redo the reading just to rediscover them.\n\n"
        + notes
    )


def act_followup_task(user_task: str, draft: str, *, max_iterations: int) -> str:
    return (
        "You are in ACT. Plan mode is finished and its iteration budget does not carry over. "
        f"Yours starts at zero (limit {max_iterations}). Context compaction does not spend iterations.\n"
        "The text under Draft is the research. The archived TODO is only titles of finished lookups. "
        "Do not treat those titles as the audit. Do not redo the reading just to rediscover the draft.\n"
        "Every enabled tool is available. A new action TODO is optional. "
        "Write one with update_plan only if it helps. Kerniq does not force it. "
        "If you do write one, follow it. Statuses: pending, active, done, frozen, failed. "
        "failed stays on the list and does not block the end. frozen does. "
        "If you finish while items are still open, end with TASK_COMPLETED. "
        "Kerniq records the unfinished items as failed.\n\n"
        "Draft from plan mode:\n"
        + (draft or "(no draft)")
        + "\n\nOriginal request:\n"
        + (user_task or "")
    )


def open_plan_items(context) -> list:
    if context is None:
        return []
    raw = (context.metadata or {}).get("plan") or []
    if not isinstance(raw, list):
        return []
    return [
        item for item in raw
        if isinstance(item, dict) and str(item.get("status") or "") not in ("done", "skipped", "failed")
    ]


def handoff_archive(context) -> list:
    """Closed Plan items kept for Act. Ids are namespaced so Act can number from 1.

    The archive is memory of finished research. It is not Act's live TODO.
    """
    if context is None:
        return []
    meta = getattr(context, "metadata", None) or {}
    rows = []
    seen = set()
    for source in (meta.get("plan_archive") or [], meta.get("plan") or []):
        if not isinstance(source, list):
            continue
        for item in source:
            if not isinstance(item, dict):
                continue
            status = str(item.get("status") or "")
            if status not in ("done", "skipped", "failed"):
                continue
            item_id = str(item.get("id") or "").strip()
            title = str(item.get("title") or "").strip()
            if not item_id or not title:
                continue
            if not item_id.startswith("research:"):
                item_id = "research:" + item_id
            if item_id in seen:
                continue
            seen.add(item_id)
            rows.append({"id": item_id, "title": title, "status": status})
    return rows


async def attach_compactor(orchestrator, workspace_config) -> None:
    """Load the compaction plugin when it is installed. Absence is not an error."""
    try:
        from Kerniq.plugins.manager import PluginManager
        from Kerniq.plugins.base import PluginContext
        from Kerniq.devtools.paths import find_plugins_dirs

        def _ctx():
            return PluginContext(
                logger=logger,
                config=workspace_config,
                event_bus=None,
                tool_registry=None,
            )

        manager = PluginManager(_ctx)
        for plugin_dir in find_plugins_dirs():
            await manager.discover_and_load(plugin_dir, skip_ids=["plugin_web_ui"])
        compactor = manager.plugins.get("plugin_context_compact")
        if compactor is not None and getattr(compactor, "cfg_enabled", True):
            orchestrator.compactor = compactor
    except Exception:
        logger.info("No compaction plugin. The core will trim the window itself.")


def system_prompt_from_settings(ui, tool_names: list[str]) -> Optional[str]:
    """Operator prompt only.

    Tool definitions are sent as the native ``tools`` array. The server copies
    that array into the model chat template, which is the call syntax the model
    was trained on. A second catalog in this prompt makes it invent another.
    ``tool_names`` stays in the signature for existing callers.
    """
    del tool_names
    system = (ui.prompt.system_prompt or "").strip() or None
    return system
