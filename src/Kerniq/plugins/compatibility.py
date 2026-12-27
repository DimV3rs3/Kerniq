"""Plugin compatibility checking against the Kerniq core version.

Each plugin manifest may declare ``kerniq_version`` — a semver range that
specifies which core versions the plugin is compatible with.

Rules (section 1.8 of the spec):
- If a plugin declares ``kerniq_version`` and the running core does not
  match the range, the plugin stays installed but is **blocked** from
  loading.
- A blocked plugin must not crash the core or prevent other plugins from
  starting.
- The user receives a clear explanation of why the plugin is blocked.
- If no ``kerniq_version`` is declared, the plugin is assumed compatible
  (legacy behaviour).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class CompatibilityResult:
    """Result of a compatibility check."""
    compatible: bool
    plugin_version: str
    core_version: str
    required_range: str
    reason: str


def _parse_semver(v: str) -> tuple[int, ...]:
    """Parse leading MAJOR.MINOR.PATCH; ignore pre-release suffix."""
    v = (v or "").strip().lstrip("vV")
    m = re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?", v)
    if not m:
        return (0, 0, 0)
    return tuple(int(m.group(i) or 0) for i in (1, 2, 3))


def _compare_versions(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    """Return -1, 0, or 1 comparing two semver tuples."""
    for x, y in zip(a, b):
        if x < y:
            return -1
        if x > y:
            return 1
    if len(a) < len(b):
        return -1
    if len(a) > len(b):
        return 1
    return 0


def _check_single_range(version: tuple[int, ...], range_str: str) -> bool:
    """Check if *version* satisfies a single range like ``>=0.1.0`` or ``0.1.x``."""
    range_str = range_str.strip()
    if not range_str:
        return True

    # Wildcard: "0.1.x" or "0.x"
    if range_str.endswith(".x"):
        parts = range_str[:-2].split(".")
        for i, p in enumerate(parts):
            if i >= len(version):
                return False
            if p != str(version[i]):
                return False
        return True

    # Comparison operators
    for op in (">=", "<=", "==", ">", "<"):
        if range_str.startswith(op):
            target = _parse_semver(range_str[len(op):])
            cmp = _compare_versions(version, target)
            if op == ">=":
                return cmp >= 0
            if op == "<=":
                return cmp <= 0
            if op == "==":
                return cmp == 0
            if op == ">":
                return cmp > 0
            if op == "<":
                return cmp < 0

    # Plain version — exact match
    target = _parse_semver(range_str)
    return _compare_versions(version, target) == 0


def check_plugin_compatibility(
    plugin_kerniq_version: Optional[str],
    core_version: str,
) -> CompatibilityResult:
    """Check whether a plugin is compatible with the running core.

    Parameters
    ----------
    plugin_kerniq_version : str or None
        The ``kerniq_version`` field from the plugin manifest.
        May be a single version (``0.1.11``), a range (``>=0.1.0``),
        or a wildcard (``0.1.x``).
    core_version : str
        The running Kerniq core version (e.g. ``0.1.11``).

    Returns
    -------
    CompatibilityResult
        ``compatible=True`` means the plugin may be loaded.
        ``compatible=False`` means the plugin must be blocked.
    """
    core_ver = _parse_semver(core_version)

    # No version declared — legacy plugin, assume compatible
    if not plugin_kerniq_version:
        return CompatibilityResult(
            compatible=True,
            plugin_version="",
            core_version=core_version,
            required_range="",
            reason="No kerniq_version declared; assumed compatible.",
        )

    # Parse the declared range — may contain comma-separated ranges
    ranges = [r.strip() for r in plugin_kerniq_version.split(",")]
    all_ok = True
    reasons = []

    for rng in ranges:
        if not rng:
            continue
        if not _check_single_range(core_ver, rng):
            all_ok = False
            reasons.append(f"core {core_version} does not satisfy {rng}")
        else:
            reasons.append(f"core {core_version} satisfies {rng}")

    if all_ok:
        reason = "; ".join(reasons)
    else:
        reason = "Incompatible: " + "; ".join(reasons)

    return CompatibilityResult(
        compatible=all_ok,
        plugin_version=plugin_kerniq_version,
        core_version=core_version,
        required_range=plugin_kerniq_version,
        reason=reason,
    )
