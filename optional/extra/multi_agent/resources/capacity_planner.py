"""How many workers fit. Local weights are ignored for a cloud provider."""

from __future__ import annotations

import importlib.util
import os
import sys
from dataclasses import dataclass, field
from typing import Any

def _import_submodule(name: str):
    plug_dir = os.path.dirname(os.path.abspath(__file__))
    parent_dir = os.path.dirname(plug_dir)
    parts = name.split(".")
    path = os.path.join(parent_dir, *parts) + ".py"
    if not os.path.exists(path):
        raise ImportError(f"Submodule {name} not found at {path}")
    module_name = f"kerniq_plugin_multi_agent.{name}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot create spec for {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module

_memory_manager = _import_submodule("resources.memory_manager")
headroom_gb = _memory_manager.headroom_gb
over_limit = _memory_manager.over_limit


@dataclass
class CapacityPlan:
    slots: int
    reasons: list[str] = field(default_factory=list)
    local: bool = True
    shared_instance: bool = True
    uncertain: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "slots": self.slots,
            "reasons": list(self.reasons),
            "local": self.local,
            "shared_instance": self.shared_instance,
            "uncertain": self.uncertain,
        }


def _fits(room: float | None, first: float, extra: float) -> int:
    if room is None:
        return 10**6
    if room < first:
        return 0
    if extra <= 0:
        return 1
    return 1 + int((room - first) // extra)


def plan_capacity(
    snap: dict[str, Any],
    settings: dict[str, Any],
    estimate: dict[str, Any] | None,
    *,
    local: bool,
    shared_instance: bool = True,
) -> CapacityPlan:
    try:
        user_cap = max(1, int(settings.get("maximum_agents") or 1))
    except (TypeError, ValueError):
        user_cap = 1
    reasons: list[str] = []
    if not local:
        reasons.append("Remote provider: the agent limit is the maximum. Local memory is not counted.")
        return CapacityPlan(slots=user_cap, reasons=reasons, local=False, shared_instance=False, uncertain=False)

    vram_pct = float(settings.get("vram_limit_percent") or 90)
    ram_pct = float(settings.get("ram_limit_percent") or 90)
    estimate = estimate or {}
    uncertain = bool(estimate.get("uncertain"))
    instance = float(estimate.get("instance_gb") or 0)
    extra = float(estimate.get("shared_extra_gb") if shared_instance else estimate.get("instance_gb") or 0)
    if instance <= 0:
        instance = extra or 0.5
        uncertain = True

    vram_block = over_limit(snap.get("vram_used_gb"), snap.get("vram_total_gb"), vram_pct)
    ram_block = over_limit(snap.get("ram_used_gb"), snap.get("ram_total_gb"), ram_pct)
    n_vram = 10**6
    n_ram = 10**6
    if snap.get("vram_total_gb"):
        if vram_block:
            n_vram = 0
            reasons.append("Not enough VRAM")
        else:
            room = headroom_gb(snap.get("vram_used_gb"), snap.get("vram_total_gb"), vram_pct)
            n_vram = _fits(room, instance if not shared_instance else instance, extra if shared_instance else instance)
            if n_vram <= 0:
                reasons.append("Not enough VRAM")
    else:
        reasons.append("VRAM was not measured")
        uncertain = True
    if snap.get("ram_total_gb"):
        if ram_block:
            n_ram = 0
            reasons.append("Not enough RAM")
        else:
            room = headroom_gb(snap.get("ram_used_gb"), snap.get("ram_total_gb"), ram_pct)
            # Weights that sit in VRAM are not all charged to RAM again. Still reserve the KV and runtime.
            ram_first = float(estimate.get("kv_gb") or 0) + float(estimate.get("runtime_gb") or 0.45)
            if snap.get("vram_total_gb") is None:
                ram_first = instance
            n_ram = _fits(room, ram_first, extra if shared_instance else ram_first)
            if n_ram <= 0:
                reasons.append("Not enough RAM")
    else:
        reasons.append("RAM was not measured")
        uncertain = True

    slots = max(0, min(n_vram, n_ram, user_cap))
    if slots == user_cap and "Not enough VRAM" not in reasons and "Not enough RAM" not in reasons:
        reasons.append("User limit")
    if uncertain:
        reasons.append("Memory estimate is uncertain")
    return CapacityPlan(
        slots=slots,
        reasons=reasons,
        local=True,
        shared_instance=shared_instance,
        uncertain=uncertain,
    )
