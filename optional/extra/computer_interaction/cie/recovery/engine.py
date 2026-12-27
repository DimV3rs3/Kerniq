"""Recovery subsystem (spec part 7.4).

Retry policy for plan steps. Non-idempotent steps are never auto-retried:
a repeated click on "send" would duplicate the message. Recovery either
retries a safe operation or aborts the task and reports to the initiator.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from ..errors import CIEError
from ..contracts import ActionResult
from ..planner import PlanStep


@dataclass
class RecoveryDecision:
    retry: bool
    reason: str
    attempt: int = 0


class RecoveryEngine:
    def __init__(self, *, default_backoff: float = 0.5, max_backoff: float = 5.0) -> None:
        self._default_backoff = default_backoff
        self._max_backoff = max_backoff

    def decide(self, step: PlanStep, attempt: int, error: Optional[BaseException]) -> RecoveryDecision:
        """Should a failed step be retried?"""
        if attempt >= step.max_retries:
            return RecoveryDecision(False, f"retry budget exhausted ({attempt}/{step.max_retries})", attempt)
        if not step.idempotent:
            return RecoveryDecision(False, "step is non-idempotent; auto-retry forbidden", attempt)
        if error is not None:
            code = getattr(error, "code", "")
            if code in ("EMERGENCY_STOP", "PERMISSION_DENIED", "RISK_BLOCKED", "APPROVAL_REQUIRED"):
                return RecoveryDecision(False, f"error code {code} is not retryable", attempt)
        return RecoveryDecision(True, "safe to retry", attempt)

    def backoff(self, attempt: int) -> float:
        return min(self._max_backoff, self._default_backoff * (2 ** attempt))

    async def run_step(self, engine, step: PlanStep, session_id: str = "") -> ActionResult:
        """Execute a step with its retry policy. Returns the final result."""
        from ..contracts import ActionSpec

        attempt = 0
        last: Optional[ActionResult] = None
        while True:
            result = await engine.execute(step.action, session_id)
            last = result
            if result.success:
                return result
            error = self._as_error(result)
            decision = self.decide(step, attempt, error)
            if not decision.retry:
                return result
            attempt += 1
            await asyncio.sleep(self.backoff(attempt - 1))

    @staticmethod
    def _as_error(result: ActionResult) -> Optional[BaseException]:
        if result.error is None:
            return None
        from ..errors import CIEError

        err = CIEError(result.error)
        return err