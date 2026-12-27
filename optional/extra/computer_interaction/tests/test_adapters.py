"""Tests: application adapters (stage 11)."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

from cie.adapters import AdapterRegistry, default_registry
from cie.adapters.base import (
    AdapterError,
    AdapterMethod,
    AdapterMethodNotFound,
    AdapterUnavailable,
    ApplicationAdapter,
)
from cie.contracts import ActionSpec, AutonomyMode, RiskLevel


class StubAdapter(ApplicationAdapter):
    name = "stub"
    description = "test stub"
    methods = (
        AdapterMethod("echo", "echo params back", {}, RiskLevel.READ_ONLY),
        AdapterMethod("fail", "always raises", {}, RiskLevel.LOW),
    )

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self._available = True

    def available(self) -> bool:
        return self._available

    def invoke(self, method: str, params: dict):
        self.calls.append((method, params))
        if method == "echo":
            return {"echo": params}
        if method == "fail":
            raise AdapterError("stub failure", code="STUB_FAIL")
        raise AdapterMethodNotFound(f"no method {method}")


def test_registry_register_list_get():
    reg = AdapterRegistry()
    stub = StubAdapter()
    reg.register(stub)
    listed = reg.list()
    assert len(listed) == 1
    assert listed[0]["name"] == "stub"
    assert reg.get("stub") is stub
    assert reg.invoke("stub", "echo", {"a": 1}) == {"echo": {"a": 1}}


def test_registry_unknown_adapter():
    reg = AdapterRegistry()
    with pytest.raises(AdapterError):
        reg.get("nope")


def test_registry_unregister():
    reg = AdapterRegistry()
    reg.register(StubAdapter())
    reg.unregister("stub")
    assert reg.list() == []


def test_adapter_method_not_found():
    reg = AdapterRegistry()
    reg.register(StubAdapter())
    with pytest.raises(AdapterMethodNotFound):
        reg.invoke("stub", "no_such_method", {})


def test_adapter_unavailable_propagates():
    reg = AdapterRegistry()
    stub = StubAdapter()
    stub._available = False
    reg.register(stub)
    # detect() must not raise even when the adapter is unavailable
    assert reg.list()[0]["available"] is False


def test_default_registry_contents():
    reg = default_registry()
    names = {a["name"] for a in reg.list()}
    assert names == {"notepad", "blender"}


def test_notepad_adapter_available_on_windows():
    reg = default_registry()
    notepad = reg.get("notepad")
    if sys.platform == "win32":
        assert notepad.detect() is True
    # detect() never raises on any platform
    assert isinstance(notepad.detect(), bool)


def test_blender_adapter_graceful_when_missing(monkeypatch):
    monkeypatch.delenv("CIE_BLENDER_EXECUTABLE", raising=False)
    reg = default_registry()
    blender = reg.get("blender")
    if blender.detect():
        pytest.skip("blender is installed; graceful path not applicable")
    with pytest.raises(AdapterUnavailable):
        blender.invoke("version", {})


def test_blender_adapter_stub_executable(monkeypatch, tmp_path):
    # A stub "blender" that prints a version line and accepts --python-expr.
    stub = tmp_path / "blender_stub.bat"
    stub.write_text(
        "@echo off\r\n"
        "echo Blender 4.2.0 stub\r\n"
        "if \"%2\"==\"--python-expr\" echo STUB_EXPR_OK\r\n"
        "exit /b 0\r\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CIE_BLENDER_EXECUTABLE", str(stub))
    reg = default_registry()
    blender = reg.get("blender")
    assert blender.detect() is True
    result = blender.invoke("version", {})
    assert "Blender" in result["version"]


@pytest.mark.asyncio
async def test_adapter_action_through_engine():
    """Adapter methods run through the engine pipeline (risk + audit)."""
    from cie.engine import CIEEngine

    eng = CIEEngine()
    try:
        stub = StubAdapter()
        eng.adapters.register(stub)
        eng._register_adapter_actions()
        result = await eng.execute(
            ActionSpec(action_type="adapter.stub.echo", params={"x": 1}), ""
        )
        assert result.success is True
        assert result.output == {"echo": {"x": 1}}
        assert stub.calls == [("echo", {"x": 1})]
    finally:
        eng.shutdown()


@pytest.mark.asyncio
async def test_adapter_action_unknown_method_is_high_risk():
    """Unknown adapter action types fail closed to HIGH_RISK (policy)."""
    from cie.engine import CIEEngine
    from cie.errors import ApprovalRequiredError

    eng = CIEEngine()
    eng.policy.set_mode(AutonomyMode.ASSISTED)
    try:
        # adapter.nonexistent.method is not in the risk table -> HIGH_RISK -> approval
        with pytest.raises(ApprovalRequiredError):
            eng.policy.evaluate(ActionSpec(action_type="adapter.nonexistent.method"))
    finally:
        eng.shutdown()