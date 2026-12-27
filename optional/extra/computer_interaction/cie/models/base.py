"""Model contracts (spec part 6.2).

Backend independence: CIE never binds to one LLM/VLM. A provider describes its
actual capabilities; the registry records what was *verified*, not what the
model card claims. Secrets (API tokens) come from environment or settings and
are never written to disk in plaintext by CIE.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class ModelCapabilities:
    provider_id: str = ""
    model_id: str = ""
    backend: str = ""
    context_limit: int = 0
    effective_context: int = 0
    text_input: bool = True
    image_input: bool = False
    video_input: bool = False
    tool_calling: bool = False
    structured_output: bool = False
    spatial_grounding: bool = False
    latency_ms_avg: float = 0.0
    last_probe: float = 0.0
    probe_error: str = ""
    runtime_status: str = "unknown"  # unknown | loaded | unloaded | error

    def supports(self, *modalities: str) -> bool:
        return all(getattr(self, m, False) for m in modalities)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "backend": self.backend,
            "context_limit": self.context_limit,
            "effective_context": self.effective_context,
            "text_input": self.text_input,
            "image_input": self.image_input,
            "video_input": self.video_input,
            "tool_calling": self.tool_calling,
            "structured_output": self.structured_output,
            "spatial_grounding": self.spatial_grounding,
            "latency_ms_avg": round(self.latency_ms_avg, 1),
            "runtime_status": self.runtime_status,
            "probe_error": self.probe_error,
        }


@dataclass
class ChatMessage:
    role: str  # system | user | assistant | tool
    content: str = ""
    name: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_call_id: str = ""


@dataclass
class ChatResult:
    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    latency_seconds: float = 0.0
    model_id: str = ""


class ModelProvider(ABC):
    """Uniform interface for LLM/VLM backends."""

    provider_id: str = "base"

    @abstractmethod
    def list_models(self) -> list[str]:
        ...

    @abstractmethod
    def chat(self, messages: list[ChatMessage], *, model: str,
             tools: Optional[list[dict[str, Any]]] = None,
             response_format: Optional[dict[str, Any]] = None,
             temperature: float = 0.2,
             timeout: float = 60.0,
             images: Optional[list[bytes]] = None) -> ChatResult:
        ...

    def supports_images(self, model: str) -> bool:
        """Backend-level image support. False unless verified."""
        return False

    def health(self) -> bool:
        try:
            self.list_models()
            return True
        except Exception:
            return False


class ModelError(Exception):
    pass


class ModelTimeout(ModelError):
    pass