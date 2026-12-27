"""Tests: verification engine against live system state."""

import sys

import pytest

pytest.importorskip("ctypes.wintypes", reason="Windows-only")

from cie.engine import CIEEngine  # noqa: E402
from cie.verification.engine import VerificationEngine, VerificationStatus  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    eng = CIEEngine()
    yield eng
    eng.shutdown()


@pytest.fixture(scope="module")
def verifier(engine):
    return VerificationEngine(engine)


def test_file_exists(verifier, tmp_path):
    f = tmp_path / "v.txt"
    f.write_text("hello", encoding="utf-8")
    res = verifier.verify({"type": "file_exists", "path": str(f)})
    assert res.status == VerificationStatus.PASSED
    res = verifier.verify({"type": "file_exists", "path": str(tmp_path / "nope.txt")})
    assert res.status == VerificationStatus.FAILED


def test_file_contains(verifier, tmp_path):
    f = tmp_path / "v.txt"
    f.write_text("hello world", encoding="utf-8")
    assert verifier.verify({"type": "file_contains", "path": str(f), "text": "world"}).status == VerificationStatus.PASSED
    assert verifier.verify({"type": "file_contains", "path": str(f), "text": "nope"}).status == VerificationStatus.FAILED


def test_process_running(verifier):
    import os
    res = verifier.verify({"type": "process_running", "name": "python"})
    assert res.status == VerificationStatus.PASSED
    res = verifier.verify({"type": "process_running", "name": "___no_such_process_xyz___"})
    assert res.status == VerificationStatus.FAILED


def test_window_absent(verifier):
    res = verifier.verify({"type": "window_absent", "title_contains": "___no_such_window_xyz___"})
    assert res.status == VerificationStatus.PASSED


def test_empty_criteria_not_available(verifier):
    res = verifier.verify({})
    assert res.status == VerificationStatus.NOT_AVAILABLE


def test_unknown_type_not_available(verifier):
    res = verifier.verify({"type": "quantum_state"})
    assert res.status == VerificationStatus.NOT_AVAILABLE