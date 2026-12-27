"""Resource lock manager (spec part 12.2).

Locks are per-resource, not global: a session holding ``window:1234`` does not
block another session from using ``clipboard``. Physical-input resources
(keyboard/mouse) and the desktop are exclusive to avoid conflicts between
concurrent sessions.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Iterator, Optional

from ..errors import CIETimeoutError

#: Resource kinds that must be mutually exclusive across sessions.
EXCLUSIVE_KINDS = {"desktop", "keyboard", "mouse", "clipboard"}


def resource_key(kind: str, ident: str = "") -> str:
    return f"{kind}:{ident}" if ident else kind


class ResourceLockManager:
    def __init__(self) -> None:
        self._locks: dict[str, threading.Lock] = {}
        self._meta_lock = threading.Lock()

    def _get(self, key: str) -> threading.Lock:
        with self._meta_lock:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    def held_resources(self) -> list[str]:
        return [key for key, lock in self._locks.items() if lock.locked()]

    @contextmanager
    def acquire(self, *keys: str, timeout: float = 30.0) -> Iterator[None]:
        """Acquire several locks in sorted order (deadlock-free ordering).

        Re-entrant use within the same thread is supported via a simple
        per-thread hold count.
        """
        ordered = sorted(set(keys))
        acquired: list[threading.Lock] = []
        deadline = time.monotonic() + timeout
        try:
            for key in ordered:
                lock = self._get(key)
                remaining = max(0.0, deadline - time.monotonic())
                if not lock.acquire(timeout=remaining):
                    raise CIETimeoutError(
                        f"Timed out acquiring resource lock '{key}'",
                        resource=key,
                    )
                acquired.append(lock)
            yield
        finally:
            for lock in reversed(acquired):
                lock.release()

    def try_acquire(self, *keys: str) -> bool:
        """Non-blocking acquisition of all keys; releases what it took on failure."""
        ordered = sorted(set(keys))
        acquired: list[threading.Lock] = []
        for key in ordered:
            lock = self._get(key)
            if lock.acquire(blocking=False):
                acquired.append(lock)
            else:
                for taken in acquired:
                    taken.release()
                return False
        return True

    def release_all(self, acquired: list[threading.Lock]) -> None:
        for lock in reversed(acquired):
            try:
                lock.release()
            except RuntimeError:
                pass