"""RAM and VRAM ceilings. 90% is a ceiling, not a target, and it is not a machine size."""

from __future__ import annotations


def over_limit(used: float | None, total: float | None, limit_percent: float) -> bool:
    if used is None or total is None or float(total) <= 0:
        return False
    return (float(used) / float(total)) >= (float(limit_percent) / 100.0)


def headroom_gb(used: float | None, total: float | None, limit_percent: float) -> float | None:
    if total is None or float(total) <= 0:
        return None
    taken = float(used) if used is not None else float(total) * 0.5
    room = float(total) * (float(limit_percent) / 100.0) - taken
    return room
