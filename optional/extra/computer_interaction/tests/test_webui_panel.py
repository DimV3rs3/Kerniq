"""Tests: CIE web panel (stage 10)."""

import json
import sys
import threading
import time
import urllib.request

import pytest

pytest.importorskip("ctypes.wintypes", reason="Windows-only engine tests")

from cie.engine import CIEEngine  # noqa: E402
from cie.webui.server import PanelServer  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    eng = CIEEngine()
    yield eng
    eng.shutdown()


@pytest.fixture()
def panel(engine):
    srv = PanelServer(engine, host="127.0.0.1", port=0)  # port 0 = ephemeral
    port = srv.start()
    yield srv
    srv.stop()


def _get(url: str):
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.status, resp.read()


def _post(url: str, obj: dict):
    req = urllib.request.Request(
        url, data=json.dumps(obj).encode(), method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode())


def test_panel_serves_index(panel):
    status, body = _get(f"http://127.0.0.1:{panel.bound_port}/")
    assert status == 200
    assert b"Kerniq CIE" in body


def test_panel_status_endpoint(panel, engine):
    status, body = _get(f"http://127.0.0.1:{panel.bound_port}/api/status")
    assert status == 200
    data = json.loads(body.decode())
    assert data["autonomy_mode"] in ("observer", "assisted", "autonomous")
    assert "windows" in data


def test_panel_emergency_stop_roundtrip(panel, engine):
    engine.emergency.reset()
    status, data = _post(f"http://127.0.0.1:{panel.bound_port}/api/emergency/stop", {})
    assert status == 200 and data["ok"]
    assert engine.emergency.triggered
    status, data = _post(f"http://127.0.0.1:{panel.bound_port}/api/emergency/reset", {})
    assert status == 200 and data["ok"]
    assert not engine.emergency.triggered


def test_panel_tasks_and_audit(panel, engine):
    task = engine.submit_task("panel test", [{"type": "clipboard_read"}])
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if engine.task_status(task.task_id)["state"] in (
            "completed", "failed", "cancelled", "timed_out"):
            break
        time.sleep(0.1)
    status, body = _get(f"http://127.0.0.1:{panel.bound_port}/api/tasks")
    assert status == 200
    tasks = json.loads(body.decode())["tasks"]
    assert any(t["task_id"] == task.task_id for t in tasks)

    status, body = _get(f"http://127.0.0.1:{panel.bound_port}/api/audit")
    assert status == 200
    assert isinstance(json.loads(body.decode())["entries"], list)


def test_panel_404(panel):
    try:
        _get(f"http://127.0.0.1:{panel.bound_port}/nope")
        assert False, "expected HTTP error"
    except urllib.error.HTTPError as exc:
        assert exc.code == 404


def test_panel_disabled_config_does_not_break_plugin():
    # webui_enabled=False must keep the engine functional.
    eng = CIEEngine()
    try:
        eng.config.webui_enabled = False
        state = eng.get_state()
        assert isinstance(state["windows"], list)
    finally:
        eng.shutdown()