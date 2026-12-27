"""In-process bridge between the native desktop GUI and the Kerniq core.

No browser, no web_ui, no HTTP: the bridge builds the same agent stack the
CLI builds for ``kerniq run`` (provider, tool registry, security policy,
runtime options) and runs it on a worker thread. Model tokens are collected
through the provider's ``on_stream_delta`` hook, so the window shows text as
it is generated instead of waiting for a full response.
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# Providers whose generate() streams and honours the on_stream_delta hook.
_STREAMING_PROVIDERS = ("LMStudioProvider", "GrokProvider", "OpenAICompatProvider")


@dataclass
class BridgeEvent:
    """One event on its way from the worker thread to the GUI."""

    kind: str  # status | content | reasoning | progress | done | error | cancelled
    text: str = ""


def load_ui():
    """(config, ui) pair, the same way the CLI run path loads them."""
    from Kerniq.settings.loader import SettingsProvider
    from Kerniq.settings.ui_store import UiSettingsStore
    from Kerniq.devtools.paths import anchored_dir

    config = SettingsProvider().config
    ui = UiSettingsStore(anchored_dir(config.storage.state_dir)).load()
    return config, ui


def resolve_workspace() -> Path:
    """The configured agent workspace, created if missing."""
    from Kerniq.devtools.paths import anchored_dir

    config, ui = load_ui()
    raw = getattr(ui.agent, "workspace", None) or str(config.application.workspace_root)
    path = Path(str(raw)).expanduser()
    if not path.is_absolute():
        path = anchored_dir(str(raw))
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


def provider_supports_streaming(provider: Any) -> bool:
    return type(provider).__name__ in _STREAMING_PROVIDERS


class AgentBridge:
    """Runs one agent task at a time, in-process, with token streaming.

    The GUI thread never blocks: :meth:`run_task` spawns a worker thread with
    its own asyncio loop and pushes :class:`BridgeEvent` objects into the
    callback. Cancellation is a thread-safe flag the orchestrator polls.
    """

    def __init__(self, workspace: Optional[Path | str] = None) -> None:
        self.workspace = Path(workspace) if workspace else resolve_workspace()
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self.history: List[Any] = []  # Message objects from past turns

    # ----- public API -------------------------------------------------
    @property
    def busy(self) -> bool:
        return self._running

    def cancel(self) -> None:
        self._cancel.set()

    def reset_history(self) -> None:
        with self._lock:
            self.history = []

    def run_task(
        self,
        task: str,
        on_event: Callable[[BridgeEvent], None],
    ) -> bool:
        """Start ``task`` on a worker thread. False when already running."""
        with self._lock:
            if self._running:
                return False
            self._running = True
        self._cancel.clear()
        self._thread = threading.Thread(
            target=self._worker, args=(task, on_event), daemon=True, name="kerniq-desktop-agent"
        )
        self._thread.start()
        return True

    # ----- internals ----------------------------------------------------
    def _worker(self, task: str, on_event: Callable[[BridgeEvent], None]) -> None:
        try:
            asyncio.run(self._run(task, on_event))
        except Exception as exc:  # pragma: no cover - defensive
            on_event(BridgeEvent(kind="error", text=f"{type(exc).__name__}: {exc}"))
        finally:
            with self._lock:
                self._running = False
            self._cancel.clear()

    async def _run(self, task: str, on_event: Callable[[BridgeEvent], None]) -> None:
        from Kerniq.interfaces.models import Message, MessageRole

        config, ui = load_ui()
        provider, agent = self._build_agent(config, ui)

        def _progress(context: Any) -> None:
            try:
                messages = getattr(context, "messages", None) or []
                if not messages:
                    return
                last = messages[-1]
                name = getattr(last, "name", None) or ""
                role = getattr(getattr(last, "role", None), "value", "")
                text = str(getattr(last, "content", "") or "")[:200]
                label = name or role or "agent"
                on_event(BridgeEvent(kind="progress", text=f"{label}: {text}"))
            except Exception:
                pass

        agent.orchestrator.on_progress = _progress

        def _on_delta(ev: Dict[str, Any]) -> None:
            if self._cancel.is_set():
                return
            kind = str(ev.get("type") or "content")
            text = str(ev.get("text") or "")
            if not text:
                return
            on_event(BridgeEvent(kind="reasoning" if kind == "reasoning" else "content", text=text))

        orig_generate = provider.generate

        async def generate_with_stream(request):
            if getattr(request, "metadata", None) is None:
                request.metadata = {}
            request.metadata["on_stream_delta"] = _on_delta
            request.metadata["cancel_check"] = self._cancel.is_set
            return await orig_generate(request)

        if provider_supports_streaming(provider):
            provider.generate = generate_with_stream

        on_event(BridgeEvent(kind="status", text="Starting…"))
        history = list(self.history)
        try:
            result = await agent.run(
                task,
                workspace=str(self.workspace),
                history=history,
            )
        except Exception as exc:
            on_event(BridgeEvent(kind="error", text=f"{type(exc).__name__}: {exc}"))
            return
        if self._cancel.is_set():
            on_event(BridgeEvent(kind="cancelled", text="Stopped by user."))
            with self._lock:
                self.history = history
            return
        with self._lock:
            self.history = history + [
                Message(role=MessageRole.USER, content=task),
                Message(role=MessageRole.ASSISTANT, content=str(result or "")),
            ]
        on_event(BridgeEvent(kind="done", text=str(result or "")))

    def _build_agent(self, config: Any, ui: Any):
        from Kerniq.assembly import build_tool_registry
        from Kerniq.core.agent import Agent
        from Kerniq.core.runtime_flow import apply_runtime
        from Kerniq.core.verifier import BasicVerifier
        from Kerniq.models.factory import build_provider

        ceiling = getattr(ui.chat, "auto_approve_up_to", None) or getattr(
            config.security, "auto_approve_up_to", "low"
        )
        freedom = bool(getattr(ui.agent, "host_freedom", False)) and not bool(
            getattr(config.server, "enabled", False)
        )
        registry, policy = build_tool_registry(
            self.workspace,
            config=config,
            state_dir=config.storage.state_dir,
            auto_approve_up_to=ceiling,
            host_freedom=freedom,
        )
        policy.use_venv = bool(getattr(ui.agent, "use_venv", True))

        provider_name = getattr(ui.api, "provider", None) or config.models.default_provider
        timeout = float(getattr(ui.agent, "timeout_seconds", None) or getattr(config.runtime, "timeout_seconds", None) or 600)
        provider = build_provider(provider_name, api=ui.api, config=config, timeout=timeout)

        agent = Agent(provider, registry)
        agent.orchestrator.security_policy = policy
        agent.orchestrator.verifier = BasicVerifier()
        agent.orchestrator.provider_retries = int(getattr(config.runtime, "retry_limit", 0) or 0)
        apply_runtime(agent.orchestrator, ui)

        # The desktop window shows tokens as they arrive; the chat.streaming
        # setting may still be off, so force it for streaming providers.
        if provider_supports_streaming(provider):
            options = agent.orchestrator.generation_options
            agent.orchestrator.generation_options = options.model_copy(update={"streaming": True})
        return provider, agent