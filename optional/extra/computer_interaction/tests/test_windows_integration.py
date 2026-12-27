"""Integration tests against the live Windows desktop.

These run real OS calls but only use safe operations: enumeration, capture,
clipboard round-trip (with restore), and a hidden test window is NOT created —
we enumerate what already exists. Marked so they can be skipped on non-Windows
or in restricted CI.
"""

from __future__ import annotations

import sys

import pytest

pytest.importorskip("ctypes.wintypes", reason="Windows-only")

from cie.engine import CIEEngine  # noqa: E402
from cie.contracts import ActionSpec  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    eng = CIEEngine()
    yield eng
    eng.shutdown()


def test_get_state(engine):
    state = engine.get_state()
    assert isinstance(state["windows"], list)
    assert state["autonomy_mode"] in ("observer", "assisted", "autonomous")
    assert isinstance(state["cursor"], dict)


def test_list_windows_includes_desktop(engine):
    windows = engine.windows.list_windows()
    # There is always at least one visible top-level window on an interactive session.
    assert len(windows) >= 1
    for w in windows:
        assert w.hwnd != 0


def test_list_processes_includes_self(engine):
    import os

    processes = engine.processes.list_processes()
    pids = {p.pid for p in processes}
    assert os.getpid() in pids


def test_screenshot_capture(engine, tmp_path):
    meta = engine.screenshots.capture_display(-1, tmp_path / "shot.bmp", "bmp")
    assert meta.width > 0 and meta.height > 0
    data = (tmp_path / "shot.bmp").read_bytes()
    assert data[:2] == b"BM"


def test_clipboard_roundtrip(engine):
    original = engine.clipboard.read_text()
    try:
        engine.clipboard.write_text("KERNIQ_CIE_TEST_42")
        assert engine.clipboard.read_text() == "KERNIQ_CIE_TEST_42"
    finally:
        engine.clipboard.write_text(original)
    assert engine.clipboard.read_text() == original


def test_emergency_stop_blocks_actions(engine):
    engine.emergency.reset()
    engine.emergency.trigger("test")
    from cie.errors import EmergencyStopError

    with pytest.raises(EmergencyStopError):
        engine.emergency.check()
    engine.emergency.reset()


def test_act_read_only_via_engine(engine):
    import asyncio

    async def run():
        return await engine.execute(ActionSpec(action_type="clipboard_read"), "")

    result = asyncio.run(run())
    assert result.success is True
    assert "text" in (result.output or {})