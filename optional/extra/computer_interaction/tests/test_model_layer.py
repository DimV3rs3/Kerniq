"""Tests: model layer (registry, router, OpenAI-compatible provider).

Unit tests use a fake provider (no network). The live test is gated by
CIE_LLM_TESTS=1 and uses LM_API_TOKEN; it exercises the real LM Studio
backend with a small model.
"""

import os

import pytest

from cie.models.base import ChatMessage, ModelError
from cie.models.registry import CapabilityRegistry
from cie.models.router import ModelRouter, RoutingError, DEFAULT_TASK_TYPES


class FakeProvider:
    provider_id = "fake"
    backend = "fake"

    def __init__(self, *, fail_times: int = 0, tool_calls: bool = False,
                 images_ok: bool = False):
        self.calls = 0
        self.fail_times = fail_times
        self.tool_calls = tool_calls
        self.images_ok = images_ok
        self.seen_images = None

    def list_models(self):
        return ["fake-model"]

    def chat(self, messages, *, model, tools=None, response_format=None,
             temperature=0.2, timeout=60.0, images=None):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ModelError("backend down")
        self.seen_images = images
        from cie.models.base import ChatResult

        if tools and self.tool_calls:
            return ChatResult(content="", tool_calls=[
                {"id": "1", "name": "fake_tool", "arguments": "{}"}
            ], finish_reason="tool_calls", model_id=model)
        content = "ok"
        if response_format and response_format.get("type") == "json_object":
            content = '{"ok": true}'
        return ChatResult(content=content, finish_reason="stop", model_id=model)


def _registry_with(provider, model_id="fake-model", **reg_kwargs):
    reg = CapabilityRegistry()
    reg.register(provider, model_id, **reg_kwargs)
    return reg


def test_registry_register_and_summary():
    reg = _registry_with(FakeProvider())
    summary = reg.summary()
    assert len(summary) == 1
    assert summary[0]["model_id"] == "fake-model"


def test_probe_text_updates_capabilities():
    provider = FakeProvider()
    reg = _registry_with(provider)
    caps = reg.probe("fake", "fake-model")
    assert caps.text_input is True
    assert caps.runtime_status == "loaded"


def test_probe_text_failure_marks_error():
    provider = FakeProvider(fail_times=100)
    reg = _registry_with(provider)
    caps = reg.probe("fake", "fake-model")
    assert caps.text_input is False
    assert caps.runtime_status == "error"
    assert caps.probe_error


def test_probe_tools_detection():
    provider = FakeProvider(tool_calls=True)
    reg = _registry_with(provider)
    caps = reg.probe("fake", "fake-model", test_tools=True)
    assert caps.tool_calling is True


def test_probe_structured_detection():
    provider = FakeProvider()
    reg = _registry_with(provider)
    caps = reg.probe("fake", "fake-model", test_structured=True)
    assert caps.structured_output is True


def test_router_selects_capable_model():
    provider = FakeProvider()
    reg = _registry_with(provider)
    reg.probe("fake", "fake-model")
    router = ModelRouter(reg)
    selected = router.select("simple")
    assert selected is not None
    assert selected.capabilities.model_id == "fake-model"


def test_router_no_candidates_for_vision():
    provider = FakeProvider()  # image_input=False by default
    reg = _registry_with(provider)
    router = ModelRouter(reg)
    assert router.select("vision") is None
    with pytest.raises(RoutingError):
        router.complete("vision", [ChatMessage(role="user", content="hi")])


def test_router_fallback_between_models():
    # High-priority model is down; the router must fall back to the backup.
    bad = FakeProvider(fail_times=100)
    good = FakeProvider()
    reg = CapabilityRegistry()
    reg.register(bad, "bad-model", priority=10)
    reg.register(good, "good-model", priority=1)
    router = ModelRouter(reg)
    result = router.complete("simple", [ChatMessage(role="user", content="ping")])
    assert result.content == "ok"
    assert bad.calls >= 1 and good.calls == 1


def test_router_single_failure_raises():
    provider = FakeProvider(fail_times=100)
    reg = _registry_with(provider)
    router = ModelRouter(reg)
    with pytest.raises(RoutingError):
        router.complete("simple", [ChatMessage(role="user", content="ping")])


def test_router_unknown_task_type():
    router = ModelRouter(CapabilityRegistry())
    with pytest.raises(RoutingError):
        router.candidates("nonexistent")


@pytest.mark.skipif(os.environ.get("CIE_LLM_TESTS") != "1",
                    reason="set CIE_LLM_TESTS=1 and LM_API_TOKEN for live LLM tests")
def test_live_lm_studio():
    from cie.models.providers.openai_compat import OpenAICompatibleProvider

    provider = OpenAICompatibleProvider()
    models = provider.list_models()
    assert models, "no models visible on the LM Studio server"
    # Pick the smallest available model to limit VRAM pressure.
    preferred = ["liquid/lfm2.5-1.2b", "mistralai/ministral-3-3b",
                 "nvidia/nemotron-3-nano-4b", "ibm/granite-4-h-tiny"]
    model_id = next((m for m in preferred if m in models), models[0])

    reg = CapabilityRegistry()
    reg.register(provider, model_id, tags=["reasoner"])
    caps = reg.probe("openai_compat", model_id, timeout=120.0)
    assert caps.text_input is True, caps.probe_error

    router = ModelRouter(reg)
    result = router.complete("simple", [
        ChatMessage(role="user", content="Reply with exactly one word: pong"),
    ], timeout=120.0)
    assert result.content.strip(), "empty completion"
    provider.close()