"""System readings. Nothing here is pinned to one graphics card or one memory size."""

from __future__ import annotations

import os
import shutil
import time
from typing import Any

_CACHE: dict[str, Any] = {"at": 0.0, "snap": None}


def _nvidia_used_gb() -> float | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        from Kerniq.sandbox.proc import hidden_run
        completed = hidden_run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            timeout=4,
            text=True,
            check=False,
        )
        text = getattr(completed, "stdout", "") or ""
    except Exception:
        return None
    total = 0.0
    seen = False
    for line in str(text).splitlines():
        token = line.strip().split()[0] if line.strip() else ""
        if token.isdigit():
            total += int(token)
            seen = True
    if not seen:
        return None
    return round(total / 1024.0, 2)


def snapshot(
    system: Any = None,
    *,
    vram_used_gb: float | None = None,
    cpu_percent: float | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    if system is None and use_cache and _CACHE["snap"] is not None and time.monotonic() - _CACHE["at"] < 1:
        return dict(_CACHE["snap"])
    live = system is None
    notes: list[str] = []
    if system is None:
        from Kerniq.models.system_info import collect_system_info
        system = collect_system_info().to_dict()
        if vram_used_gb is None:
            vram_used_gb = system.get("vram_used_gb")
    elif hasattr(system, "to_dict"):
        system = system.to_dict()
    else:
        system = dict(system)
    if cpu_percent is None:
        try:
            load = os.getloadavg()[0]
            cores = max(1, int(system.get("cpu_count") or 1))
            cpu_percent = round(min(100.0, (load / cores) * 100.0), 1)
        except (AttributeError, OSError, ValueError):
            cpu_percent = None
            notes.append("CPU load was not measured")
    ram_total = system.get("memory_total_gb")
    ram_free = system.get("memory_available_gb")
    ram_used = None
    if ram_total is not None and ram_free is not None:
        ram_used = round(max(0.0, float(ram_total) - float(ram_free)), 2)
    snap = {
        "os": system.get("os"),
        "arch": system.get("arch"),
        "cpu_count": system.get("cpu_count"),
        "cpu_percent": cpu_percent,
        "ram_total_gb": ram_total,
        "ram_used_gb": ram_used,
        "ram_available_gb": ram_free,
        "vram_total_gb": system.get("vram_total_gb"),
        "vram_used_gb": vram_used_gb,
        "has_gpu": bool(system.get("has_gpu_hint") or system.get("vram_total_gb")),
        "notes": list(system.get("notes") or []) + notes,
    }
    if live and use_cache:
        _CACHE["at"] = time.monotonic()
        _CACHE["snap"] = dict(snap)
    return snap


def _as_int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def format_report(snap: dict[str, Any], settings: dict[str, Any], plan: Any, counts: dict[str, int]) -> str:
    def pair(used, total, unit):
        if total is None:
            return f"not measured"
        if used is None:
            return f"? / {total} {unit}"
        pct = (float(used) / float(total) * 100.0) if float(total) else 0
        return f"{used} / {total} {unit} ({pct:.1f}%)"

    model = str(settings.get("background_model") or "").strip()
    strategy = str(settings.get("model_strategy") or "keep")
    lines = [
        "RESOURCE MONITOR",
        "",
        "CPU: " + (f"{snap.get('cpu_percent')}%" if snap.get("cpu_percent") is not None else "not measured"),
        "System RAM: " + pair(snap.get("ram_used_gb"), snap.get("ram_total_gb"), "GB"),
        "GPU memory: " + pair(snap.get("vram_used_gb"), snap.get("vram_total_gb"), "GB"),
        "",
        "Selected model: " + (model or "same as the Agent tab"),
        "Worker context: " + ("provider default" if not _as_int(settings.get("worker_context")) else str(_as_int(settings.get("worker_context")))),
        "Maximum agents: " + str(settings.get("maximum_agents") or ""),
        "Strategy: " + strategy,
        "Enabled: " + ("yes" if settings.get("enabled") else "no"),
        "",
        f"Active workers: {counts.get('running', 0)}",
        f"Queued tasks: {counts.get('queued', 0)}",
        f"Available slots: {getattr(plan, 'slots', None) if plan is not None else 'n/a'}",
    ]
    reasons = list(getattr(plan, "reasons", []) or [])
    if reasons:
        lines.append("Limit: " + "; ".join(reasons))
    if strategy == "swap" and not model:
        lines.append("Pick the agents' model. Nothing starts until that model is chosen.")
    elif not model:
        lines.append("Agents use the model from the Agent tab.")
    return "\n".join(lines)
