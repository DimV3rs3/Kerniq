"""Unit tests: resource monitoring (stage 14).

Covers system memory, per-process metrics, CPU sampling, latency tracking,
top-process enumeration, engine wiring and the computer.get_resource_usage
tool surface.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time

import pytest

from cie.contracts import ActionSpec
from cie.engine import CIEEngine
from cie.resources import LatencyTracker, ResourceMonitor


# ---- system memory -----------------------------------------------------------------


def test_system_memory_plausible():
    m = ResourceMonitor().system_memory()
    assert m["total_phys"] > 0
    assert 0 <= m["avail_phys"] <= m["total_phys"]
    assert 0 <= m["memory_load_percent"] <= 100


# ---- process metrics -----------------------------------------------------------------


def test_process_metrics_self():
    m = ResourceMonitor().process_metrics(os.getpid(), name="python")
    assert m is not None
    assert m["pid"] == os.getpid()
    assert m["name"] == "python"
    assert m["working_set"] > 0
    assert m["cpu_time_seconds"] >= 0


def test_process_metrics_unknown_pid_returns_none():
    # A pid that cannot be opened must degrade to None, not raise.
    assert ResourceMonitor().process_metrics(0x7FFFFFF0) is None


def test_cpu_sampling_reports_nonnegative():
    stop = time.monotonic() + 0.4

    def burn():
        while time.monotonic() < stop:
            pass

    t = threading.Thread(target=burn)
    t.start()
    m = ResourceMonitor().process_metrics(os.getpid(), cpu_sample=0.3)
    t.join()
    assert m is not None
    assert m["cpu_percent"] >= 0


def test_top_processes_structure():
    top = ResourceMonitor().top_processes(5)
    assert len(top) >= 1
    assert all("working_set" in p and "pid" in p for p in top)
    # sorted descending by working set
    sizes = [p["working_set"] for p in top]
    assert sizes == sorted(sizes, reverse=True)


# ---- latency tracker -------------------------------------------------------------------


def test_latency_tracker_stats():
    tr = LatencyTracker(window=64)
    for i in range(10):
        tr.record("op", 0.001 * (i + 1))
    s = tr.stats("op")
    assert s is not None
    assert s["count_window"] == 10
    assert s["count_total"] == 10
    assert s["max_ms"] == pytest.approx(10.0, rel=0.01)
    assert s["p50_ms"] <= s["p95_ms"] <= s["max_ms"]
    assert tr.stats("missing") is None
    assert "op" in tr.summary()
    tr.reset("op")
    assert tr.stats("op") is None


def test_latency_tracker_window_bound():
    tr = LatencyTracker(window=8)
    for i in range(100):
        tr.record("op", 0.001)
    assert tr.stats("op")["count_window"] == 8
    assert tr.stats("op")["count_total"] == 100


# ---- engine wiring -------------------------------------------------------------------------


def test_engine_resource_usage():
    eng = CIEEngine()
    data = eng.resource_usage(os.getpid(), top=3)
    assert data["system"]["total_phys"] > 0
    assert data["process"]["pid"] == os.getpid()
    assert len(data["top_processes"]) <= 3
    assert isinstance(data["latency"], dict)


def test_engine_records_action_latency():
    eng = CIEEngine()
    result = asyncio.run(eng.execute(ActionSpec(action_type="definitely_not_a_handler")))
    # Unknown action types fail closed (denied/failed) but still record latency.
    assert result.status in ("failed", "denied")
    stats = eng.latency.stats("definitely_not_a_handler")
    assert stats is not None
    assert stats["count_total"] == 1


# ---- tool surface ------------------------------------------------------------------------------


class _FakePlugin:
    def __init__(self, engine):
        self.engine = engine


def _ci_tools(name: str):
    """Load the plugin's own tools.<name> under a collision-free package name.

    Several Kerniq plugins ship a top-level ``tools`` package and their
    modules insert their own directory into sys.path, so a bare ``tools``
    import resolves to whichever plugin got there first. Loading by file
    path under a unique name keeps these tests immune to that race.
    """
    import importlib.util
    import sys
    from pathlib import Path

    pkg_dir = Path(__file__).resolve().parents[1] / "tools"
    full = f"kerniq_ci_tools.{name}"
    cached = sys.modules.get(full)
    if cached is not None:
        return cached
    parent = sys.modules.get("kerniq_ci_tools")
    if parent is None:
        init_spec = importlib.util.spec_from_file_location(
            "kerniq_ci_tools",
            pkg_dir / "__init__.py",
            submodule_search_locations=[str(pkg_dir)],
        )
        parent = importlib.util.module_from_spec(init_spec)
        sys.modules["kerniq_ci_tools"] = parent
        init_spec.loader.exec_module(parent)
    spec = importlib.util.spec_from_file_location(full, pkg_dir / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


def test_get_resource_usage_tool():
    GetResourceUsageTool = _ci_tools("usage").GetResourceUsageTool

    eng = CIEEngine()
    tool = GetResourceUsageTool(_FakePlugin(eng))
    res = asyncio.run(tool.execute({"pid": os.getpid(), "top": 2}, None))
    assert res.success
    assert res.output["system"]["total_phys"] > 0
    assert res.output["process"]["pid"] == os.getpid()
    assert len(res.output["top_processes"]) <= 2


def test_get_resource_usage_tool_bad_pid():
    GetResourceUsageTool = _ci_tools("usage").GetResourceUsageTool

    eng = CIEEngine()
    tool = GetResourceUsageTool(_FakePlugin(eng))
    res = asyncio.run(tool.execute({"pid": "not-a-number"}, None))
    assert not res.success
    assert res.error