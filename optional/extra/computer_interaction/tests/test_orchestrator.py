"""Tests: orchestrator task FSM and execution loop (live Windows)."""

import sys
import time

import pytest

pytest.importorskip("ctypes.wintypes", reason="Windows-only")

from cie.engine import CIEEngine  # noqa: E402
from cie.errors import CIEError  # noqa: E402
from cie.contracts import TaskState  # noqa: E402
from cie.orchestrator import Orchestrator, _TRANSITIONS  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    eng = CIEEngine()
    yield eng
    eng.shutdown()


def _wait_terminal(engine, task_id, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = engine.task_status(task_id)
        if data["state"] in ("completed", "failed", "cancelled", "timed_out",
                             "waiting_for_approval"):
            return data
        time.sleep(0.1)
    raise AssertionError(f"task {task_id} did not reach a terminal state: {data}")


def test_successful_task(engine):
    task = engine.submit_task("write then read clipboard", [
        {"id": "write", "type": "clipboard_write", "params": {"text": "KERNIQ_ORCH_TEST"}},
        {"id": "read", "type": "clipboard_read", "depends_on": ["write"],
         "verify": {"type": "clipboard_contains", "text": "KERNIQ_ORCH_TEST"}},
    ])
    data = _wait_terminal(engine, task.task_id)
    assert data["state"] == "completed", data
    assert all(r["success"] for r in data["results"])


def test_high_risk_action_denied_task(engine):
    # close_window is HIGH_RISK; in assisted mode the task must end in
    # waiting_for_approval, not completed.
    task = engine.submit_task("close a window", [
        {"type": "close_window", "params": {"title_contains": "___no_such___"}},
    ])
    data = _wait_terminal(engine, task.task_id)
    assert data["state"] == "waiting_for_approval", data


def test_failed_step_marks_task_failed(engine):
    task = engine.submit_task("read clipboard of a nonexistent window", [
        {"type": "focus_window", "params": {"title": "___no_such_window_xyz___"}},
    ])
    data = _wait_terminal(engine, task.task_id)
    assert data["state"] == "failed", data
    assert data["results"] and data["results"][0]["success"] is False


def test_fsm_table_complete():
    # Every state must have an entry; terminal states have no outgoing edges.
    for state in TaskState:
        assert state in _TRANSITIONS
    for terminal in (TaskState.COMPLETED, TaskState.FAILED,
                     TaskState.CANCELLED, TaskState.TIMED_OUT):
        assert _TRANSITIONS[terminal] == set()


def test_illegal_transition_rejected(engine):
    orch = engine.orchestrator
    from cie.orchestrator import Task

    task = Task(task_id="t-fsm", goal="g")
    with pytest.raises(CIEError):
        orch._transition(task, TaskState.COMPLETED)  # CREATED -> COMPLETED illegal


def test_task_list_and_get(engine):
    task = engine.submit_task("noop-ish", [
        {"type": "clipboard_read"},
    ])
    _wait_terminal(engine, task.task_id)
    assert engine.task_status(task.task_id)["task_id"] == task.task_id
    assert any(t["task_id"] == task.task_id for t in engine.task_list())


def test_dependency_order_enforced(engine):
    # read must not run before write when depends_on is declared.
    task = engine.submit_task("ordered clipboard", [
        {"id": "w", "type": "clipboard_write", "params": {"text": "ORDER_TEST"}},
        {"id": "r", "type": "clipboard_read", "depends_on": ["w"],
         "verify": {"type": "clipboard_contains", "text": "ORDER_TEST"}},
    ])
    data = _wait_terminal(engine, task.task_id)
    assert data["state"] == "completed", data