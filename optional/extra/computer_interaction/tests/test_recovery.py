"""Unit tests: recovery decision policy."""

from cie.contracts import ActionSpec
from cie.planner import PlanStep
from cie.recovery.engine import RecoveryEngine
from cie.errors import EmergencyStopError, RiskBlockedError


def _step(**kwargs):
    kwargs.setdefault("action", ActionSpec(action_type="clipboard_read"))
    return PlanStep(step_id="s1", **kwargs)


def test_retry_within_budget():
    eng = RecoveryEngine()
    step = _step(max_retries=2)
    decision = eng.decide(step, 0, None)
    assert decision.retry


def test_retry_budget_exhausted():
    eng = RecoveryEngine()
    step = _step(max_retries=1)
    assert eng.decide(step, 1, None).retry is False


def test_non_idempotent_never_retried():
    eng = RecoveryEngine()
    step = _step(max_retries=5, idempotent=False)
    decision = eng.decide(step, 0, None)
    assert decision.retry is False
    assert "non-idempotent" in decision.reason


def test_emergency_stop_not_retried():
    eng = RecoveryEngine()
    step = _step(max_retries=5)
    assert eng.decide(step, 0, EmergencyStopError("stop")).retry is False


def test_risk_blocked_not_retried():
    eng = RecoveryEngine()
    step = _step(max_retries=5)
    assert eng.decide(step, 0, RiskBlockedError("blocked")).retry is False


def test_backoff_grows():
    eng = RecoveryEngine(default_backoff=0.1, max_backoff=2.0)
    assert eng.backoff(0) <= eng.backoff(1) <= eng.backoff(2)
    assert eng.backoff(10) <= 2.0