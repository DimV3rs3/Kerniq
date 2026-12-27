"""Clipboard executor (spec part 4.6).

OpenClipboard can fail while another process holds the clipboard; all
operations retry with short backoff. Reads are policy-gated by the engine
(read is READ_ONLY, but content may be sensitive — the engine logs every read).
"""

from __future__ import annotations

import ctypes
import time
from typing import Optional

from ..errors import ClipboardError
from . import win32


def _with_retries(op, what: str, retries: int = 10, delay: float = 0.05):
    last_err: Optional[OSError] = None
    for _ in range(retries):
        try:
            return op()
        except OSError as exc:
            last_err = exc
            time.sleep(delay)
    raise ClipboardError(f"{what} failed after {retries} retries: {last_err}")


class ClipboardExecutor:
    def read_text(self) -> str:
        """Return current clipboard text (empty string if none/not text)."""

        def _op() -> str:
            if not win32.user32.OpenClipboard(None):
                raise OSError(f"OpenClipboard error {win32.last_error()}")
            try:
                if not win32.user32.IsClipboardFormatAvailable(win32.CF_UNICODETEXT):
                    return ""
                handle = win32.user32.GetClipboardData(win32.CF_UNICODETEXT)
                if not handle:
                    return ""
                ptr = win32.kernel32.GlobalLock(handle)
                if not ptr:
                    raise OSError(f"GlobalLock error {win32.last_error()}")
                try:
                    return ctypes.c_wchar_p(ptr).value or ""
                finally:
                    win32.kernel32.GlobalUnlock(handle)
            finally:
                win32.user32.CloseClipboard()

        return _with_retries(_op, "clipboard read")

    def write_text(self, text: str) -> None:
        def _op() -> None:
            if not win32.user32.OpenClipboard(None):
                raise OSError(f"OpenClipboard error {win32.last_error()}")
            try:
                win32.user32.EmptyClipboard()
                data = text.encode("utf-16-le") + b"\x00\x00"
                handle = win32.kernel32.GlobalAlloc(win32.GMEM_MOVEABLE, len(data))
                if not handle:
                    raise OSError(f"GlobalAlloc error {win32.last_error()}")
                ptr = win32.kernel32.GlobalLock(handle)
                if not ptr:
                    raise OSError(f"GlobalLock error {win32.last_error()}")
                try:
                    ctypes.memmove(ptr, data, len(data))
                finally:
                    win32.kernel32.GlobalUnlock(handle)
                if not win32.user32.SetClipboardData(win32.CF_UNICODETEXT, handle):
                    raise OSError(f"SetClipboardData error {win32.last_error()}")
            finally:
                win32.user32.CloseClipboard()

        _with_retries(_op, "clipboard write")

    def clear(self) -> None:
        def _op() -> None:
            if not win32.user32.OpenClipboard(None):
                raise OSError(f"OpenClipboard error {win32.last_error()}")
            try:
                win32.user32.EmptyClipboard()
            finally:
                win32.user32.CloseClipboard()

        _with_retries(_op, "clipboard clear")