"""Rough weight and KV estimates. A file size is not treated as the memory cost."""

from __future__ import annotations

import re
from typing import Any

_QUANTS = (
    ("q2", 2.5),
    ("iq2", 2.6),
    ("q3", 3.5),
    ("iq3", 3.5),
    ("q4", 4.6),
    ("iq4", 4.5),
    ("q5", 5.6),
    ("q6", 6.6),
    ("q8", 8.5),
    ("fp16", 16.0),
    ("f16", 16.0),
    ("bf16", 16.0),
    ("fp32", 32.0),
)
_PARAM = re.compile(r"(\d+(?:\.\d+)?)\s*b(?:\b|[^a-z])", re.IGNORECASE)


def _params_b(name: str) -> float | None:
    match = _PARAM.search(name or "")
    if not match:
        return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    if value <= 0 or value > 1000:
        return None
    return value


def _bits(name: str) -> float | None:
    lowered = (name or "").lower().replace("_", "")
    for token, bits in _QUANTS:
        if token in lowered:
            return bits
    return None


def estimate_model(name: str, context_tokens: int = 8192) -> dict[str, Any]:
    """Scenario A extra cost is KV. Scenario B is another copy of the weights plus KV.

    Figures are a safety estimate, not a measurement from the running server.
    """
    params = _params_b(name)
    bits = _bits(name)
    uncertain = params is None or bits is None
    params = params if params is not None else 7.0
    bits = bits if bits is not None else 6.0
    try:
        context = max(256, int(context_tokens or 8192))
    except (TypeError, ValueError):
        context = 8192
    weights_gb = params * (bits / 8.0)
    # Llama-like KV grows with context and width. 7B at 8k is about 1 GB here.
    kv_gb = (context / 8192.0) * (0.95 * (params / 7.0))
    runtime_gb = 0.45
    shared_extra_gb = kv_gb + 0.2
    instance_gb = weights_gb + kv_gb + runtime_gb
    return {
        "name": name or "",
        "params_b": round(params, 3),
        "bits": bits,
        "context_tokens": context,
        "weights_gb": round(weights_gb, 3),
        "kv_gb": round(kv_gb, 3),
        "runtime_gb": runtime_gb,
        "shared_extra_gb": round(shared_extra_gb, 3),
        "instance_gb": round(instance_gb, 3),
        "uncertain": uncertain,
    }
