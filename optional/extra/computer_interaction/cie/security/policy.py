"""Policy engine and approval flow (spec parts 10.1, 10.2).

Modes:
- OBSERVER:    only READ_ONLY actions may execute.
- ASSISTED:    READ/LOW/MEDIUM execute freely; HIGH/CRITICAL need approval.
- AUTONOMOUS:  HIGH executes with audit; CRITICAL always needs approval.

The engine never raises privileges on its own. Mode changes come from the
user/settings only.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from ..errors import ApprovalRequiredError, RiskBlockedError
from ..contracts import ActionSpec, AutonomyMode, RiskLevel
from .risk import classify


@dataclass
class ApprovalRequest:
    request_id: str
    session_id: str
    action_type: str
    risk: str
    params: dict[str, Any]
    created_at: float = field(default_factory=time.time)
    resolved: Optional[bool] = None  # None = pending


@dataclass
class PolicyDecision:
    allowed: bool
    requires_approval: bool = False
    reason: str = ""
    approval_request_id: str = ""


class PolicyEngine:
    def __init__(self, *, default_mode: AutonomyMode = AutonomyMode.ASSISTED) -> None:
        self._mode = default_mode
        self._lock = threading.RLock()
        self._approvals: dict[str, ApprovalRequest] = {}
        self._approval_events: dict[str, threading.Event] = {}

    # ---- mode ----------------------------------------------------------

    @property
    def mode(self) -> AutonomyMode:
        with self._lock:
            return self._mode

    def set_mode(self, mode: AutonomyMode) -> None:
        with self._lock:
            self._mode = mode

    # ---- evaluation ----------------------------------------------------

    def evaluate(self, action: ActionSpec) -> PolicyDecision:
        risk = action.risk if action.risk is not None else classify(action.action_type)
        action.risk = risk  # engine pins the classification

        mode = self.mode
        if risk is RiskLevel.READ_ONLY:
            return PolicyDecision(allowed=True, reason="read-only")
        if mode is AutonomyMode.OBSERVER:
            raise RiskBlockedError(
                f"Observer mode allows only read-only actions; '{action.action_type}' is {risk.value}"
            )
        if mode is AutonomyMode.AUTONOMOUS:
            if risk is RiskLevel.CRITICAL:
                return self._request_approval(action, risk)
            return PolicyDecision(allowed=True, reason=f"autonomous mode permits {risk.value}")
        # ASSISTED
        if risk in (RiskLevel.HIGH, RiskLevel.CRITICAL):
            return self._request_approval(action, risk)
        return PolicyDecision(allowed=True, reason=f"assisted mode permits {risk.value}")

    def _request_approval(self, action: ActionSpec, risk: RiskLevel) -> PolicyDecision:
        request_id = f"appr-{action.action_id}"
        req = ApprovalRequest(
            request_id=request_id,
            session_id=action.session_id,
            action_type=action.action_type,
            risk=risk.value,
            params=dict(action.params),
        )
        with self._lock:
            self._approvals[request_id] = req
            self._approval_events[request_id] = threading.Event()
        raise ApprovalRequiredError(
            f"Action '{action.action_type}' is {risk.value} and requires approval",
            approval_request_id=request_id,
        )

    # ---- approval resolution ---------------------------------------------

    def resolve_approval(self, request_id: str, approve: bool) -> ApprovalRequest:
        with self._lock:
            req = self._approvals.get(request_id)
            if req is None or req.resolved is not None:
                raise KeyError(f"Unknown or resolved approval request: {request_id}")
            req.resolved = approve
            self._approval_events[request_id].set()
            return req

    def pending_approvals(self) -> list[ApprovalRequest]:
        with self._lock:
            return [r for r in self._approvals.values() if r.resolved is None]

    def wait_for_approval(self, request_id: str, timeout: float) -> bool:
        """Block until the user resolves the approval. Returns the decision."""
        with self._lock:
            event = self._approval_events.get(request_id)
        if event is None:
            return False
        signalled = event.wait(timeout=timeout)
        if not signalled:
            return False
        with self._lock:
            req = self._approvals.get(request_id)
            return bool(req and req.resolved)