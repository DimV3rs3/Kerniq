"""Adapter contracts (spec part 4.2: Application Adapters).

Design rules:
- ``detect()`` is cheap and side-effect free; it must never raise.
- ``methods()`` declares the adapter's typed method surface; the engine
  exposes them through the same policy pipeline as every other action.
- An adapter may raise ``AdapterError`` with a stable ``code``; the engine
  translates that into an ActionResult without guessing.
- Adapters degrade gracefully when the application is missing — they are
  registered unconditionally and simply report ``available() == False``.
"""

from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..contracts import RiskLevel
from ..errors import CIEError


class AdapterError(CIEError):
    code = "ADAPTER_ERROR"


class AdapterUnavailable(AdapterError):
    code = "ADAPTER_UNAVAILABLE"


class AdapterMethodNotFound(AdapterError):
    code = "ADAPTER_METHOD_NOT_FOUND"


@dataclass
class AdapterMethod:
    name: str
    description: str
    params: dict[str, Any] = field(default_factory=dict)
    #: Declared risk; the engine registers it in the global risk table so
    #: ``adapter.<name>.<method>`` action types classify correctly.
    risk: RiskLevel = RiskLevel.LOW
    #: Resource locks this method needs when it synthesizes OS-level input
    #: ("keyboard", "mouse", "clipboard", ...). The engine registers them
    #: under the derived action type, so multi-session coordination applies.
    locks: tuple[str, ...] = ()


class ApplicationAdapter(ABC):
    """Base class for per-application adapters."""

    #: Stable identifier used in action params and tool calls.
    name: str = "base"
    #: Human-readable description for capability listings.
    description: str = ""
    #: Declared method surface (informational; invoke() validates against it).
    methods: tuple[AdapterMethod, ...] = ()

    @abstractmethod
    def available(self) -> bool:
        """True when the application this adapter wraps can be used."""

    def detect(self) -> bool:
        """Cheap, side-effect-free detection. Never raises."""
        try:
            return self.available()
        except Exception:
            return False

    @abstractmethod
    def invoke(self, method: str, params: dict[str, Any]) -> Any:
        """Execute one adapter method. Raises AdapterError subclasses."""

    def method_names(self) -> list[str]:
        return [m.name for m in self.methods]

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "available": self.detect(),
            "methods": [
                {"name": m.name, "description": m.description,
                 "risk": m.risk.value if isinstance(m.risk, RiskLevel) else str(m.risk),
                 "locks": list(m.locks)}
                for m in self.methods
            ],
        }


class AdapterRegistry:
    """Thread-safe registry of application adapters."""

    def __init__(self) -> None:
        self._adapters: dict[str, ApplicationAdapter] = {}

    def register(self, adapter: ApplicationAdapter) -> None:
        self._adapters[adapter.name] = adapter

    def unregister(self, name: str) -> None:
        self._adapters.pop(name, None)

    def get(self, name: str) -> ApplicationAdapter:
        adapter = self._adapters.get(name)
        if adapter is None:
            raise AdapterError(f"Unknown adapter: {name}", code="ADAPTER_NOT_FOUND")
        return adapter

    def list(self) -> list[dict[str, Any]]:
        return [a.describe() for a in sorted(self._adapters.values(), key=lambda a: a.name)]

    def available(self) -> list[str]:
        return [a.name for a in self._adapters.values() if a.detect()]

    def invoke(self, name: str, method: str, params: dict[str, Any]) -> Any:
        return self.get(name).invoke(method, params)