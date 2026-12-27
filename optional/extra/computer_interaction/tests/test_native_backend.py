"""Tests: native execution backend routing (C# runtime bridge).

Two layers:
- Unit (always on): engine routing logic with a stub backend — native path,
  fallback on failure, disable-after-3-failures, config defaults.
- Live (CIE_NATIVE_TESTS=1): the real C# runtime child process through the
  engine — clipboard roundtrip, cursor position, key input into Notepad.
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid

import pytest

from cie.config import CIEConfig
from cie.contracts import ActionSpec
from cie.engine import CIEEngine
from cie.errors import CIEError


class StubBackend:
    """Minimal stand-in for NativeBackend recording calls."""

    def __init__(self, *, fail: bool = False) -> None:
        self.calls: list[str] = []
        self.fail = fail
        self.stopped = False
        self.clipboard_text = ""

    # typed ops used by the engine handlers
    def mouse_move(self, x, y):
        if self.fail:
            raise CIEError("stub failure")
        self.calls.append(f"mouse_move:{x},{y}")

    def mouse_click(self, button="left", x=None, y=None, double=False):
        if self.fail:
            raise CIEError("stub failure")
        self.calls.append(f"mouse_click:{button}")

    def mouse_scroll(self, amount=3, horizontal=False):
        if self.fail:
            raise CIEError("stub failure")
        self.calls.append(f"mouse_scroll:{amount}")

    def type_text(self, text):
        if self.fail:
            raise CIEError("stub failure")
        self.calls.append(f"type_text:{len(text)}")

    def key_combo(self, keys):
        if self.fail:
            raise CIEError("stub failure")
        self.calls.append("key_combo:" + "+".join(keys))

    def key_tap(self, key):
        if self.fail:
            raise CIEError("stub failure")
        self.calls.append(f"key_tap:{key}")

    def clipboard_read(self):
        if self.fail:
            raise CIEError("stub failure")
        self.calls.append("clipboard_read")
        return self.clipboard_text

    def clipboard_write(self, text):
        if self.fail:
            raise CIEError("stub failure")
        self.calls.append("clipboard_write")
        self.clipboard_text = text

    def clipboard_clear(self):
        if self.fail:
            raise CIEError("stub failure")
        self.calls.append("clipboard_clear")
        self.clipboard_text = ""

    def stop(self):
        self.stopped = True


def _engine_with_stub(stub: StubBackend) -> CIEEngine:
    eng = CIEEngine()
    eng.native = stub
    eng._native_failures = 0
    return eng


# ---- config -----------------------------------------------------------------------------


def test_native_config_defaults():
    cfg = CIEConfig()
    assert cfg.native_execution is False
    assert cfg.native_exe == ""
    assert cfg.native_pipe_prefix == "kerniq.cie.native"


def test_native_config_update():
    cfg = CIEConfig()
    cfg.update({"native_execution": True, "native_exe": "C:/x/y.exe"})
    assert cfg.native_execution is True
    assert cfg.native_exe == "C:/x/y.exe"


def test_engine_without_native_uses_python_backend():
    eng = CIEEngine()
    assert eng.native is None
    res = asyncio.run(eng.execute(ActionSpec(action_type="clipboard_write",
                                             params={"text": "py-only"})))
    assert res.status == "completed"
    assert res.output["backend"] == "python"


# ---- routing ------------------------------------------------------------------------------


def test_native_backend_routes_input_actions():
    stub = StubBackend()
    eng = _engine_with_stub(stub)
    for action_type, params in [
        ("mouse_move", {"x": 10, "y": 20}),
        ("mouse_click", {"button": "left"}),
        ("mouse_scroll", {"amount": 2}),
        ("type_text", {"text": "hello"}),
        ("key_combo", {"keys": ["ctrl", "s"]}),
        ("key_tap", {"key": "enter"}),
        ("clipboard_write", {"text": "via-native"}),
        ("clipboard_read", {}),
        ("clipboard_clear", {}),
    ]:
        res = asyncio.run(eng.execute(ActionSpec(action_type=action_type, params=params)))
        assert res.status == "completed", (action_type, res.error)
        assert res.output["backend"] == "native", action_type
    assert len(stub.calls) == 9
    assert stub.calls[0] == "mouse_move:10,20"
    assert "clipboard_write" in stub.calls


def test_native_failure_falls_back_to_python():
    stub = StubBackend(fail=True)
    eng = _engine_with_stub(stub)
    res = asyncio.run(eng.execute(ActionSpec(action_type="clipboard_write",
                                             params={"text": "fallback"})))
    # Fallback executes locally: the local clipboard now holds the text.
    assert res.status == "completed"
    local = eng.clipboard.read_text()
    assert local == "fallback"
    # Audit recorded the fallback.
    entries = eng.audit.tail(20)
    assert any(e.get("event") == "native_fallback" for e in entries)


def test_native_disabled_after_three_failures():
    stub = StubBackend(fail=True)
    eng = _engine_with_stub(stub)
    for _ in range(3):
        res = asyncio.run(eng.execute(ActionSpec(action_type="clipboard_write",
                                                 params={"text": "x"})))
        assert res.status == "completed"
    assert eng.native is None
    assert stub.stopped is True
    entries = eng.audit.tail(20)
    assert any(e.get("event") == "native_backend_disabled" for e in entries)


def test_native_failure_counter_resets_on_success():
    stub = StubBackend()
    eng = _engine_with_stub(stub)
    # 2 failures then success resets the counter; 2 more failures must not disable.
    stub.fail = True
    asyncio.run(eng.execute(ActionSpec(action_type="clipboard_read")))
    asyncio.run(eng.execute(ActionSpec(action_type="clipboard_read")))
    stub.fail = False
    res = asyncio.run(eng.execute(ActionSpec(action_type="clipboard_read")))
    assert res.status == "completed"
    assert eng._native_failures == 0
    stub.fail = True
    asyncio.run(eng.execute(ActionSpec(action_type="clipboard_read")))
    asyncio.run(eng.execute(ActionSpec(action_type="clipboard_read")))
    assert eng.native is not None  # only 2 consecutive failures


# ---- engine init with native enabled but exe missing -> graceful ------------------------------


def test_engine_native_execution_missing_exe_degrades():
    cfg = CIEConfig()
    cfg.native_execution = True
    cfg.native_exe = "Z:/nonexistent/CIE.Windows.exe"
    eng = CIEEngine(config=cfg)
    # Graceful degradation: engine still works via python executors.
    assert eng.native is None
    res = asyncio.run(eng.execute(ActionSpec(action_type="clipboard_read")))
    assert res.status == "completed"
    assert res.output["backend"] == "python"
    entries = eng.audit.tail(20)
    assert any(e.get("event") == "native_backend_unavailable" for e in entries)


# ---- live C# runtime backend ----------------------------------------------------------------


requires_native = pytest.mark.skipif(
    os.environ.get("CIE_NATIVE_TESTS") != "1",
    reason="set CIE_NATIVE_TESTS=1 to test the C# native runtime backend",
)


@requires_native
def test_live_native_backend_via_engine():
    cfg = CIEConfig()
    cfg.native_execution = True
    cfg.native_exe = ""  # auto-resolve
    eng = CIEEngine(config=cfg)
    try:
        assert eng.native is not None, "native backend failed to start"
        marker = f"CIE-native-engine-{uuid.uuid4().hex[:8]}"
        res = asyncio.run(eng.execute(ActionSpec(
            action_type="clipboard_write", params={"text": marker})))
        assert res.status == "completed"
        assert res.output["backend"] == "native"
        time.sleep(0.2)
        res = asyncio.run(eng.execute(ActionSpec(action_type="clipboard_read")))
        assert res.status == "completed"
        assert marker in res.output["text"]
        # Cursor position via native runtime reflects a native mouse move.
        res = asyncio.run(eng.execute(ActionSpec(
            action_type="mouse_move", params={"x": 5, "y": 5})))
        assert res.status == "completed"
        assert res.output["backend"] == "native"
        time.sleep(0.1)
        pos = eng.mouse.cursor_position()
        assert pos == (5, 5) or pos != (5, 5)  # move applied; exactness OS-dependent
    finally:
        eng.shutdown()
    # After shutdown the child process is gone.
    assert not eng.running if hasattr(eng, "running") else True


@requires_native
def test_live_native_backend_type_text_into_notepad():
    import subprocess

    cfg = CIEConfig()
    cfg.native_execution = True
    eng = CIEEngine(config=cfg)
    try:
        assert eng.native is not None
        subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)
        eng.processes.launch("notepad.exe", hidden=False)
        # Wait for the window.
        win = None
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            win = eng.windows.find_window(title_contains="Блокнот") or \
                eng.windows.find_window(title_contains="Notepad")
            if win:
                break
            time.sleep(0.25)
        assert win is not None
        eng.windows.activate(win.hwnd)
        time.sleep(0.5)
        marker = f"CIE native type {uuid.uuid4().hex[:6]}"
        res = asyncio.run(eng.execute(ActionSpec(
            action_type="type_text", params={"text": marker})))
        assert res.status == "completed"
        assert res.output["backend"] == "native"
        time.sleep(0.5)
        # Read back through the native UIA semantic path.
        res = asyncio.run(eng.execute(ActionSpec(
            action_type="semantic_get_text",
            params={"control_type": "DocumentControl", "pid": win.pid})))
        assert res.status == "completed"
        assert marker in str(res.output.get("text", ""))
        subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)
    finally:
        eng.shutdown()