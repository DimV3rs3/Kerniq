"""CIE Engine — the central dispatcher.

Every action crosses exactly one boundary:

    ActionSpec -> emergency check -> policy evaluate -> audit
               -> resource lock -> executor -> verification -> ActionResult

Executors never decide policy; tools never touch Win32 directly. The engine
owns the action-type -> handler table, so adding an action means adding one
handler plus a risk classification entry.
"""

from __future__ import annotations

import asyncio
import ctypes
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from .config import CIEConfig
from .errors import (
    ApprovalRequiredError,
    CIEError,
    EmergencyStopError,
    PermissionDeniedError,
    RiskBlockedError,
)
from .contracts import (
    ActionSpec,
    ActionResult,
    AutonomyMode,
    CIESession,
    DisplayInfo,
    Rect,
    RiskLevel,
    SessionState,
    WindowInfo,
)
from .agent import CIEAgent
from .perception.ocr import OcrService
from .perception.vision import VisionService
from .perception.video import VideoCaptureService
from .models.registry import CapabilityRegistry
from .models.router import ModelRouter
from .models.providers.openai_compat import OpenAICompatibleProvider
from .orchestrator import Orchestrator
from .perception.screenshot import ScreenshotService
from .perception.uia import UIAService
from .execution.semantic import SemanticExecutor
from .security.audit import AuditLog
from .security.emergency import EmergencyController
from .security.policy import PolicyEngine
from .session.locks import ResourceLockManager, resource_key
from .session.manager import SessionManager
from .execution import win32
from .resources import LatencyTracker, ResourceMonitor
from .execution.clipboard import ClipboardExecutor
from .execution.keyboard import KeyboardExecutor
from .execution.mouse import MouseExecutor
from .execution.process import ProcessExecutor
from .execution.windows import WindowManager
from .perception.ui_events import WinEventMonitor
from .recovery.rollback import RollbackJournal
from .adapters import default_registry

Handler = Callable[[ActionSpec, "CIEEngine"], Awaitable[Any]]

#: Which resource locks each action type needs (empty = none).
_ACTION_LOCKS: dict[str, tuple[str, ...]] = {
    "mouse_move": ("mouse",),
    "mouse_click": ("mouse",),
    "mouse_drag": ("mouse",),
    "mouse_scroll": ("mouse",),
    "type_text": ("keyboard",),
    "key_combo": ("keyboard",),
    "key_tap": ("keyboard",),
    "key_sequence": ("keyboard",),
    "clipboard_read": ("clipboard",),
    "clipboard_write": ("clipboard",),
    "clipboard_clear": ("clipboard",),
    "focus_window": ("keyboard",),
    "close_window": (),
    "minimize_window": (),
    "maximize_window": (),
    "restore_window": (),
    "move_window": (),
    "resize_window": (),
    "launch_app": (),
    "run_command": (),
    "terminate_process": (),
    # Semantic actions act through UIA patterns; physical-input locks are not
    # required (they do not synthesize OS-level input).
    "semantic_find": (),
    "semantic_get_text": (),
    "semantic_set_value": (),
    "semantic_invoke": (),
    "semantic_toggle": (),
    "semantic_expand": (),
    "semantic_collapse": (),
    "semantic_select": (),
    "semantic_focus": (),
    "semantic_scroll": (),
    "semantic_tree": (),
}


def _write_file_text(path: Path, text: str, encoding: str, append: bool) -> None:
    """Write text to a file, creating parent directories. Used by file_write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if append:
        with open(path, "a", encoding=encoding, errors="replace") as fh:
            fh.write(text)
    else:
        with open(path, "w", encoding=encoding, errors="replace") as fh:
            fh.write(text)


class CIEEngine:
    def __init__(self, config: Optional[CIEConfig] = None, *, state_dir: Optional[Path] = None) -> None:
        self.config = config or CIEConfig()
        self.emergency = EmergencyController()
        self.latency = LatencyTracker()
        self.resources = ResourceMonitor(self.latency)
        self.policy = PolicyEngine(
            default_mode=AutonomyMode(self.config.autonomy_mode)
        )
        self.audit = AuditLog(state_dir) if self.config.audit_enabled else AuditLog(None)
        self.sessions = SessionManager()
        self.locks = ResourceLockManager()

        self.windows = WindowManager()
        self.mouse = MouseExecutor(self.emergency)
        self.keyboard = KeyboardExecutor(self.emergency)
        self.clipboard = ClipboardExecutor()
        self.processes = ProcessExecutor()
        self.uia = UIAService()
        self.semantic = SemanticExecutor(self.uia, self.emergency,
                                         window_resolver=self._resolve_hwnd)
        self.orchestrator = Orchestrator(self, task_timeout=self.config.default_action_timeout * 20)
        self.model_registry = CapabilityRegistry()
        self.model_router = ModelRouter(self.model_registry) if self.config.models_enabled else None
        self._model_provider: Optional[OpenAICompatibleProvider] = None
        self.agent = CIEAgent(self)
        self.adapters = default_registry(self)
        self.ocr = OcrService()
        self.vision = VisionService(self)
        self.video = VideoCaptureService(self)
        self.ui_events = WinEventMonitor()
        self.screenshots = ScreenshotService(Path(self.config.screenshot_dir) if self.config.screenshot_dir else None)
        self.screenshots.latency = self.latency  # stage 14: capture latency stats
        # Rollback journal for file mutations (stage 13). Default location:
        # <state_dir>/rollback when a state dir is known, else in-memory only.
        _rb_dir: Optional[Path] = None
        if self.config.rollback_enabled:
            if self.config.rollback_dir:
                _rb_dir = Path(self.config.rollback_dir)
            elif state_dir is not None:
                _rb_dir = Path(state_dir) / "rollback"
        self.rollback = RollbackJournal(_rb_dir)

        self._handlers: dict[str, Handler] = {}
        self._register_default_handlers()
        # Adapter action types register into _handlers and the risk table, so
        # this must run after the handler map exists.
        self._register_adapter_actions()
        self.emergency.register_release_callback(self._on_emergency)
        # Native execution backend (C# runtime process). Off by default; when
        # enabled, physical input actions route through the separate runtime
        # with automatic fallback to in-process executors (see _native_op).
        self.native: Optional["NativeBackend"] = None
        self._native_failures = 0
        if self.config.native_execution:
            self.native = self._init_native_backend()
        self.audit.record("engine_started", detail={"autonomy": self.config.autonomy_mode,
                                                   "native_execution": self.native is not None})

    # ---- native execution backend ------------------------------------------------------

    def _init_native_backend(self) -> Optional["NativeBackend"]:
        """Start the C# runtime child process; degrade gracefully on failure."""
        from .native_backend import NativeBackend, NativeBackendError

        try:
            backend = NativeBackend(
                exe_path=self.config.native_exe or None,
                pipe_prefix=self.config.native_pipe_prefix,
            )
            backend.start()
            self.audit.record("native_backend_started", detail={"exe": backend.exe_path})
            return backend
        except (NativeBackendError, OSError) as exc:
            self.audit.record("native_backend_unavailable", detail={"error": str(exc)})
            return None

    def _native_op(self, op_name: str, native_fn, local_fn):
        """Run ``native_fn`` when the native backend is healthy, else ``local_fn``.

        Any native failure falls back to the local executor for this action and
        is recorded in audit; after 3 consecutive failures the backend is
        disabled for the session (the child process may be dead).
        """
        backend = self.native
        if backend is None:
            return local_fn()
        try:
            result = native_fn(backend)
            self._native_failures = 0
            return result
        except CIEError:
            self._native_failures += 1
            self.audit.record("native_fallback", detail={"op": op_name, "failures": self._native_failures})
            if self._native_failures >= 3:
                self.audit.record("native_backend_disabled", detail={"op": op_name})
                try:
                    backend.stop()
                except Exception:
                    pass
                self.native = None
            return local_fn()

    # ---- config ----------------------------------------------------------------

    def update_config(self, values: dict[str, Any]) -> None:
        self.config.update(values)
        mode = AutonomyMode(self.config.autonomy_mode)
        self.policy.set_mode(mode)
        self.audit.record("config_updated", detail={"autonomy": self.config.autonomy_mode})

    # ---- high-level task API (stage 3) ------------------------------------------------

    def submit_task(self, goal: str, actions: list[dict[str, Any]], *,
                    session_id: str = "", timeout: Optional[float] = None):
        """Submit a multi-step task to the Orchestrator (runs in background)."""
        return self.orchestrator.submit(goal, actions=actions, session_id=session_id,
                                        timeout=timeout)

    def task_status(self, task_id: str) -> dict[str, Any]:
        return self.orchestrator.get(task_id).to_dict()

    def task_list(self, limit: int = 50) -> list[dict[str, Any]]:
        return [t.to_dict() for t in self.orchestrator.list(limit=limit)]

    def task_cancel(self, task_id: str) -> dict[str, Any]:
        self.orchestrator.cancel(task_id)
        return self.orchestrator.get(task_id).to_dict()

    # ---- model layer (stage 6) -----------------------------------------------------------------

    def init_model_provider(self, base_url: Optional[str] = None) -> OpenAICompatibleProvider:
        """Create (or replace) the OpenAI-compatible provider. Token comes from
        the environment; CIE never persists it."""
        provider = OpenAICompatibleProvider(base_url or self.config.models_base_url)
        self._model_provider = provider
        return provider

    @property
    def model_provider(self) -> Optional[OpenAICompatibleProvider]:
        return self._model_provider

    def register_model(self, model_id: str, *, provider=None,
                       priority: int = 0, tags: Optional[list[str]] = None) -> dict[str, Any]:
        provider = provider or self._model_provider
        if provider is None:
            raise CIEError("No model provider configured; call init_model_provider first",
                          code="NO_PROVIDER")
        entry = self.model_registry.register(provider, model_id, priority=priority,
                                             tags=tags or [])
        self.audit.record("model_registered", detail={"model": model_id})
        return entry.capabilities.to_dict()

    def unregister_model(self, model_id: str, provider=None) -> None:
        provider = provider or self._model_provider
        if provider is None:
            return
        self.model_registry.unregister(provider.provider_id, model_id)

    # ---- agent API (stage 5) ---------------------------------------------------------------------

    def agent_run(self, goal: str, *, actions: Optional[list[dict[str, Any]]] = None,
                  session_id: str = "", timeout: Optional[float] = None,
                  wait: bool = True) -> dict[str, Any]:
        return self.agent.run(goal, actions=actions, session_id=session_id,
                              timeout=timeout, wait=wait).to_dict()

    def agent_decompose(self, goal: str, context: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
        return self.agent.decompose(goal, context)

    # ---- perception API (stages 7-8) --------------------------------------------------------

    def ocr_image(self, image: Any, *, language: Optional[str] = None) -> dict[str, Any]:
        """OCR an image file/bytes (sync wrapper; tools use the async path)."""
        import asyncio

        return asyncio.run(self.ocr.recognize_file(image, language=language)).to_dict()

    def ocr_bytes(self, image_bytes: bytes, *, language: Optional[str] = None) -> dict[str, Any]:
        import asyncio

        return asyncio.run(self.ocr.recognize_bytes(image_bytes, language=language)).to_dict()

    async def video_sample(self, *, duration: float = 5.0, fps: float = 2.0,
                           display: int = -1,
                           output_dir: Optional[Path] = None) -> dict[str, Any]:
        result = await self.video.sample_frames(
            duration=duration, fps=fps, display=display, output_dir=output_dir,
        )
        return result.to_dict()

    # ---- handler registration -------------------------------------------------------

    def register_handler(self, action_type: str, handler: Handler) -> None:
        self._handlers[action_type] = handler

    def _register_default_handlers(self) -> None:
        self.register_handler("mouse_move", self._h_mouse_move)
        self.register_handler("mouse_click", self._h_mouse_click)
        self.register_handler("mouse_drag", self._h_mouse_drag)
        self.register_handler("mouse_scroll", self._h_mouse_scroll)
        self.register_handler("type_text", self._h_type_text)
        self.register_handler("key_combo", self._h_key_combo)
        self.register_handler("key_tap", self._h_key_tap)
        self.register_handler("key_sequence", self._h_key_sequence)
        self.register_handler("clipboard_read", self._h_clipboard_read)
        self.register_handler("clipboard_write", self._h_clipboard_write)
        self.register_handler("clipboard_clear", self._h_clipboard_clear)
        self.register_handler("focus_window", self._h_focus_window)
        self.register_handler("close_window", self._h_close_window)
        self.register_handler("minimize_window", self._h_minimize_window)
        self.register_handler("maximize_window", self._h_maximize_window)
        self.register_handler("restore_window", self._h_restore_window)
        self.register_handler("move_window", self._h_move_window)
        self.register_handler("resize_window", self._h_resize_window)
        self.register_handler("launch_app", self._h_launch_app)
        self.register_handler("run_command", self._h_run_command)
        self.register_handler("terminate_process", self._h_terminate_process)
        self.register_handler("capture", self._h_capture)
        # File operations with rollback journaling (stage 13)
        self.register_handler("file_write", self._h_file_write)
        self.register_handler("file_delete", self._h_file_delete)
        self.register_handler("file_restore", self._h_file_restore)
        # Semantic (UIA) actions
        self.register_handler("semantic_find", self._h_semantic_find)
        self.register_handler("semantic_get_text", self._h_semantic_get_text)
        self.register_handler("semantic_set_value", self._h_semantic_set_value)
        self.register_handler("semantic_invoke", self._h_semantic_invoke)
        self.register_handler("semantic_toggle", self._h_semantic_toggle)
        self.register_handler("semantic_expand", self._h_semantic_expand)
        self.register_handler("semantic_collapse", self._h_semantic_collapse)
        self.register_handler("semantic_select", self._h_semantic_select)
        self.register_handler("semantic_focus", self._h_semantic_focus)
        self.register_handler("semantic_scroll", self._h_semantic_scroll)
        self.register_handler("semantic_tree", self._h_semantic_tree)
        # UI event monitoring (stage 12)
        self.register_handler("ui_events_start", self._h_ui_events_start)
        self.register_handler("ui_events_stop", self._h_ui_events_stop)
        self.register_handler("ui_events_drain", self._h_ui_events_drain)
        self.register_handler("ui_events_status", self._h_ui_events_status)

    def _register_adapter_actions(self) -> None:
        """Expose every adapter method as an ``adapter.<name>.<method>`` action.

        Each action type is registered in the global risk table with the risk
        the adapter declares, so policy/audit treat adapter calls like any
        other action (fail-closed for unknown types stays intact).
        """
        from .security.risk import register as _register_risk

        for info in self.adapters.list():
            adapter_name = info["name"]
            for method in info["methods"]:
                action_type = f"adapter.{adapter_name}.{method['name']}"
                _register_risk(action_type, RiskLevel(method["risk"]))
                locks = tuple(method.get("locks") or ())
                if locks:
                    _ACTION_LOCKS[action_type] = locks
                self.register_handler(action_type, self._h_adapter_invoke)

    async def _h_adapter_invoke(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        # action_type format: adapter.<name>.<method>
        _prefix, name, method = action.action_type.split(".", 2)
        return await asyncio.to_thread(engine.adapters.invoke, name, method, action.params)

    def adapter_list(self) -> list[dict[str, Any]]:
        return self.adapters.list()

    # ---- dispatch -----------------------------------------------------------------

    async def execute(self, action: ActionSpec, session_id: str = "") -> ActionResult:
        start = time.monotonic()
        result = ActionResult(
            action_id=action.action_id,
            action_type=action.action_type,
            success=False,
        )
        try:
            self.emergency.check()
            session: Optional[CIESession] = None
            if session_id:
                session = self.sessions.get(session_id)

            # Policy boundary. ApprovalRequiredError carries the request id.
            try:
                decision = self.policy.evaluate(action)
            except ApprovalRequiredError as exc:
                self.audit.record(
                    "action_denied",
                    session_id=session_id,
                    action_id=action.action_id,
                    action_type=action.action_type,
                    risk=action.risk.value if action.risk else "",
                    allowed=False,
                    detail={"approval_request_id": exc.details.get("approval_request_id", "")},
                )
                result.status = "denied"
                result.risk = action.risk.value if action.risk else ""
                result.error = str(exc)
                result.output = {"approval_request_id": exc.details.get("approval_request_id", "")}
                result.duration_seconds = time.monotonic() - start
                self.latency.record(action.action_type, result.duration_seconds)
                if session:
                    self.sessions.record_action(session_id, result)
                return result

            risk_label = action.risk.value if action.risk else RiskLevel.READ_ONLY.value
            result.risk = risk_label
            self.audit.record(
                "action_executed",
                session_id=session_id,
                action_id=action.action_id,
                action_type=action.action_type,
                risk=risk_label,
                allowed=True,
            )

            handler = self._handlers.get(action.action_type)
            if handler is None:
                raise CIEError(f"No handler for action type '{action.action_type}'", code="UNKNOWN_ACTION")

            locks = _ACTION_LOCKS.get(action.action_type, ())
            lock_keys = [resource_key(k, action.target) for k in locks]
            timeout = min(action.timeout, self.config.default_action_timeout) if action.timeout else self.config.default_action_timeout

            if lock_keys:
                with self.locks.acquire(*lock_keys, timeout=timeout):
                    output = await asyncio.wait_for(handler(action, self), timeout=timeout)
            else:
                output = await asyncio.wait_for(handler(action, self), timeout=timeout)

            result.success = True
            result.status = "completed"
            result.output = output
            result.verified = await self._verify(action, output)
        except EmergencyStopError as exc:
            result.status = "cancelled"
            result.error = str(exc)
            self.audit.record("action_emergency_stopped", session_id=session_id,
                              action_id=action.action_id, action_type=action.action_type, allowed=False)
        except asyncio.TimeoutError:
            result.status = "timeout"
            result.error = f"Action '{action.action_type}' timed out"
            self.audit.record("action_timeout", session_id=session_id,
                              action_id=action.action_id, action_type=action.action_type, allowed=False)
        except PermissionDeniedError as exc:
            result.status = "denied"
            result.error = str(exc)
            self.audit.record("action_denied", session_id=session_id,
                              action_id=action.action_id, action_type=action.action_type,
                              risk=action.risk.value if action.risk else "", allowed=False)
        except CIEError as exc:
            result.status = "failed"
            result.error = str(exc)
            self.audit.record("action_failed", session_id=session_id,
                              action_id=action.action_id, action_type=action.action_type, allowed=False,
                              detail={"code": exc.code})
        except Exception as exc:  # unexpected — record, don't swallow silently
            result.status = "failed"
            result.error = f"{type(exc).__name__}: {exc}"
            self.audit.record("action_failed", session_id=session_id,
                              action_id=action.action_id, action_type=action.action_type, allowed=False,
                              detail={"exception": type(exc).__name__})
        result.duration_seconds = time.monotonic() - start
        # Stage 14: rolling latency stats per action type (spec part 13.2).
        self.latency.record(action.action_type, result.duration_seconds)
        if session_id:
            self.sessions.record_action(session_id, result)
        return result

    def resource_usage(self, pid: Optional[int] = None, *, top: int = 0,
                       cpu_sample: float = 0.0) -> dict:
        """System memory, optional process metrics and latency summary."""
        return self.resources.usage(pid=pid, top=top, cpu_sample=cpu_sample)

    async def execute_batch(self, actions: list[ActionSpec], session_id: str = "") -> list[ActionResult]:
        """Batch execution. Partial failure does not stop the batch; every action
        still passes the security boundary individually."""
        return [await self.execute(a, session_id) for a in actions]

    # ---- verification -----------------------------------------------------------------

    async def _verify(self, action: ActionSpec, output: Any) -> bool:
        """Independent verification hook. MVP: actions that declare expected
        effects are not auto-passed; verification returns False (unknown), and
        callers can request explicit checks via computer.wait / computer.verify.
        """
        return False

    def _on_emergency(self) -> None:
        # Free physical input state as far as the OS allows.
        try:
            self.keyboard._release_all()
        except Exception:
            pass
        try:
            self.mouse._release_all()
        except Exception:
            pass
        self.audit.record("emergency_stop", detail={"note": "inputs released"})

    # ---- state queries (READ_ONLY) -------------------------------------------------------

    def get_state(self) -> dict[str, Any]:
        foreground_hwnd = int(win32.user32.GetForegroundWindow())
        windows = self.windows.list_windows()
        cursor = self.mouse.cursor_position()
        displays = self.get_displays()
        return {
            "autonomy_mode": self.policy.mode.value,
            "emergency_stop": self.emergency.triggered,
            "foreground_hwnd": foreground_hwnd,
            "cursor": {"x": cursor[0], "y": cursor[1]},
            "windows": [w.to_dict() for w in windows],
            "displays": [d.to_dict() for d in displays],
            "active_sessions": len(self.sessions.list(SessionState.ACTIVE)),
            "held_keys": sorted(self.keyboard.held_keys),
            "held_mouse_buttons": sorted(self.mouse.held_buttons),
            "virtual_screen": win32.virtual_screen_rect().__dict__,
        }

    def get_displays(self) -> list[DisplayInfo]:
        monitors: list[dict[str, Any]] = []
        # Reuse the screenshot service's monitor enumeration.
        rect = self.screenshots._monitor_rect(-1)
        monitors.append({"index": 0, "is_primary": True, "rect": (rect.left, rect.top, rect.right, rect.bottom)})
        return [
            DisplayInfo(index=m["index"], is_primary=m["is_primary"],
                        rect=Rect(*m["rect"]))
            for m in monitors
        ]

    # ---- default action handlers -----------------------------------------------------------------

    async def _h_mouse_move(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        x, y = int(params["x"]), int(params["y"])
        engine._native_op(
            "mouse_move",
            lambda b: b.mouse_move(x, y),
            lambda: engine.mouse.move(x, y),
        )
        return {"cursor": list(engine.mouse.cursor_position()),
                "backend": "native" if engine.native is not None else "python"}

    async def _h_mouse_click(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        button = str(params.get("button", "left"))
        x = params.get("x")
        y = params.get("y")
        double = bool(params.get("double", False))
        engine._native_op(
            "mouse_click",
            lambda b: b.mouse_click(button, int(x) if x is not None else None,
                                     int(y) if y is not None else None, double=double),
            lambda: engine.mouse.click(button, int(x) if x is not None else None,
                                       int(y) if y is not None else None, double=double),
        )
        return {"clicked": button, "at": [x, y], "double": double,
                "backend": "native" if engine.native is not None else "python"}

    async def _h_mouse_drag(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        engine.mouse.drag(int(params["x1"]), int(params["y1"]),
                          int(params["x2"]), int(params["y2"]),
                          button=str(params.get("button", "left")),
                          steps=int(params.get("steps", 20)))
        return {"dragged": True}

    async def _h_mouse_scroll(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        amount = int(params.get("amount", 3))
        horizontal = bool(params.get("horizontal", False))
        engine._native_op(
            "mouse_scroll",
            lambda b: b.mouse_scroll(amount, horizontal),
            lambda: engine.mouse.scroll(amount, horizontal=horizontal),
        )
        return {"scrolled": amount,
                "backend": "native" if engine.native is not None else "python"}

    async def _h_type_text(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        text = str(action.params.get("text", ""))
        engine._native_op(
            "type_text",
            lambda b: b.type_text(text),
            lambda: engine.keyboard.type_text(text),
        )
        return {"typed_chars": len(text),
                "backend": "native" if engine.native is not None else "python"}

    async def _h_key_combo(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        keys = list(action.params.get("keys", []))
        if not keys:
            raise CIEError("key_combo requires 'keys' list", code="INVALID_PARAMS")
        key_names = [str(k) for k in keys]
        engine._native_op(
            "key_combo",
            lambda b: b.key_combo(key_names),
            lambda: engine.keyboard.combo(*key_names),
        )
        return {"combo": key_names,
                "backend": "native" if engine.native is not None else "python"}

    async def _h_key_tap(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        key = str(action.params["key"])
        engine._native_op(
            "key_tap",
            lambda b: b.key_tap(key),
            lambda: engine.keyboard.tap(key),
        )
        return {"tapped": key,
                "backend": "native" if engine.native is not None else "python"}

    async def _h_key_sequence(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        steps = [(str(s[0]), float(s[1]) if len(s) > 1 else 0.0)
                 for s in action.params.get("steps", [])]
        engine.keyboard.sequence(steps)
        return {"steps": len(steps)}

    async def _h_clipboard_read(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        text = engine._native_op(
            "clipboard_read",
            lambda b: b.clipboard_read(),
            lambda: engine.clipboard.read_text(),
        )
        return {"text": str(text)[:4096], "length": len(str(text)),
                "backend": "native" if engine.native is not None else "python"}

    async def _h_clipboard_write(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        text = str(action.params.get("text", ""))
        engine._native_op(
            "clipboard_write",
            lambda b: b.clipboard_write(text),
            lambda: engine.clipboard.write_text(text),
        )
        return {"written": True,
                "backend": "native" if engine.native is not None else "python"}

    async def _h_clipboard_clear(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        engine._native_op(
            "clipboard_clear",
            lambda b: b.clipboard_clear(),
            lambda: engine.clipboard.clear(),
        )
        return {"cleared": True,
                "backend": "native" if engine.native is not None else "python"}

    def _resolve_hwnd(self, params: dict[str, Any]) -> int:
        if "hwnd" in params:
            return int(params["hwnd"])
        criteria: dict[str, Any] = {}
        if "title" in params:
            criteria["exact_title"] = str(params["title"])
        elif "title_contains" in params:
            criteria["title_contains"] = str(params["title_contains"])
        if "pid" in params:
            criteria["pid"] = int(params["pid"])
        win = self.windows.require_window(**criteria)
        return win.hwnd

    async def _h_focus_window(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        hwnd = engine._resolve_hwnd(action.params)
        ok = engine.windows.activate(hwnd)
        if not ok:
            raise CIEError(f"Failed to activate window {hwnd}", code="WINDOW_ACTIVATE_FAILED")
        return {"hwnd": hwnd, "activated": True}

    async def _h_close_window(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        hwnd = engine._resolve_hwnd(action.params)
        engine.windows.close(hwnd)
        gone = engine.windows._wait_until(hwnd, lambda: not engine._hwnd_exists(hwnd),
                                          float(action.params.get("timeout", 3.0)))
        return {"hwnd": hwnd, "closed": gone}

    async def _h_minimize_window(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        hwnd = engine._resolve_hwnd(action.params)
        ok = engine.windows.minimize(hwnd)
        return {"hwnd": hwnd, "minimized": ok}

    async def _h_maximize_window(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        hwnd = engine._resolve_hwnd(action.params)
        ok = engine.windows.maximize(hwnd)
        return {"hwnd": hwnd, "maximized": ok}

    async def _h_restore_window(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        hwnd = engine._resolve_hwnd(action.params)
        ok = engine.windows.restore(hwnd)
        return {"hwnd": hwnd, "restored": ok}

    async def _h_move_window(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        hwnd = engine._resolve_hwnd(params)
        rect = Rect(int(params["left"]), int(params["top"]),
                    int(params["left"]) + int(params["width"]),
                    int(params["top"]) + int(params["height"]))
        ok = engine.windows.move(hwnd, rect)
        return {"hwnd": hwnd, "moved": ok, "rect": rect.to_dict()}

    async def _h_resize_window(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        hwnd = engine._resolve_hwnd(params)
        # Resize in place: keep top-left corner.
        current = engine.windows._rect_of(ctypes.wintypes.HWND(hwnd))
        rect = Rect(current.left, current.top,
                    current.left + int(params["width"]),
                    current.top + int(params["height"]))
        ok = engine.windows.move(hwnd, rect)
        return {"hwnd": hwnd, "resized": ok, "rect": rect.to_dict()}

    async def _h_launch_app(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        command = str(params["command"])
        args = [str(a) for a in params.get("args", [])]
        cwd = params.get("cwd")
        proc = engine.processes.launch(command, args, cwd=str(cwd) if cwd else None)
        return {"pid": proc.pid, "command": command}

    async def _h_run_command(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        command = str(params["command"])
        args = [str(a) for a in params.get("args", [])]
        timeout = float(params.get("timeout", 30.0))
        code, output = engine.processes.run(command, args,
                                            cwd=params.get("cwd"), timeout=timeout)
        return {"exit_code": code, "output": output[:8192]}

    async def _h_terminate_process(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        pid = int(action.params["pid"])
        ok = engine.processes.terminate(pid, force=bool(action.params.get("force", False)))
        return {"pid": pid, "terminated": ok}

    async def _h_capture(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        display = int(action.params.get("display", -1))
        path = action.params.get("path")
        meta = await asyncio.to_thread(
            engine.screenshots.capture_display, display,
            Path(path) if path else None,
            str(action.params.get("format", "auto")),
        )
        return meta.to_dict()

    @staticmethod
    def _hwnd_exists(hwnd: int) -> bool:
        return bool(win32.user32.IsWindow(ctypes.wintypes.HWND(hwnd)))

    # ---- semantic (UIA) handlers -----------------------------------------------------------------

    async def _h_semantic_find(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return await asyncio.to_thread(engine.semantic.find, action.params)

    async def _h_semantic_get_text(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return await asyncio.to_thread(engine.semantic.get_text, action.params)

    async def _h_semantic_set_value(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return await asyncio.to_thread(engine.semantic.set_value, action.params)

    async def _h_semantic_invoke(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return await asyncio.to_thread(engine.semantic.invoke, action.params)

    async def _h_semantic_toggle(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return await asyncio.to_thread(engine.semantic.toggle, action.params)

    async def _h_semantic_expand(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return await asyncio.to_thread(engine.semantic.expand, action.params, False)

    async def _h_semantic_collapse(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return await asyncio.to_thread(engine.semantic.expand, action.params, True)

    async def _h_semantic_select(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return await asyncio.to_thread(engine.semantic.select, action.params)

    async def _h_semantic_focus(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return await asyncio.to_thread(engine.semantic.focus, action.params)

    async def _h_semantic_scroll(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return await asyncio.to_thread(engine.semantic.scroll, action.params)

    async def _h_semantic_tree(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        scope = engine.semantic.resolve_scope(params)
        return await asyncio.to_thread(
            engine.uia.serialize_tree, scope,
            int(params.get("max_depth", 6)), int(params.get("max_elements", 100)),
        )

    # ---- file operations with rollback journaling (stage 13) -----------------------------------

    async def _h_file_write(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        path = str(params.get("path") or "")
        if not path:
            raise CIEError("file_write requires 'path'", code="INVALID_PARAMS")
        text = str(params.get("text", ""))
        encoding = str(params.get("encoding") or "utf-8")
        append = bool(params.get("append", False))
        p = Path(path)
        backed_up = engine.rollback.backup_before_write(p) if engine.rollback.enabled else None
        await asyncio.to_thread(_write_file_text, p, text, encoding, append)
        return {
            "path": str(p.resolve()),
            "written": True,
            "append": append,
            "backed_up": backed_up is not None,
            "journal_entry": backed_up,
        }

    async def _h_file_delete(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        path = str(params.get("path") or "")
        if not path:
            raise CIEError("file_delete requires 'path'", code="INVALID_PARAMS")
        p = Path(path)
        backed_up = engine.rollback.backup_before_delete(p) if engine.rollback.enabled else None
        existed = p.exists()
        if existed:
            await asyncio.to_thread(p.unlink)
        return {
            "path": str(p),
            "existed": existed,
            "deleted": existed,
            "backed_up": backed_up is not None,
            "journal_entry": backed_up,
        }

    async def _h_file_restore(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        entry_id = params.get("entry_id")
        target = params.get("target")
        if entry_id is None and not target:
            raise CIEError("file_restore requires 'entry_id' or 'target'", code="INVALID_PARAMS")
        if entry_id is not None:
            ok = engine.rollback.restore(int(entry_id))
        else:
            ok = engine.rollback.restore_latest_for(Path(str(target)))
        if not ok:
            raise CIEError("file_restore found no matching journal entry",
                          code="RESTORE_FAILED")
        return {"restored": True, "target": str(target) if target else None,
                "entry_id": entry_id}

    # ---- UI event monitoring handlers (stage 12) -------------------------------------------

    async def _h_ui_events_start(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        # start() blocks up to 5s waiting for hook installation; keep the
        # event loop free via to_thread.
        await asyncio.to_thread(
            lambda: engine.ui_events.start(
                event_min=int(params.get("event_min", 0x8000)),
                event_max=int(params.get("event_max", 0x801F)),
                process_id=int(params.get("process_id", 0)),
            )
        )
        return engine.ui_events.stats()

    async def _h_ui_events_stop(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        engine.ui_events.stop()
        return engine.ui_events.stats()

    async def _h_ui_events_drain(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        params = action.params
        events = engine.ui_events.drain(
            pid=int(params["pid"]) if params.get("pid") is not None else None,
            events=params.get("events"),
            hwnd=int(params["hwnd"]) if params.get("hwnd") is not None else None,
            limit=int(params["limit"]) if params.get("limit") else None,
        )
        return {"count": len(events), "events": events}

    async def _h_ui_events_status(self, action: ActionSpec, engine: "CIEEngine") -> dict[str, Any]:
        return engine.ui_events.stats()

    # ---- lifecycle ----------------------------------------------------------------------

    def shutdown(self) -> None:
        try:
            self.ui_events.stop()
        except Exception:
            pass
        if self.native is not None:
            try:
                self.native.stop()
            except Exception:
                pass
            self.native = None
        self._on_emergency()
        self.audit.record("engine_stopped")