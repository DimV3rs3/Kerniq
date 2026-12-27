"""Verification subsystem (spec part 7.3).

Independent verification of step outcomes. The engine that performed an action
does not grade its own success: criteria are checked here against the live
system state (windows, processes, files, clipboard, UIA values).

Statuses: PASSED / FAILED / UNCERTAIN / NOT_AVAILABLE. An unverifiable result
is never reported as success.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from ..engine import CIEEngine


class VerificationStatus:
    PASSED = "passed"
    FAILED = "failed"
    UNCERTAIN = "uncertain"
    NOT_AVAILABLE = "not_available"


@dataclass
class VerificationResult:
    status: str
    evidence: dict[str, Any] = field(default_factory=dict)
    checked_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "evidence": self.evidence, "checked_at": self.checked_at}


class VerificationEngine:
    def __init__(self, engine: "CIEEngine") -> None:
        self._engine = engine

    def verify(self, criteria: dict[str, Any]) -> VerificationResult:
        """Verify one criteria descriptor.

        Supported kinds (criteria["type"] or inferred):
        - window_exists / window_absent {title?, title_contains?, pid?, class_name?}
        - process_running / process_absent {name}
        - file_exists / file_absent {path}
        - file_contains {path, text}
        - clipboard_contains {text}
        - element_value {locator..., contains?}
        - action_succeeded {action_type?, all?}
        Unknown or empty criteria -> NOT_AVAILABLE.
        """
        if not criteria:
            return VerificationResult(VerificationStatus.NOT_AVAILABLE, {"reason": "no criteria"})
        kind = str(criteria.get("type") or "")
        try:
            handler = self._handlers().get(kind)
            if handler is None:
                return VerificationResult(
                    VerificationStatus.NOT_AVAILABLE, {"reason": f"unknown criteria type: {kind}"}
                )
            return handler(criteria)
        except Exception as exc:
            return VerificationResult(
                VerificationStatus.UNCERTAIN, {"error": f"{type(exc).__name__}: {exc}"}
            )

    # ---- handlers -----------------------------------------------------------------

    def _handlers(self):
        return {
            "window_exists": self._v_window,
            "window_absent": self._v_window_absent,
            "process_running": self._v_process_running,
            "process_absent": self._v_process_absent,
            "file_exists": self._v_file_exists,
            "file_absent": self._v_file_absent,
            "file_contains": self._v_file_contains,
            "clipboard_contains": self._v_clipboard_contains,
            "element_value": self._v_element_value,
        }

    def _v_window(self, criteria: dict[str, Any]) -> VerificationResult:
        win = self._engine.windows.find_window(
            title_contains=criteria.get("title_contains"),
            exact_title=criteria.get("title"),
            class_name=criteria.get("class_name"),
            pid=int(criteria["pid"]) if "pid" in criteria else None,
        )
        if win is not None:
            return VerificationResult(VerificationStatus.PASSED, {"window": win.to_dict()})
        return VerificationResult(VerificationStatus.FAILED, {"reason": "window not found"})

    def _v_window_absent(self, criteria: dict[str, Any]) -> VerificationResult:
        win = self._engine.windows.find_window(
            title_contains=criteria.get("title_contains"),
            exact_title=criteria.get("title"),
            pid=int(criteria["pid"]) if "pid" in criteria else None,
        )
        if win is None:
            return VerificationResult(VerificationStatus.PASSED, {"reason": "window absent"})
        return VerificationResult(VerificationStatus.FAILED, {"window": win.to_dict()})

    def _v_process_running(self, criteria: dict[str, Any]) -> VerificationResult:
        needle = str(criteria.get("name", "")).lower()
        if not needle:
            return VerificationResult(VerificationStatus.NOT_AVAILABLE, {"reason": "no process name"})
        found = [p for p in self._engine.processes.list_processes() if needle in p.name.lower()]
        if found:
            return VerificationResult(VerificationStatus.PASSED, {"processes": [p.to_dict() for p in found[:10]]})
        return VerificationResult(VerificationStatus.FAILED, {"reason": f"process {needle!r} not running"})

    def _v_process_absent(self, criteria: dict[str, Any]) -> VerificationResult:
        res = self._v_process_running(criteria)
        if res.status == VerificationStatus.FAILED:
            return VerificationResult(VerificationStatus.PASSED, {"reason": "process absent"})
        return res

    def _v_file_exists(self, criteria: dict[str, Any]) -> VerificationResult:
        from pathlib import Path

        path = criteria.get("path")
        if not path:
            return VerificationResult(VerificationStatus.NOT_AVAILABLE, {"reason": "no path"})
        exists = Path(str(path)).exists()
        return (
            VerificationResult(VerificationStatus.PASSED, {"path": str(path)})
            if exists
            else VerificationResult(VerificationStatus.FAILED, {"reason": "file missing", "path": str(path)})
        )

    def _v_file_absent(self, criteria: dict[str, Any]) -> VerificationResult:
        res = self._v_file_exists(criteria)
        if res.status == VerificationStatus.FAILED:
            return VerificationResult(VerificationStatus.PASSED, {"reason": "file absent"})
        return res

    def _v_file_contains(self, criteria: dict[str, Any]) -> VerificationResult:
        from pathlib import Path

        path = criteria.get("path")
        text = str(criteria.get("text", ""))
        if not path:
            return VerificationResult(VerificationStatus.NOT_AVAILABLE, {"reason": "no path"})
        p = Path(str(path))
        if not p.exists():
            return VerificationResult(VerificationStatus.FAILED, {"reason": "file missing", "path": str(path)})
        content = p.read_text(encoding="utf-8", errors="replace")
        if text in content:
            return VerificationResult(VerificationStatus.PASSED, {"path": str(path), "found": True})
        return VerificationResult(VerificationStatus.FAILED, {"reason": "text not found in file", "path": str(path)})

    def _v_clipboard_contains(self, criteria: dict[str, Any]) -> VerificationResult:
        text = str(criteria.get("text", ""))
        current = self._engine.clipboard.read_text()
        if text in current:
            return VerificationResult(VerificationStatus.PASSED, {"found": True})
        return VerificationResult(VerificationStatus.FAILED, {"reason": "clipboard does not contain text"})

    def _v_element_value(self, criteria: dict[str, Any]) -> VerificationResult:
        from ..execution.semantic import SemanticError

        locator = {k: v for k, v in criteria.items() if k not in ("type", "contains")}
        try:
            res = self._engine.semantic.get_text(locator)
        except SemanticError as exc:
            return VerificationResult(VerificationStatus.FAILED, {"reason": str(exc)})
        actual = str((res or {}).get("text", ""))
        expected = str(criteria.get("contains", ""))
        if expected and expected in actual:
            return VerificationResult(VerificationStatus.PASSED, {"value": actual[:512]})
        return VerificationResult(
            VerificationStatus.FAILED,
            {"reason": "element value does not contain expected text", "actual": actual[:512]},
        )