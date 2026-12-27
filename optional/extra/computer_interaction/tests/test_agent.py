"""Tests: CIE Agent (decomposition, parsing, explicit-action runs)."""

import json
import sys

import pytest

from cie.agent import CIEAgent, AgentError, MissingInformationError
from cie.models.base import ChatMessage, ChatResult
from cie.models.registry import CapabilityRegistry
from cie.models.router import ModelRouter


class EchoPlannerProvider:
    """Fake provider that returns a canned action plan."""

    provider_id = "fake"
    backend = "fake"

    def __init__(self, reply: str):
        self.reply = reply
        self.calls = 0

    def list_models(self):
        return ["fake-planner"]

    def chat(self, messages, *, model, tools=None, response_format=None,
             temperature=0.2, timeout=60.0, images=None):
        self.calls += 1
        return ChatResult(content=self.reply, finish_reason="stop", model_id=model)


def _agent_with_planner(reply):
    from cie.engine import CIEEngine

    eng = CIEEngine()
    provider = EchoPlannerProvider(reply)
    reg = CapabilityRegistry()
    reg.register(provider, "fake-planner")
    eng.model_router = ModelRouter(reg)
    agent = CIEAgent(eng)
    return eng, agent


def test_parse_actions_plain():
    actions = CIEAgent._parse_actions('[{"type": "clipboard_read"}]')
    assert actions == [{"type": "clipboard_read"}]


def test_parse_actions_markdown_fence():
    text = '```json\n[{"type": "clipboard_write", "params": {"text": "x"}}]\n```'
    actions = CIEAgent._parse_actions(text)
    assert actions[0]["type"] == "clipboard_write"


def test_parse_actions_invalid():
    with pytest.raises(AgentError):
        CIEAgent._parse_actions("not json at all")


def test_decompose_requires_planner():
    from cie.engine import CIEEngine

    eng = CIEEngine()
    eng.model_router = None
    agent = CIEAgent(eng)
    with pytest.raises(AgentError):
        agent.decompose("do something")


def test_decompose_with_fake_planner():
    reply = json.dumps([
        {"type": "clipboard_write", "params": {"text": "agent-test"}},
        {"type": "clipboard_read", "verify": {"type": "clipboard_contains", "text": "agent-test"}},
    ])
    eng, agent = _agent_with_planner(reply)
    actions = agent.decompose("write and read clipboard")
    assert len(actions) == 2
    assert actions[0]["type"] == "clipboard_write"


def test_decompose_empty_plan_raises_missing_info():
    eng, agent = _agent_with_planner("[]")
    with pytest.raises(MissingInformationError):
        agent.decompose("impossible goal")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only")
def test_agent_run_explicit_actions():
    from cie.engine import CIEEngine

    eng = CIEEngine()
    agent = CIEAgent(eng)
    report = agent.run(
        "clipboard roundtrip",
        actions=[
            {"id": "write", "type": "clipboard_write", "params": {"text": "AGENT_E2E"}},
            {"id": "read", "type": "clipboard_read", "depends_on": ["write"],
             "verify": {"type": "clipboard_contains", "text": "AGENT_E2E"}},
        ],
        timeout=60.0,
    ).to_dict()
    assert report["state"] == "completed", report
    assert all(r["success"] for r in report["results"])