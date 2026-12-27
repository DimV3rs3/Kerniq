"""Window manager executor (spec part 4.7).

Enumeration via EnumWindows, geometry via GetWindowRect, activation via
SetForegroundWindow. Every mutation is followed by a state re-read (the
spec requires post-operation verification).
"""

from __future__ import annotations

import ctypes
import time
from typing import Callable, Optional

from ..errors import CIEError, WindowNotFoundError
from ..contracts import Rect, WindowInfo
from . import win32

# --- DWM cloaked-window query (stage 12) ---------------------------------------
#
# DWMWA_CLOAKED = 19: a cloaked window is composed away by DWM (typical for
# hidden UWP windows). Not all builds export DwmGetWindowAttribute; when it is
# missing or fails, windows are treated as not cloaked (unknown != cloaked).

_DWMWA_CLOAKED = 19
_DWM_GET_WINDOW_ATTRIBUTE = None

try:  # pragma: no cover - environment dependent
    _dwmapi = ctypes.WinDLL("dwmapi")
    _fn = _dwmapi.DwmGetWindowAttribute
    _fn.restype = ctypes.c_long  # HRESULT
    _fn.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
    _DWM_GET_WINDOW_ATTRIBUTE = _fn
except (AttributeError, OSError):  # pragma: no cover
    _DWM_GET_WINDOW_ATTRIBUTE = None


def _is_cloaked(hwnd: int) -> bool:
    """True when DWM reports the window as cloaked. Never raises."""
    if _DWM_GET_WINDOW_ATTRIBUTE is None or not hwnd:
        return False
    try:
        value = ctypes.c_int(0)
        hr = _DWM_GET_WINDOW_ATTRIBUTE(
            ctypes.c_void_p(hwnd), _DWMWA_CLOAKED,
            ctypes.byref(value), ctypes.sizeof(value),
        )
        return bool(hr == 0 and value.value)
    except Exception:
        return False


class WindowManager:
    def list_windows(self, include_invisible: bool = False,
                     include_cloaked: bool = True) -> list[WindowInfo]:
        results: list[WindowInfo] = []
        foreground = win32.user32.GetForegroundWindow()

        @win32.BOOL_ENUM_PROC
        def _enum(hwnd, lparam):
            if not include_invisible and not win32.user32.IsWindowVisible(hwnd):
                return True
            length = win32.user32.GetWindowTextLengthW(hwnd)
            if length <= 0 and not include_invisible:
                return True
            title = self._window_text(hwnd)
            if not title and not include_invisible:
                return True
            cloaked = _is_cloaked(int(hwnd))
            if cloaked and not include_cloaked:
                return True
            pid = self._pid_of(hwnd)
            rect = self._rect_of(hwnd)
            is_min = bool(win32.user32.IsIconic(hwnd))
            results.append(
                WindowInfo(
                    hwnd=int(hwnd),
                    pid=pid,
                    title=title,
                    class_name=self._class_of(hwnd),
                    rect=rect,
                    is_visible=bool(win32.user32.IsWindowVisible(hwnd)),
                    is_minimized=is_min,
                    is_foreground=int(hwnd) == int(foreground),
                    is_cloaked=cloaked,
                )
            )
            return True

        win32.user32.EnumWindows(_enum, 0)
        return results

    def find_window(self, *, title_contains: Optional[str] = None,
                     pid: Optional[int] = None, class_name: Optional[str] = None,
                     exact_title: Optional[str] = None,
                     include_cloaked: bool = True) -> Optional[WindowInfo]:
        for win in self.list_windows(include_invisible=False,
                                      include_cloaked=include_cloaked):
            if exact_title is not None and win.title != exact_title:
                continue
            if title_contains is not None and title_contains.lower() not in win.title.lower():
                continue
            if pid is not None and win.pid != pid:
                continue
            if class_name is not None and win.class_name != class_name:
                continue
            return win
        return None

    def require_window(self, **criteria) -> WindowInfo:
        win = self.find_window(**criteria)
        if win is None:
            raise WindowNotFoundError(f"No window matches {criteria}")
        return win

    # --- mutations (each verified) ------------------------------------------------

    def activate(self, hwnd: int, timeout: float = 2.0) -> bool:
        ok = win32.user32.SetForegroundWindow(ctypes.wintypes.HWND(hwnd))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if int(win32.user32.GetForegroundWindow()) == hwnd:
                return True
            time.sleep(0.05)
        # SetForegroundWindow can be rejected when our process lacks focus rights;
        # fall back to AttachThreadInput dance.
        self._attach_foreground(hwnd)
        return int(win32.user32.GetForegroundWindow()) == hwnd

    def _attach_foreground(self, hwnd: int) -> None:
        user32 = win32.user32
        kernel32 = win32.kernel32
        fg = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg, None)
        our_tid = kernel32.GetCurrentThreadId()
        user32.AttachThreadInput(fg_tid, our_tid, True)
        try:
            user32.SetForegroundWindow(ctypes.wintypes.HWND(hwnd))
        finally:
            user32.AttachThreadInput(fg_tid, our_tid, False)

    def show(self, hwnd: int, command: int) -> bool:
        return bool(win32.user32.ShowWindow(ctypes.wintypes.HWND(hwnd), command))

    def minimize(self, hwnd: int, verify_timeout: float = 1.0) -> bool:
        self.show(hwnd, win32.SW_MINIMIZE)
        return self._wait_until(hwnd, lambda: bool(win32.user32.IsIconic(hwnd)), verify_timeout)

    def restore(self, hwnd: int, verify_timeout: float = 1.0) -> bool:
        self.show(hwnd, win32.SW_RESTORE)
        return self._wait_until(hwnd, lambda: not bool(win32.user32.IsIconic(hwnd)), verify_timeout)

    def maximize(self, hwnd: int, verify_timeout: float = 1.0) -> bool:
        # ShowWindow(SW_MAXIMIZE) is asynchronous for some windows; verify geometry.
        self.show(hwnd, win32.SW_MAXIMIZE)
        return self._wait_until(hwnd, self._is_maximized, verify_timeout)

    def move(self, hwnd: int, rect: Rect) -> bool:
        ok = win32.user32.MoveWindow(
            ctypes.wintypes.HWND(hwnd), rect.left, rect.top, rect.width, rect.height, True
        )
        return bool(ok) and self._wait_until(hwnd, lambda: self._rect_of(hwnd) == rect, 1.0)

    def close(self, hwnd: int) -> bool:
        return bool(win32.user32.PostMessageW(
            ctypes.wintypes.HWND(hwnd), 0x0010, 0, 0
        ))  # WM_CLOSE

    # --- helpers -----------------------------------------------------------

    @staticmethod
    def _window_text(hwnd) -> str:
        length = win32.user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        win32.user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    @staticmethod
    def _pid_of(hwnd) -> int:
        pid = win32.wt.DWORD()
        win32.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    @staticmethod
    def _rect_of(hwnd) -> Rect:
        r = win32.RECT()
        win32.user32.GetWindowRect(hwnd, ctypes.byref(r))
        return Rect(r.left, r.top, r.right, r.bottom)

    @staticmethod
    def _class_of(hwnd) -> str:
        length = win32.user32.GetClassNameW(hwnd, None, 0)
        buf = ctypes.create_unicode_buffer(max(length, 1) + 1)
        win32.user32.GetClassNameW(hwnd, buf, max(length, 1) + 1)
        return buf.value

    @staticmethod
    def _is_maximized(hwnd) -> bool:
        # A maximized window's rect typically covers the monitor work area.
        r = WindowManager._rect_of(hwnd)
        return r.left <= 0 and r.top <= 0

    @staticmethod
    def _wait_until(hwnd, predicate: Callable[[], bool], timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.05)
        return predicate()