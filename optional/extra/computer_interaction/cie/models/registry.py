"""Capability registry (spec part 6.3).

Records what a model/backend ACTUALLY supports, verified by probes — not by
model-card claims. A model may architecturally support video while the serving
backend does not accept it; the registry then reports video_input=False for
that connection.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .base import ChatMessage, ChatResult, ModelCapabilities, ModelProvider


@dataclass
class RegisteredModel:
    capabilities: ModelCapabilities
    provider: ModelProvider
    probed: bool = False
    priority: int = 0  # higher = preferred for its task types
    tags: list[str] = field(default_factory=list)


class CapabilityRegistry:
    def __init__(self) -> None:
        self._models: dict[str, RegisteredModel] = {}  # key: provider_id/model_id
        self._lock = threading.RLock()

    # ---- registration ----------------------------------------------------------------

    def register(self, provider: ModelProvider, model_id: str, *,
                 capabilities: Optional[ModelCapabilities] = None,
                 priority: int = 0, tags: Optional[list[str]] = None) -> RegisteredModel:
        caps = capabilities or ModelCapabilities(
            provider_id=provider.provider_id, model_id=model_id,
            backend=getattr(provider, "backend", "unknown"),
        )
        caps.provider_id = provider.provider_id
        caps.model_id = model_id
        entry = RegisteredModel(capabilities=caps, provider=provider,
                                priority=priority, tags=list(tags or []))
        key = f"{provider.provider_id}/{model_id}"
        with self._lock:
            self._models[key] = entry
        return entry

    def unregister(self, provider_id: str, model_id: str) -> None:
        with self._lock:
            self._models.pop(f"{provider_id}/{model_id}", None)

    def get(self, provider_id: str, model_id: str) -> Optional[RegisteredModel]:
        with self._lock:
            return self._models.get(f"{provider_id}/{model_id}")

    def all(self) -> list[RegisteredModel]:
        with self._lock:
            return list(self._models.values())

    def summary(self) -> list[dict[str, Any]]:
        return [m.capabilities.to_dict() for m in self.all()]

    # ---- probing ------------------------------------------------------------------------

    def probe(self, provider_id: str, model_id: str, *,
              test_image: Optional[bytes] = None,
              test_tools: bool = False,
              test_structured: bool = False,
              timeout: float = 60.0) -> ModelCapabilities:
        """Run real capability probes against the backend and record the results.

        Probe results override claims: if the backend rejects images, the
        registry stores image_input=False regardless of the model card.
        """
        entry = self.get(provider_id, model_id)
        if entry is None:
            raise KeyError(f"Model not registered: {provider_id}/{model_id}")
        caps = entry.capabilities
        caps.probe_error = ""
        started = time.monotonic()
        try:
            # Text probe.
            result = entry.provider.chat(
                [ChatMessage(role="user", content="Reply with the single word: ok")],
                model=model_id, timeout=timeout, temperature=0.0,
            )
            caps.text_input = bool(result.content.strip())
            caps.latency_ms_avg = (time.monotonic() - started) * 1000.0
            caps.runtime_status = "loaded"
        except Exception as exc:
            caps.text_input = False
            caps.runtime_status = "error"
            caps.probe_error = f"text: {type(exc).__name__}: {exc}"

        if test_image:
            try:
                result = entry.provider.chat(
                    [ChatMessage(role="user", content="What do you see? Reply briefly.")],
                    model=model_id, timeout=timeout, temperature=0.0,
                    images=[test_image],
                )
                caps.image_input = bool(result.content.strip())
            except Exception as exc:
                caps.image_input = False
                caps.probe_error = (caps.probe_error + f" | image: {exc}").strip(" |")

        if test_tools:
            try:
                tool_spec = {
                    "type": "function",
                    "function": {
                        "name": "cie_probe_tool",
                        "description": "Probe tool. Call it to confirm tool calling.",
                        "parameters": {"type": "object", "properties": {}, "required": []},
                    },
                }
                result = entry.provider.chat(
                    [ChatMessage(role="user", content="Call the cie_probe_tool tool now.")],
                    model=model_id, tools=[tool_spec], timeout=timeout, temperature=0.0,
                )
                caps.tool_calling = bool(result.tool_calls)
            except Exception as exc:
                caps.tool_calling = False
                caps.probe_error = (caps.probe_error + f" | tools: {exc}").strip(" |")

        if test_structured:
            try:
                result = entry.provider.chat(
                    [ChatMessage(role="user", content='Return JSON: {"ok": true}')],
                    model=model_id,
                    response_format={"type": "json_object"},
                    timeout=timeout, temperature=0.0,
                )
                import json

                parsed = json.loads(result.content)
                caps.structured_output = isinstance(parsed, dict)
            except Exception:
                caps.structured_output = False

        caps.last_probe = time.time()
        entry.probed = True
        return caps