"""Audit log (spec part 10.2 / 8.4).

Append-only JSONL on disk plus an in-memory ring buffer for ``computer.get_audit_log``.
Every action crossing the security boundary is recorded, including denials and
emergency stops. The writer is thread-safe and never blocks the caller for long.
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Optional


class AuditLog:
    def __init__(self, state_dir: Optional[Path] = None, *, max_memory_entries: int = 500) -> None:
        self._lock = threading.Lock()
        self._memory: deque[dict[str, Any]] = deque(maxlen=max_memory_entries)
        self._path: Optional[Path] = None
        if state_dir is not None:
            try:
                Path(state_dir).mkdir(parents=True, exist_ok=True)
                self._path = Path(state_dir) / "cie_audit.jsonl"
            except OSError:
                self._path = None

    def record(
        self,
        event: str,
        *,
        session_id: str = "",
        action_id: str = "",
        action_type: str = "",
        risk: str = "",
        allowed: bool = True,
        detail: dict[str, Any] | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "ts": time.time(),
            "event": event,
            "session_id": session_id,
            "action_id": action_id,
            "action_type": action_type,
            "risk": risk,
            "allowed": allowed,
            "detail": detail or {},
        }
        with self._lock:
            self._memory.append(entry)
            if self._path is not None:
                try:
                    with open(self._path, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
                except OSError:
                    # Disk failure must not break execution; memory buffer keeps recent events.
                    pass

    def tail(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._memory)
        if limit <= 0:
            return []
        return items[-limit:]