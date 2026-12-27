"""Open the provider Kerniq already knows. API keys stay in Kerniq settings."""

from __future__ import annotations

from typing import Any


def open_provider(provider_id: str, ui: Any, config: Any, model: str, timeout: float) -> Any:
    from Kerniq.models.factory import build_provider

    api = getattr(ui, "api", ui)
    provider = build_provider(provider_id, api=api, config=config, timeout=timeout)
    if model and hasattr(provider, "model"):
        provider.model = model
    return provider
