"""Notepad adapter (stage 11).

Wraps Windows Notepad behind a small typed surface. Uses the semantic (UIA)
channel for text when possible; physical input only where the app offers no
semantic path (Ctrl+S save). Degrades to ``available() == False`` on systems
without Notepad.

Locale note: window titles are locale-dependent ("Блокнот" / "Notepad");
window discovery tries the file name first, then known title fragments.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any, Optional

from ...contracts import RiskLevel
from ...errors import CIEError
from ..base import (
    AdapterError,
    AdapterMethod,
    AdapterMethodNotFound,
    AdapterUnavailable,
    ApplicationAdapter,
)

_TITLE_CANDIDATES = ("Блокнот", "Notepad")
_EDITOR_TYPES = ("DocumentControl", "EditControl")


class NotepadAdapter(ApplicationAdapter):
    name = "notepad"
    description = "Windows Notepad: open file, semantic text access, save, close."

    methods = (
        AdapterMethod("open_file", "Open (or create) a file in Notepad.",
                      {"path": "string"}, RiskLevel.LOW),
        AdapterMethod("launch", "Open Notepad without a file.", {}, RiskLevel.LOW),
        AdapterMethod("set_text", "Replace the editor content via UIA ValuePattern.",
                      {"text": "string"}, RiskLevel.MEDIUM),
        AdapterMethod("get_text", "Read the editor content via UIA.", {}, RiskLevel.READ_ONLY),
        AdapterMethod("save", "Save with Ctrl+S (window is activated first).",
                      {}, RiskLevel.MEDIUM, locks=("keyboard",)),
        AdapterMethod("close", "Close the Notepad window (WM_CLOSE).", {}, RiskLevel.MEDIUM),
    )

    def __init__(self, engine: Any = None) -> None:
        self._engine = engine
        self._hwnd: Optional[int] = None

    # ---- detection -----------------------------------------------------------------

    def available(self) -> bool:
        if shutil.which("notepad.exe") or shutil.which("notepad"):
            return True
        windir = getattr(__import__("os").environ, "get", lambda k, d="": d)("WINDIR", r"C:\Windows")
        return Path(windir, "notepad.exe").exists()

    def _require_engine(self) -> Any:
        if self._engine is None:
            raise AdapterUnavailable("notepad adapter has no engine reference")
        return self._engine

    # ---- window discovery -------------------------------------------------------------

    def _find_window(self, title_contains: Optional[str] = None):
        engine = self._require_engine()
        candidates: list[Optional[str]] = []
        if title_contains:
            candidates.append(title_contains)
        candidates.extend(_TITLE_CANDIDATES)
        for cand in candidates:
            if cand is None:
                continue
            win = engine.windows.find_window(title_contains=cand)
            if win is not None:
                self._hwnd = win.hwnd
                return win
        raise AdapterError("Notepad window not found", code="ADAPTER_NOTEPAD_WINDOW")

    def _wait_window(self, timeout: float = 15.0, title_contains: Optional[str] = None):
        engine = self._require_engine()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                return self._find_window(title_contains)
            except AdapterError:
                time.sleep(0.25)
        raise AdapterError(
            f"Notepad window did not appear within {timeout}s",
            code="ADAPTER_NOTEPAD_WINDOW",
        )

    # ---- method dispatch ------------------------------------------------------------------

    def invoke(self, method: str, params: dict[str, Any]) -> Any:
        handler = {
            "open_file": self._open_file,
            "launch": self._launch,
            "set_text": self._set_text,
            "get_text": self._get_text,
            "save": self._save,
            "close": self._close,
        }.get(method)
        if handler is None:
            raise AdapterMethodNotFound(f"notepad adapter has no method '{method}'")
        return handler(params or {})

    # ---- methods ---------------------------------------------------------------------------------

    def _open_file(self, params: dict[str, Any]) -> dict[str, Any]:
        engine = self._require_engine()
        path = str(params.get("path") or "")
        if not path:
            raise AdapterError("open_file requires 'path'", code="ADAPTER_PARAMS")
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            # Notepad shows a "file not found" dialog for missing files;
            # create an empty file so it opens a real editor.
            p.write_text("", encoding="utf-8")
        proc = engine.processes.launch("notepad.exe", [str(p)], hidden=False)
        win = self._wait_window(title_contains=p.stem)
        return {"hwnd": win.hwnd, "pid": win.pid, "proc_pid": proc.pid, "path": str(p)}

    def _launch(self, params: dict[str, Any]) -> dict[str, Any]:
        engine = self._require_engine()
        engine.processes.launch("notepad.exe", hidden=False)
        win = self._wait_window()
        return {"hwnd": win.hwnd, "pid": win.pid}

    def _locator(self) -> dict[str, Any]:
        if self._hwnd is None:
            raise AdapterError("no Notepad window tracked; call open_file/launch first",
                               code="ADAPTER_NOTEPAD_WINDOW")
        return {"hwnd": self._hwnd}

    def _set_text(self, params: dict[str, Any]) -> dict[str, Any]:
        text = str(params.get("text", ""))
        engine = self._require_engine()
        locator = self._locator()
        last_error: Optional[str] = None
        for control_type in _EDITOR_TYPES:
            try:
                engine.semantic.set_value({**locator, "control_type": control_type,
                                           "value": text})
                return {"set": True, "chars": len(text), "control_type": control_type}
            except CIEError as exc:
                last_error = str(exc)
        raise AdapterError(f"could not set Notepad text: {last_error}",
                           code="ADAPTER_NOTEPAD_TEXT")

    def _get_text(self, params: dict[str, Any]) -> dict[str, Any]:
        engine = self._require_engine()
        locator = self._locator()
        last_error: Optional[str] = None
        for control_type in _EDITOR_TYPES:
            try:
                result = engine.semantic.get_text({**locator, "control_type": control_type})
                text = str((result or {}).get("text", ""))
                return {"text": text, "control_type": control_type}
            except CIEError as exc:
                last_error = str(exc)
        raise AdapterError(f"could not read Notepad text: {last_error}",
                           code="ADAPTER_NOTEPAD_TEXT")

    def _save(self, params: dict[str, Any]) -> dict[str, Any]:
        engine = self._require_engine()
        if self._hwnd is None:
            raise AdapterError("no Notepad window tracked", code="ADAPTER_NOTEPAD_WINDOW")
        engine.windows.activate(self._hwnd)
        time.sleep(0.2)
        engine.keyboard.combo("ctrl", "s")
        return {"saved": True}

    def _close(self, params: dict[str, Any]) -> dict[str, Any]:
        engine = self._require_engine()
        if self._hwnd is None:
            raise AdapterError("no Notepad window tracked", code="ADAPTER_NOTEPAD_WINDOW")
        engine.windows.close(self._hwnd)
        hwnd = self._hwnd
        self._hwnd = None
        # WM_CLOSE on a dirty document raises a confirmation dialog; the dialog
        # is left for the caller (documented limitation) or handled by policy.
        return {"closed": True, "hwnd": hwnd}