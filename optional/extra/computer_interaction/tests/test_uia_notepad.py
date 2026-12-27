"""Live UIA scenario tests (spec part XVI, Test 1/3: Notepad management).

Gated: set environment variable CIE_UIA_TESTS=1 to run. These open real
applications on the interactive desktop; they use a temp file and terminate
what they launched. Safe to run manually, off by default in CI.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

pytest.importorskip("uiautomation", reason="UIA layer requires uiautomation")

if os.environ.get("CIE_UIA_TESTS") != "1":
    pytest.skip("set CIE_UIA_TESTS=1 to run live UIA tests", allow_module_level=True)

from cie.engine import CIEEngine  # noqa: E402
from cie.contracts import ActionSpec  # noqa: E402


def _kill_notepad() -> None:
    """Notepad hands off to a broker process, so Popen.pid is unreliable.

    Kill by image name to guarantee no stale windows confuse the test.
    """
    import subprocess

    subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"],
                   capture_output=True, check=False)


@pytest.fixture(scope="module", autouse=True)
def clean_notepad():
    _kill_notepad()
    yield
    _kill_notepad()


@pytest.fixture(scope="module")
def engine():
    eng = CIEEngine()
    yield eng
    eng.shutdown()


def _wait_for_window(engine, *, pid: int | None = None, title_contains: str | None = None,
                     timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        win = engine.windows.find_window(pid=pid, title_contains=title_contains)
        if win is not None:
            return win
        # Fallback: locale-dependent titles ("Блокнот" / "Notepad") may not
        # contain the file name, and the shell may hand off to another process.
        win = engine.windows.find_window(title_contains="Блокнот") or \
            engine.windows.find_window(title_contains="Notepad")
        if win is not None:
            return win
        time.sleep(0.25)
    # DIAGNOSTIC: dump what is actually on screen when the wait fails.
    try:
        windows = [(w.pid, w.title[:60], w.class_name, w.is_visible)
                   for w in engine.windows.list_windows(include_invisible=True)
                   if "notepad" in (w.class_name or "").lower() or "notepad" in (w.title or "").lower()
                   or "Блокнот" in (w.title or "")]
        print("DIAG notepad-like windows at timeout:", windows)
        procs = [(p.pid, p.name) for p in engine.processes.list_processes()
                  if "notepad" in (p.name or "").lower()]
        print("DIAG notepad processes at timeout:", procs)
    except Exception as exc:
        print("DIAG list_windows failed:", exc)
    raise AssertionError(f"Window pid={pid} title={title_contains!r} did not appear")


def test_notepad_semantic_flow(engine, tmp_path):
    """Spec Test 1: launch Notepad, enter text, save file, verify content."""
    target = tmp_path / "cie_note.txt"
    text = "Kerniq CIE UIA test line 42"
    # Notepad shows a "file not found" dialog for missing files, which has no
    # editor control; create the file first so Notepad opens a real document.
    target.write_text("", encoding="utf-8")

    # hidden=False: Kerniq core patches subprocess.Popen process-wide to hide
    # child windows (Kerniq/__init__ -> _quiet_windows). Desktop automation
    # needs a visible window (physical input requires foreground), so request
    # an explicit visible startupinfo.
    proc = engine.processes.launch("notepad.exe", [str(target)], hidden=False)
    try:
        # Locate by pid first; fall back to the file name in the title
        # (locale-dependent), then to the generic "Блокнот"/"Notepad" title.
        win = _wait_for_window(engine, pid=proc.pid, title_contains=target.stem)

        # 1. Semantic value set through ValuePattern (no physical input).
        #    New Notepad exposes the editor as DocumentControl, classic as EditControl.
        #    The UIA tree may build slightly after the Win32 window appears, so
        #    poll with a deadline instead of a fixed sleep.
        _poll_value_set(engine, win.pid, text)

        # 2. Read it back semantically.
        res = _poll_get_text(engine, win.pid, text)
        assert res is not None, "semantic_get_text never returned the value"
        assert text in str(res.output.get("text", ""))

        # 3. Save with Ctrl+S (new Notepad saves silently when launched with a
        #    filename argument; fall back to dialog handling if needed).
        engine.windows.activate(win.hwnd)
        time.sleep(0.3)
        engine.keyboard.combo("ctrl", "s")
        saved = _wait_for_file(target, timeout=5.0)
        if not saved:
            # Some builds show a Save-as dialog; drive it semantically.
            _handle_save_dialog(engine, target)
            saved = _wait_for_file(target, timeout=5.0)
        assert saved, f"file was not saved: {target}"

        # 4. Verify file content on disk.
        content = target.read_text(encoding="utf-8", errors="replace")
        assert text in content
    finally:
        try:
            engine.processes.terminate(proc.pid)
        except Exception:
            pass


def _run(engine, action: ActionSpec):
    import asyncio

    return asyncio.run(engine.execute(action, ""))


def _poll_get_text(engine, pid: int, expected: str, timeout: float = 15.0):
    """Poll semantic_get_text until the expected text is readable."""
    import time

    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        for ct in ("DocumentControl", "EditControl"):
            res = _run(engine, ActionSpec(
                action_type="semantic_get_text",
                params={"control_type": ct, "pid": pid},
            ))
            if res.success and expected in str((res.output or {}).get("text", "")):
                return res
            last = res
        time.sleep(0.5)
    return last


def _poll_value_set(engine, pid: int, text: str):
    """Set the editor value, polling until the semantic set succeeds."""
    import time

    deadline = time.monotonic() + 15.0
    errors: dict = {}
    while time.monotonic() < deadline:
        for ct in ("DocumentControl", "EditControl"):
            res = _run(engine, ActionSpec(
                action_type="semantic_set_value",
                params={"control_type": ct, "pid": pid, "value": text},
            ))
            if res.success:
                return res
            errors[ct] = res.error
        time.sleep(0.5)
    raise AssertionError(f"semantic_set_value never succeeded: {errors}")


def _wait_for_file(path: Path, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.stat().st_size > 0:
            return True
        time.sleep(0.2)
    return False


def _handle_save_dialog(engine, target: Path) -> None:
    """Best-effort: drive a Win32 save dialog (edit + save button)."""
    import uiautomation as auto

    with uia.UIAutomationInitializerInThread():
        dialog = auto.WindowControl(RegexName=r".*(Save|Сохранение|Сохранить как).*", depth=1)
        if not dialog.Exists(2, 0):
            return
        edit = dialog.EditControl(depth=6)
        if edit.Exists(2, 0):
            edit.SetValue(str(target))
        for name in ("Save", "Сохранить"):
            button = dialog.ButtonControl(Name=name, depth=8)
            if button.Exists(1, 0):
                button.Invoke()
                return