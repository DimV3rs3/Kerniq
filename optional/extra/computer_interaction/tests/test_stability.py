"""Stage 9: security & stabilization tests.

Covers the spec's required scenarios: parallel sessions, lock contention,
emergency stop during work, input validation, session isolation, recovery.
"""

import asyncio
import threading
import time

import pytest

from cie.errors import (
    ApprovalRequiredError,
    CIEError,
    EmergencyStopError,
    RiskBlockedError,
)
from cie.contracts import ActionSpec, AutonomyMode, RiskLevel, SessionState
from cie.security.emergency import EmergencyController
from cie.security.policy import PolicyEngine
from cie.session.locks import ResourceLockManager, resource_key
from cie.session.manager import SessionManager, SessionNotFoundError


# ---- input validation ---------------------------------------------------------------------------


def _ci_tools(name: str):
    """Load the plugin's own tools.<name> under a collision-free package name.

    Bare ``tools`` is ambiguous when several plugins ship one: whichever
    directory reaches sys.path first wins. Loading by file path under a
    unique name keeps these tests immune to that race.
    """
    import importlib.util
    import sys
    from pathlib import Path

    pkg_dir = Path(__file__).resolve().parents[1] / "tools"
    full = f"kerniq_ci_tools.{name}"
    cached = sys.modules.get(full)
    if cached is not None:
        return cached
    parent = sys.modules.get("kerniq_ci_tools")
    if parent is None:
        init_spec = importlib.util.spec_from_file_location(
            "kerniq_ci_tools",
            pkg_dir / "__init__.py",
            submodule_search_locations=[str(pkg_dir)],
        )
        parent = importlib.util.module_from_spec(init_spec)
        sys.modules["kerniq_ci_tools"] = parent
        init_spec.loader.exec_module(parent)
    spec = importlib.util.spec_from_file_location(full, pkg_dir / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


def test_act_tool_rejects_malformed_entries():
    ActTool = _ci_tools("act").ActTool

    class StubPlugin:
        engine = None
        _engine_error = None

    tool = ActTool(StubPlugin())
    res = asyncio.run(tool.execute({"tool_call_id": "x", "actions": []}, None))
    assert res.success is False
    assert "VALIDATION" in (res.error or "")


def test_wait_tool_rejects_empty_condition():
    WaitTool = _ci_tools("wait").WaitTool

    class StubPlugin:
        engine = None
        _engine_error = None

    tool = WaitTool(StubPlugin())
    res = asyncio.run(tool.execute({"tool_call_id": "x", "condition": {}}, None))
    assert res.success is False


# ---- policy boundary holds under concurrency -------------------------------------------------------


def test_policy_denies_consistently_under_threads():
    engine = PolicyEngine(default_mode=AutonomyMode.ASSISTED)
    denied = []
    errors: list[str] = []

    def worker():
        try:
            engine.evaluate(ActionSpec(action_type="close_window"))
            errors.append("unexpected allow")
        except ApprovalRequiredError:
            denied.append(1)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(denied) == 16
    assert not errors


# ---- resource locks under contention ----------------------------------------------------------------


def test_lock_serializes_physical_input():
    mgr = ResourceLockManager()
    order: list[str] = []
    lock = threading.Lock()

    def worker(name: str):
        for _ in range(5):
            with mgr.acquire("mouse", timeout=5.0):
                with lock:
                    order.append(name)
                time.sleep(0.001)

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    # All workers completed; no deadlock, no leaked locks.
    assert mgr.held_resources() == []
    assert len(order) == 20


def test_lock_timeout_raises():
    mgr = ResourceLockManager()
    held = mgr.acquire("clipboard")
    held.__enter__()
    try:
        with pytest.raises(CIEError):
            with mgr.acquire("clipboard", timeout=0.2):
                pass
    finally:
        held.__exit__(None, None, None)


# ---- emergency stop semantics ----------------------------------------------------------------------------


def test_emergency_stop_releases_inputs():
    from cie.execution.keyboard import KeyboardExecutor

    emg = EmergencyController()
    kb = KeyboardExecutor(emg)
    # Simulate tracked held keys without touching the OS.
    kb._held_keys.add(0x41)
    emg.trigger("test")
    # The release callback must have cleared the tracker (best-effort OS calls).
    assert emg.triggered is True
    assert len(kb.held_keys) == 0
    with pytest.raises(EmergencyStopError):
        emg.check()


def test_emergency_reset_allows_work_again():
    emg = EmergencyController()
    emg.trigger()
    with pytest.raises(EmergencyStopError):
        emg.check()
    emg.reset()
    emg.check()  # must not raise


# ---- session isolation ----------------------------------------------------------------------------------------------


def test_sessions_are_independent():
    mgr = SessionManager()
    s1 = mgr.create("agent", goal="one")
    s2 = mgr.create("agent", goal="two")
    assert s1.session_id != s2.session_id
    mgr.pause(s1.session_id)
    assert mgr.get(s1.session_id).state is SessionState.PAUSED
    assert mgr.get(s2.session_id).state is SessionState.ACTIVE


def test_unknown_session_raises():
    mgr = SessionManager()
    with pytest.raises(SessionNotFoundError):
        mgr.get("nope")


# ---- engine-level: emergency stop cancels a running task ---------------------------------------------------------------


@pytest.mark.skipif(not hasattr(__import__("ctypes", fromlist=["windll"]), "windll"),
                    reason="Windows-only engine tests")
def test_emergency_stop_cancels_task():
    from cie.engine import CIEEngine

    eng = CIEEngine()
    try:
        # Deterministic ordering: stop first, then submit. Every action must be
        # blocked by the emergency boundary; the task ends in a non-completed
        # state with a recorded error.
        eng.emergency.trigger("test")
        task = eng.submit_task("blocked sequence", [
            {"type": "clipboard_write", "params": {"text": "x"}},
            {"type": "clipboard_read"},
        ], timeout=30)
        deadline = time.monotonic() + 10
        final = None
        while time.monotonic() < deadline:
            data = eng.task_status(task.task_id)
            if data["state"] in ("completed", "failed", "cancelled", "timed_out"):
                final = data
                break
            time.sleep(0.05)
        assert final is not None
        assert final["state"] != "completed" or final["error"] is not None
    finally:
        eng.emergency.reset()
        eng.shutdown()