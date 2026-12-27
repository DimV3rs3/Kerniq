"""Unit tests: session manager."""

import pytest

from cie.contracts import SessionState
from cie.session.manager import SessionManager, SessionNotFoundError


def test_create_and_get():
    mgr = SessionManager()
    s = mgr.create("agent", goal="test")
    assert mgr.get(s.session_id).state is SessionState.ACTIVE


def test_unknown_session():
    mgr = SessionManager()
    with pytest.raises(SessionNotFoundError):
        mgr.get("nope")


def test_state_transitions():
    mgr = SessionManager()
    s = mgr.create("agent")
    mgr.pause(s.session_id)
    assert mgr.get(s.session_id).state is SessionState.PAUSED
    mgr.resume(s.session_id)
    assert mgr.get(s.session_id).state is SessionState.ACTIVE
    mgr.close(s.session_id)
    assert mgr.get(s.session_id).state is SessionState.COMPLETED


def test_list_filters():
    mgr = SessionManager()
    mgr.create("agent")
    mgr.create("agent")
    assert len(mgr.list()) == 2
    assert len(mgr.list(SessionState.ACTIVE)) == 2