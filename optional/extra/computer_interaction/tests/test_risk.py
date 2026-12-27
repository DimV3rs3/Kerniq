"""Unit tests: risk classification."""

import pytest

from cie.security.risk import classify, register
from cie.contracts import RiskLevel


def test_read_only_actions():
    assert classify("get_state") is RiskLevel.READ_ONLY
    assert classify("capture") is RiskLevel.READ_ONLY


def test_high_risk_actions():
    assert classify("close_window") is RiskLevel.HIGH
    assert classify("terminate_process") is RiskLevel.HIGH


def test_critical_actions():
    assert classify("credentials") is RiskLevel.CRITICAL


def test_unknown_action_fails_closed():
    assert classify("totally_unknown_action") is RiskLevel.HIGH


def test_register_extends_table():
    register("custom_action", RiskLevel.MEDIUM)
    assert classify("custom_action") is RiskLevel.MEDIUM