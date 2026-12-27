"""UI event monitoring via SetWinEventHook (stage 12, spec §3.2).

Out-of-context WinEvent hooks deliver system UI events (object create/destroy/
show/hide/focus/value-change, location changes) to the installing thread's
message queue. A dedicated pump thread collects them into a bounded ring buffer;
consumers drain with filters (pid, event ids, hwnd).

This is the event-driven complement to polling-based UIA perception. It is
opt-in: nothing is monitored until ``start()`` is called, and ``stop()``
removes the hooks entirely. The callback object is kept referenced for the
monitor's lifetime — a collected ctypes callback would crash the process.
"""

from __future__ import annotations

import ctypes
import threading
import time
from collections import deque
from typing import Any, Optional

from ..execution import win32

# --- WinEvent constants (the ones CIE surfaces by name) --------------------------

EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_DESTROY = 0x8001
EVENT_OBJECT_SHOW = 0x8002
EVENT_OBJECT_HIDE = 0x8003
EVENT_OBJECT_REORDER = 0x8004
EVENT_OBJECT_FOCUS = 0x8005
EVENT_OBJECT_SELECTION = 0x8006
EVENT_OBJECT_SELECTIONADD = 0x8007
EVENT_OBJECT_SELECTIONREMOVE = 0x8008
EVENT_OBJECT_SELECTIONWITHIN = 0x8009
EVENT_OBJECT_STATECHANGE = 0x800A
EVENT_OBJECT_LOCATIONCHANGE = 0x800B
EVENT_OBJECT_NAMECHANGE = 0x800C
EVENT_OBJECT_DESCRIPTIONCHANGE = 0x800D
EVENT_OBJECT_VALUECHANGE = 0x800E
EVENT_OBJECT_HELPCHANGE = 0x800F

EVENT_OBJECT_MIN = 0x8000
EVENT_OBJECT_MAX = 0x801F

WINEVENT_OUTOFCONTEXT = 0x0000
WM_QUIT = 0x0012

_EVENT_NAMES: dict[int, str] = {
    EVENT_OBJECT_CREATE: "object_create",
    EVENT_OBJECT_DESTROY: "object_destroy",
    EVENT_OBJECT_SHOW: "object_show",
    EVENT_OBJECT_HIDE: "object_hide",
    EVENT_OBJECT_REORDER: "object_reorder",
    EVENT_OBJECT_FOCUS: "object_focus",
    EVENT_OBJECT_SELECTION: "object_selection",
    EVENT_OBJECT_SELECTIONADD: "object_selection_add",
    EVENT_OBJECT_SELECTIONREMOVE: "object_selection_remove",
    EVENT_OBJECT_SELECTIONWITHIN: "object_selection_within",
    EVENT_OBJECT_STATECHANGE: "object_state_change",
    EVENT_OBJECT_LOCATIONCHANGE: "object_location_change",
    EVENT_OBJECT_NAMECHANGE: "object_name_change",
    EVENT_OBJECT_DESCRIPTIONCHANGE: "object_description_change",
    EVENT_OBJECT_VALUECHANGE: "object_value_change",
    EVENT_OBJECT_HELPCHANGE: "object_help_change",
}


def event_name(event_id: int) -> str:
    return _EVENT_NAMES.get(event_id, f"event_0x{event_id:04X}")


def event_id_for(name: str) -> Optional[int]:
    for eid, ename in _EVENT_NAMES.items():
        if ename == name:
            return eid
    return None


# --- ctypes prototypes ----------------------------------------------------------

_KERNEL32 = win32.kernel32
_USER32 = win32.user32

_KERNEL32.GetCurrentThreadId.restype = ctypes.c_uint
_KERNEL32.GetCurrentThreadId.argtypes = []
# PostThreadMessageW lives in user32, not kernel32.
_USER32.PostThreadMessageW.restype = ctypes.c_bool
_USER32.PostThreadMessageW.argtypes = [
    ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p,
]

_WINEVENTPROC = ctypes.WINFUNCTYPE(
    None,
    ctypes.c_void_p,  # HWINEVENTHOOK
    ctypes.c_uint,    # DWORD event
    ctypes.c_void_p,  # HWND hwnd
    ctypes.c_long,     # LONG idObject
    ctypes.c_long,     # LONG idChild
    ctypes.c_uint,     # DWORD dwEventThread
    ctypes.c_uint,     # DWORD dwmsEventTime
)

_USER32.SetWinEventHook.restype = ctypes.c_void_p
_USER32.SetWinEventHook.argtypes = [
    ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, _WINEVENTPROC,
    ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
]


def _resolve_uninstall():
    """Resolve the hook-removal export, tolerating name differences.

    MSDN documents ``UninstallWinEventHook``; some Windows builds (observed
    on build 26300) export the same function as ``UnhookWinEvent``. Try both.
    """
    for name in ("UninstallWinEventHook", "UnhookWinEvent"):
        try:
            fn = getattr(_USER32, name)
        except AttributeError:
            continue
        fn.restype = ctypes.c_bool
        fn.argtypes = [ctypes.c_void_p]
        return fn
    return None


_UNINSTALL_WIN_EVENT_HOOK = _resolve_uninstall()

_USER32.GetMessageW.restype = ctypes.c_short
_USER32.GetMessageW.argtypes = [
    ctypes.POINTER(win32.wt.MSG), ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
]


def _pid_of(hwnd: int) -> int:
    pid = win32.wt.DWORD()
    _USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


class WinEventMonitor:
    """Ring-buffered WinEvent monitor with filterable drain."""

    def __init__(self, max_events: int = 4096) -> None:
        self._buffer: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._max_events = max_events
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._tid = 0
        self._hooks: list[int] = []
        self._stop = threading.Event()
        self._installed = threading.Event()
        self._install_error: Optional[str] = None
        self._callback: Any = None  # keep the ctypes callback alive
        self._dropped = 0
        self._total = 0

    # ---- lifecycle -----------------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def install_error(self) -> Optional[str]:
        return self._install_error

    def start(self, *, event_min: int = EVENT_OBJECT_MIN,
              event_max: int = EVENT_OBJECT_MAX, process_id: int = 0) -> None:
        """Install the hook and start the pump thread. Idempotent."""
        if self.running:
            return
        self._stop.clear()
        self._installed.clear()
        self._install_error = None
        self._thread = threading.Thread(
            target=self._pump, args=(event_min, event_max, process_id),
            name="cie-winevent", daemon=True,
        )
        self._thread.start()
        if not self._installed.wait(timeout=5.0):
            raise TimeoutError("WinEvent pump thread did not install hooks in time")
        if self._install_error:
            raise OSError(self._install_error)

    def stop(self) -> None:
        """Stop monitoring. Idempotent."""
        thread = self._thread
        tid = self._tid
        self._thread = None
        if thread is None:
            return
        if tid:
            _USER32.PostThreadMessageW(tid, WM_QUIT, None, None)
        thread.join(timeout=5.0)
        self._installed.clear()

    # ---- pump ----------------------------------------------------------------------------

    def _pump(self, event_min: int, event_max: int, process_id: int) -> None:
        self._tid = _KERNEL32.GetCurrentThreadId()

        def _proc(hook, event, hwnd, id_object, id_child, dw_thread, dw_time):
            try:
                self._record(event, hwnd, id_object, id_child)
            except Exception:
                pass  # a monitor must never crash the pump

        self._callback = _WINEVENTPROC(_proc)
        hook = _USER32.SetWinEventHook(
            event_min, event_max, None, self._callback,
            process_id, 0, WINEVENT_OUTOFCONTEXT,
        )
        if not hook:
            self._install_error = (
                f"SetWinEventHook failed (Win32 error {ctypes.get_last_error()})"
            )
            self._installed.set()
            self._tid = 0
            return

        self._hooks = [int(hook)]
        self._installed.set()
        try:
            msg = win32.wt.MSG()
            # Out-of-context hooks are delivered through this thread's queue;
            # pumping is what invokes the callback. No dispatch needed.
            while _USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            uninstall = _UNINSTALL_WIN_EVENT_HOOK
            for h in self._hooks:
                if uninstall is not None:
                    uninstall(h)
            self._hooks.clear()
            self._tid = 0

    def _record(self, event: int, hwnd, id_object: int, id_child: int) -> None:
        entry: dict[str, Any] = {
            "ts": time.time(),
            "event": int(event),
            "event_name": event_name(int(event)),
            "hwnd": int(hwnd) if hwnd else 0,
            "id_object": int(id_object),
            "id_child": int(id_child),
        }
        if entry["hwnd"]:
            try:
                entry["pid"] = _pid_of(entry["hwnd"])
            except Exception:
                entry["pid"] = 0
        with self._lock:
            if len(self._buffer) == self._max_events:
                self._dropped += 1
            self._buffer.append(entry)
            self._total += 1

    # ---- consumption ------------------------------------------------------------------------

    def drain(self, *, pid: Optional[int] = None,
              events: Optional[list[Any]] = None,
              hwnd: Optional[int] = None,
              limit: Optional[int] = None) -> list[dict[str, Any]]:
        """Remove and return matching events.

        ``events`` accepts ids (int) or names (str). Non-matching events are
        kept in buffer order.
        """
        wanted_ids: Optional[set[int]] = None
        if events:
            wanted_ids = set()
            for e in events:
                if isinstance(e, str):
                    eid = event_id_for(e)
                    if eid is None:
                        try:
                            eid = int(e, 0)
                        except ValueError:
                            continue
                    wanted_ids.add(eid)
                else:
                    wanted_ids.add(int(e))

        result: list[dict[str, Any]] = []
        with self._lock:
            keep: deque[dict[str, Any]] = deque()
            while self._buffer:
                ev = self._buffer.popleft()
                if limit is not None and len(result) >= limit:
                    keep.append(ev)
                    continue
                if self._matches(ev, pid, wanted_ids, hwnd):
                    result.append(ev)
                else:
                    keep.append(ev)
            if keep:
                self._buffer.extendleft(reversed(keep))
        return result

    @staticmethod
    def _matches(ev: dict[str, Any], pid: Optional[int],
                 wanted_ids: Optional[set[int]], hwnd: Optional[int]) -> bool:
        if pid is not None and ev.get("pid") != pid:
            return False
        if wanted_ids is not None and ev["event"] not in wanted_ids:
            return False
        if hwnd is not None and ev["hwnd"] != hwnd:
            return False
        return True

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self.running,
                "buffered": len(self._buffer),
                "total": self._total,
                "dropped": self._dropped,
                "max_events": self._max_events,
                "install_error": self._install_error,
                "uninstall_available": _UNINSTALL_WIN_EVENT_HOOK is not None,
            }

    def clear(self) -> None:
        with self._lock:
            self._buffer.clear()

    def __enter__(self) -> "WinEventMonitor":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()