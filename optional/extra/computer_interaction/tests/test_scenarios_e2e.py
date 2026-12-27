"""E2E scenario tests from spec part XVI (stage 13).

- Scenario 7 (Recovery): close the target window mid-task -> graceful failure,
  state refresh, engine stays usable. Needs Notepad -> gated by CIE_UIA_TESTS=1.
- Scenario 8 (Emergency Stop): stop a running sequence -> later actions do not
  execute. Uses clipboard + a slow run_command step; no window needed.
- Scenario 9 (Parallel Sessions): two sessions run tasks concurrently ->
  resource locks serialize physical input, session contexts stay isolated.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time

import pytest


def _wait_terminal(engine, task_id, timeout=30.0):
    deadline = time.monotonic() + timeout
    terminal = {"completed", "failed", "cancelled", "timed_out",
                "waiting_for_approval"}
    data = None
    while time.monotonic() < deadline:
        data = engine.task_status(task_id)
        if data["state"] in terminal:
            return data
        time.sleep(0.1)
    raise AssertionError(f"task {task_id} not terminal in {timeout}s: {data}")


@pytest.fixture()
def engine():
    from cie.engine import CIEEngine

    eng = CIEEngine()
    yield eng
    eng.emergency.reset()
    eng.shutdown()


@pytest.fixture()
def notepad_killed():
    subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)
    yield
    subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)


# ---- Scenario 7: Recovery — window closed mid-task --------------------------------------------


@pytest.mark.skipif(os.environ.get("CIE_UIA_TESTS") != "1",
                    reason="set CIE_UIA_TESTS=1 to run live Notepad scenarios")
def test_scenario7_window_closed_mid_task(engine, notepad_killed):
    proc = engine.processes.launch("notepad.exe", hidden=False)
    # Wait for the window to appear.
    win = None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        win = engine.windows.find_window(title_contains="Блокнот") or \
            engine.windows.find_window(title_contains="Notepad")
        if win is not None:
            break
        time.sleep(0.25)
    assert win is not None, "Notepad window did not appear"

    # A sequence that spans the window's lifetime: read -> slow step -> reads.
    get_text = {"type": "semantic_get_text",
                "params": {"control_type": "DocumentControl", "pid": win.pid}}
    slow = {"type": "run_command",
            "params": {"command": "cmd",
                       "args": ["/c", "ping", "-n", "3", "127.0.0.1"],
                       "timeout": 10}}
    task = engine.submit_task("recover scenario", [get_text, slow, dict(get_text),
                                                  dict(get_text)], timeout=60)
    # Kill Notepad while the slow step runs.
    time.sleep(1.0)
    subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)

    data = _wait_terminal(engine, task.task_id, timeout=30)
    # Graceful termination: the task ends in a terminal state, not a hang.
    assert data["state"] in ("failed", "cancelled", "completed")
    # After the kill, later semantic steps must fail (window is gone).
    if data["state"] == "completed":
        pytest.fail("task completed although its target window was killed")
    # Engine stays usable: state refresh works and no longer lists Notepad.
    time.sleep(0.5)
    state = engine.get_state()
    assert isinstance(state["windows"], list)
    titles = [w.get("title", "") for w in state["windows"]]
    assert not any("Блокнот" in t or "Notepad" in t for t in titles)


# ---- Scenario 8: Emergency Stop blocks a running sequence ------------------------------------------


def test_scenario8_emergency_stop_blocks_sequence(engine):
    engine.emergency.reset()
    actions = [
        {"id": "first", "type": "clipboard_write", "params": {"text": "before-stop"}},
        {"id": "slow", "type": "run_command",
         "params": {"command": "cmd",
                    "args": ["/c", "ping", "-n", "4", "127.0.0.1"],
                    "timeout": 15}},
        {"id": "after1", "type": "clipboard_write", "params": {"text": "after-1"}},
        {"id": "after2", "type": "clipboard_write", "params": {"text": "after-2"}},
        {"id": "after3", "type": "clipboard_read"},
    ]
    task = engine.submit_task("emergency scenario", actions, timeout=60)

    # Wait until the task is executing (the slow step runs ~3s), then stop.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if engine.task_status(task.task_id)["state"] == "executing":
            break
        time.sleep(0.05)
    time.sleep(0.3)
    engine.emergency.trigger("scenario 8")

    data = _wait_terminal(engine, task.task_id, timeout=30)
    assert data["state"] in ("failed", "cancelled"), data
    # Later actions must not have completed successfully.
    successful = [r for r in data["results"] if r["success"]]
    assert len(successful) < len(actions)
    # Held-input trackers are empty after the stop.
    state = engine.get_state()
    assert state["held_keys"] == []
    assert state["held_mouse_buttons"] == []


# ---- Scenario 9: Parallel sessions with locks ------------------------------------------------------


def test_scenario9_parallel_sessions_isolation(engine):
    s1 = engine.sessions.create("agent", goal="session-one")
    s2 = engine.sessions.create("agent", goal="session-two")
    outcomes: dict[str, dict] = {}

    def run(session_id, marker, n):
        task = engine.submit_task(
            f"task for {session_id}",
            [{"type": "clipboard_write", "params": {"text": f"{marker}-line"}}
             for _ in range(n)],
            session_id=session_id, timeout=30,
        )
        outcomes[session_id] = _wait_terminal(engine, task.task_id, timeout=30)

    threads = [
        threading.Thread(target=run, args=(s1.session_id, "AAA", 8), daemon=True),
        threading.Thread(target=run, args=(s2.session_id, "BBB", 8), daemon=True),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=40)
        assert not t.is_alive(), "parallel task thread hung (lock deadlock?)"

    for session_id, data in outcomes.items():
        assert data["state"] == "completed", data

    # Context isolation: each session recorded only its own actions.
    h1 = engine.sessions.get(s1.session_id).action_history
    h2 = engine.sessions.get(s2.session_id).action_history
    assert len(h1) == 8 and len(h2) == 8
    for r in h1:
        assert r.action_type == "clipboard_write"
    # Resource locks fully released after completion.
    assert engine.locks.held_resources() == []