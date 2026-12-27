"""Local servers keep their weights on this machine. Cloud servers do not."""

from __future__ import annotations

LOCAL_IDS = frozenset({"lm_studio", "ollama"})


def is_local(provider_id: str) -> bool:
    return str(provider_id or "").strip().lower() in LOCAL_IDS


def can_swap(provider: object) -> bool:
    return callable(getattr(provider, "load_model", None)) and callable(getattr(provider, "unload_model_instances", None))
