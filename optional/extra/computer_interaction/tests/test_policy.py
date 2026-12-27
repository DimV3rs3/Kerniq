"""Unit tests: policy engine modes and approval flow."""

import pytest

from cie.errors import ApprovalRequiredError, RiskBlockedError
from cie.contracts import ActionSpec, AutonomyMode, RiskLevel
from cie.security.policy import PolicyEngine


def _action(action_type: str, risk: RiskLevel | None = None) -> ActionSpec:
    return ActionSpec(action_type=action_type)


def test_observer_allows_read_only():
    engine = PolicyEngine(default_mode=AutonomyMode.OBSERVER)
    decision = engine.evaluate(_action("get_state"))
    assert decision.allowed


def test_observer_blocks_low_risk():
    engine = PolicyEngine(default_mode=AutonomyMode.OBSERVER)
    with pytest.raises(RiskBlockedError):
        engine.evaluate(_action("mouse_move"))


def test_assisted_allows_low_medium():
    engine = PolicyEngine(default_mode=AutonomyMode.ASSISTED)
    assert engine.evaluate(_action("mouse_move")).allowed
    assert engine.evaluate(_action("run_command")).allowed


def test_assisted_requires_approval_for_high():
    engine = PolicyEngine(default_mode=AutonomyMode.ASSISTED)
    with pytest.raises(ApprovalRequiredError) as exc_info:
        engine.evaluate(_action("close_window"))
    request_id = exc_info.value.details["approval_request_id"]
    assert request_id
    pending = engine.pending_approvals()
    assert len(pending) == 1
    assert engine.resolve_approval(request_id, approve=True).resolved is True
    assert engine.pending_approvals() == []


def test_autonomous_allows_high_blocks_critical():
    engine = PolicyEngine(default_mode=AutonomyMode.AUTONOMOUS)
    assert engine.evaluate(_action("close_window")).allowed
    with pytest.raises(ApprovalRequiredError):
        engine.evaluate(_action("credentials"))


def test_engine_pins_risk_on_action():
    engine = PolicyEngine(default_mode=AutonomyMode.AUTONOMOUS)
    action = _action("close_window")
    assert action.risk is None
    engine.evaluate(action)
    assert action.risk is RiskLevel.HIGH