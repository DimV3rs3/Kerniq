"""Live Notepad adapter tests (stage 11).

Gated: set environment variable CIE_UIA_TESTS=1 to run. Opens real Notepad
windows on the interactive desktop; safe (temp files, process killed in
teardown). Off by default in CI.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

pytest.importorskip("uiautomation", reason="UIA layer requires uiautomation")

if os.environ.get("CIE_UIA_TESTS") != "1":
    pytest.skip("set CIE_UIA_TESTS=1 to run live adapter tests",
                allow_module_level=True)

from cie.engine import CIEEngine  # noqa: E402


def _kill_notepad() -> None:
    subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)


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


def test_notepad_adapter_full_flow(engine, tmp_path):
    """open_file -> set_text -> get_text -> save -> verify disk -> close."""
    target = tmp_path / "adapter_note.txt"
    text = "Kerniq CIE adapter test line 42"

    adapter = engine.adapters.get("notepad")
    assert adapter.detect() is True

    opened = adapter.invoke("open_file", {"path": str(target)})
    assert "hwnd" in opened

    # Give the editor a moment, then set text semantically.
    deadline = time.monotonic() + 15
    result = None
    while time.monotonic() < deadline:
        result = adapter.invoke("set_text", {"text": text})
        if result.get("set"):
            break
        time.sleep(0.5)
    assert result and result.get("set"), "set_text never succeeded"

    # Read back semantically.
    deadline = time.monotonic() + 10
    readback = None
    while time.monotonic() < deadline:
        readback = adapter.invoke("get_text", {})
        if text in str(readback.get("text", "")):
            break
        time.sleep(0.5)
    assert readback and text in str(readback.get("text", ""))

    # Save with Ctrl+S and verify the file on disk.
    adapter.invoke("save", {})
    saved = False
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if target.exists() and text in target.read_text(encoding="utf-8", errors="replace"):
            saved = True
            break
        time.sleep(0.25)
    assert saved, "file was not saved to disk"

    adapter.invoke("close", {})
    time.sleep(0.5)
    _kill_notepad()


def test_notepad_adapter_via_engine_actions(engine, tmp_path):
    """Adapter methods are reachable as computer.act action types."""
    import asyncio

    target = tmp_path / "adapter_via_act.txt"
    target.write_text("initial", encoding="utf-8")

    async def run(action_type, params):
        from cie.contracts import ActionSpec
        return await engine.execute(ActionSpec(action_type=action_type, params=params), "")

    opened = asyncio.run(run("adapter.notepad.open_file", {"path": str(target)}))
    assert opened.success, opened.error

    # Poll until the UIA tree is ready (same pattern as the first test).
    set_res = None
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        set_res = asyncio.run(run("adapter.notepad.set_text", {"text": "VIA ACT 777"}))
        if set_res.success:
            break
        time.sleep(0.5)
    assert set_res and set_res.success, set_res.error if set_res else "set_text never ran"

    get_res = None
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        get_res = asyncio.run(run("adapter.notepad.get_text", {}))
        if get_res.success and "VIA ACT 777" in str(get_res.output.get("text", "")):
            break
        time.sleep(0.5)
    assert get_res and get_res.success
    assert "VIA ACT 777" in str(get_res.output.get("text", ""))

    save_res = asyncio.run(run("adapter.notepad.save", {}))
    assert save_res.success

    # Verify disk content.
    deadline = time.monotonic() + 10
    ok = False
    while time.monotonic() < deadline:
        if target.exists() and "VIA ACT 777" in target.read_text(encoding="utf-8", errors="replace"):
            ok = True
            break
        time.sleep(0.25)
    assert ok, "saved file content mismatch"

    close_res = asyncio.run(run("adapter.notepad.close", {}))
    assert close_res.success
    time.sleep(0.5)
    _kill_notepad()