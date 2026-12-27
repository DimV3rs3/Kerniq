"""Unit tests: resource locks."""

import threading
import time

import pytest

from cie.errors import CIETimeoutError
from cie.session.locks import ResourceLockManager


def test_acquire_release():
    mgr = ResourceLockManager()
    with mgr.acquire("mouse"):
        assert mgr.held_resources() == ["mouse"]
    assert mgr.held_resources() == []


def test_timeout_on_contended_lock():
    mgr = ResourceLockManager()
    # Keep a reference: a temporary context manager would be garbage-collected
    # and its generator finalizer would release the lock (GeneratorExit -> finally).
    held = mgr.acquire("desktop")
    held.__enter__()
    try:
        with pytest.raises(CIETimeoutError):
            with mgr.acquire("desktop", timeout=0.2):
                pass
    finally:
        held.__exit__(None, None, None)


def test_sorted_order_prevents_deadlock():
    mgr = ResourceLockManager()
    errors: list[str] = []

    def worker(keys):
        try:
            with mgr.acquire(*keys, timeout=2.0):
                time.sleep(0.01)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))

    threads = [threading.Thread(target=worker, args=(("a", "b"),), daemon=True),
               threading.Thread(target=worker, args=(("b", "a"),), daemon=True)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert not errors
    assert mgr.held_resources() == []


def test_try_acquire_non_blocking():
    mgr = ResourceLockManager()
    assert mgr.try_acquire("keyboard")
    assert mgr.try_acquire("keyboard") is False


def test_release_all():
    mgr = ResourceLockManager()
    with mgr.acquire("clipboard"):
        pass
    assert mgr.held_resources() == []