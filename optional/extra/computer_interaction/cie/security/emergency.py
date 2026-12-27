"""Emergency stop (spec part 10.3).

Highest-priority control. It does not depend on any LLM: when triggered it
sets a flag, fires registered input-release callbacks (keys, mouse buttons),
and every executor checks ``check()`` before each input primitive.
"""

from __future__ import annotations

import threading
from typing import Callable


class EmergencyController:
    def __init__(self) -> None:
        self._event = threading.Event()
        self._release_callbacks: list[Callable[[], None]] = []
        self._lock = threading.Lock()
        self._triggered_at: float | None = None

    @property
    def triggered(self) -> bool:
        return self._event.is_set()

    @property
    def triggered_at(self) -> float | None:
        return self._triggered_at

    def reset(self) -> None:
        """Clear the stop signal (explicit user action only)."""
        self._event.clear()
        self._triggered_at = None

    def trigger(self, reason: str = "") -> None:
        import time as _time

        self._event.set()
        self._triggered_at = _time.time()
        # Release held inputs first; release failures must not mask the stop.
        with self._lock:
            callbacks = list(self._release_callbacks)
        for cb in callbacks:
            try:
                cb()
            except Exception:
                pass

    def check(self) -> None:
        from ..errors import EmergencyStopError

        if self._event.is_set():
            raise EmergencyStopError("Emergency stop is active")

    def register_release_callback(self, cb: Callable[[], None]) -> None:
        with self._lock:
            self._release_callbacks.append(cb)