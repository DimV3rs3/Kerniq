"""Application adapters (stage 11).

An adapter wraps one application behind a small, typed method surface so the
agent can use app-specific capabilities when they exist, and fall back to
generic UIA/semantic actions when they do not. Adapters never bypass the
security boundary: engine actions that reach an adapter still pass through
policy, risk classification and the audit log.
"""

from __future__ import annotations

from typing import Any

from .base import AdapterRegistry, ApplicationAdapter
from .applications.notepad import NotepadAdapter
from .applications.blender import BlenderAdapter

__all__ = ["AdapterRegistry", "ApplicationAdapter", "NotepadAdapter", "BlenderAdapter",
           "default_registry"]


def default_registry(engine: Any = None) -> AdapterRegistry:
    """Build the built-in adapter registry.

    ``engine`` is passed to adapters that need engine services (processes,
    windows, semantic). Adapters that do not need it ignore the argument.
    """
    reg = AdapterRegistry()
    reg.register(NotepadAdapter(engine))
    reg.register(BlenderAdapter(engine))
    return reg