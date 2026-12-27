"""Model router (spec part 6.4).

Routes task types (planning, vision, ocr, simple) to registered models by
priority, with fallback, timeouts and concurrency limits. Routing decisions
are capability-driven: a task requiring image input never reaches a model the
backend cannot serve with images.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .base import ChatMessage, ChatResult, ModelCapabilities
from .registry import CapabilityRegistry, RegisteredModel


class RoutingError(Exception):
    pass


@dataclass
class TaskType:
    """A routing slot: which capabilities a task family requires."""

    name: str
    requires: tuple[str, ...] = ("text_input",)
    preferred_tags: tuple[str, ...] = ()


DEFAULT_TASK_TYPES = {
    "planning": TaskType("planning", requires=("text_input",), preferred_tags=("reasoner",)),
    "vision": TaskType("vision", requires=("text_input", "image_input"), preferred_tags=("vision",)),
    "simple": TaskType("simple", requires=("text_input",)),
}


@dataclass
class RouterConfig:
    default_timeout: float = 60.0
    max_concurrent: int = 2
    fallback_enabled: bool = True


class ModelRouter:
    def __init__(self, registry: CapabilityRegistry,
                 config: Optional[RouterConfig] = None) -> None:
        self.registry = registry
        self.config = config or RouterConfig()
        self._semaphore = threading.BoundedSemaphore(self.config.max_concurrent)
        self._calls: dict[str, int] = {}
        self._lock = threading.Lock()

    # ---- selection -------------------------------------------------------------------------

    def candidates(self, task_type: str) -> list[RegisteredModel]:
        spec = DEFAULT_TASK_TYPES.get(task_type)
        if spec is None:
            raise RoutingError(f"Unknown task type: {task_type}")
        entries = [
            m for m in self.registry.all()
            if m.capabilities.runtime_status != "error"
            and m.capabilities.supports(*spec.requires)
        ]
        # Priority first, then lower average latency.
        entries.sort(key=lambda m: (-m.priority, m.capabilities.latency_ms_avg or float("inf")))
        if spec.preferred_tags:
            tagged = [m for m in entries if any(t in m.tags for t in spec.preferred_tags)]
            untagged = [m for m in entries if m not in tagged]
            entries = tagged + untagged
        return entries

    def select(self, task_type: str) -> Optional[RegisteredModel]:
        candidates = self.candidates(task_type)
        return candidates[0] if candidates else None

    # ---- invocation ----------------------------------------------------------------------------

    def complete(self, task_type: str, messages: list[ChatMessage], *,
                 timeout: Optional[float] = None,
                 tools: Optional[list[dict[str, Any]]] = None,
                 response_format: Optional[dict[str, Any]] = None,
                 temperature: float = 0.2,
                 images: Optional[list[bytes]] = None) -> ChatResult:
        """Route to the best model for the task type, with fallback."""
        candidates = self.candidates(task_type)
        if not candidates:
            raise RoutingError(f"No model available for task type '{task_type}'")
        timeout = timeout or self.config.default_timeout
        last_error: Optional[Exception] = None
        attempts = candidates if self.config.fallback_enabled else candidates[:1]
        for entry in attempts:
            acquired = self._semaphore.acquire(timeout=min(timeout, 30.0))
            if not acquired:
                last_error = RoutingError("router concurrency limit reached")
                continue
            try:
                with self._lock:
                    self._calls[entry.capabilities.model_id] = \
                        self._calls.get(entry.capabilities.model_id, 0) + 1
                result = entry.provider.chat(
                    messages,
                    model=entry.capabilities.model_id,
                    tools=tools,
                    response_format=response_format,
                    temperature=temperature,
                    timeout=timeout,
                    images=images,
                )
                return result
            except Exception as exc:
                last_error = exc
                entry.capabilities.runtime_status = "error"
                entry.capabilities.probe_error = str(exc)[:300]
                continue
            finally:
                self._semaphore.release()
        raise RoutingError(f"all candidates failed for '{task_type}': {last_error}")

    # ---- introspection ---------------------------------------------------------------------------------

    def summary(self) -> list[dict[str, Any]]:
        out = []
        for entry in self.registry.all():
            caps = entry.capabilities.to_dict()
            caps["priority"] = entry.priority
            caps["tags"] = entry.tags
            caps["calls"] = self._calls.get(entry.capabilities.model_id, 0)
            out.append(caps)
        return out