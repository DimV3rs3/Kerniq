"""Resource monitoring (spec parts 13.1–13.2, stage 14).

System memory (GlobalMemoryStatusEx), per-process CPU/RAM (GetProcessTimes +
GetProcessMemoryInfo) and rolling latency statistics for CIE operations.

Design notes:
- All Win32 access is delegated to :mod:`cie.execution.win32`; this module
  contains only policy-free aggregation, so it is unit-testable on Windows and
  degrades to ``None``/empty data when a process cannot be opened.
- ``LatencyTracker`` is thread-safe and bounded (fixed-size sample window),
  so it can sit on hot paths without growing memory.
- CPU percent is sampled from process-time deltas between two observations.
  Values are per-process wall-clock normalized: a fully busy single core reads
  ~100%, a fully busy 4-core process can read ~400%.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque, Optional

from .execution import win32

_100NS_PER_SECOND = 10_000_000


class LatencyTracker:
    """Rolling latency statistics per named operation (spec part 13.2)."""

    def __init__(self, window: int = 256) -> None:
        self._window = max(8, int(window))
        self._lock = threading.Lock()
        self._samples: dict[str, Deque[float]] = {}
        self._last: dict[str, float] = {}
        self._count: dict[str, int] = {}

    def record(self, label: str, seconds: float) -> None:
        if seconds < 0:
            return
        with self._lock:
            buf = self._samples.get(label)
            if buf is None:
                buf = deque(maxlen=self._window)
                self._samples[label] = buf
            buf.append(float(seconds))
            self._last[label] = float(seconds)
            self._count[label] = self._count.get(label, 0) + 1

    def stats(self, label: str) -> Optional[dict]:
        with self._lock:
            buf = self._samples.get(label)
            if not buf:
                return None
            samples = sorted(buf)
            n = len(samples)
            return {
                "count_total": self._count.get(label, n),
                "count_window": n,
                "last_ms": round(self._last.get(label, 0.0) * 1000.0, 3),
                "avg_ms": round(sum(samples) / n * 1000.0, 3),
                "p50_ms": round(samples[n // 2] * 1000.0, 3),
                "p95_ms": round(samples[min(n - 1, int(n * 0.95))] * 1000.0, 3),
                "max_ms": round(samples[-1] * 1000.0, 3),
            }

    def summary(self) -> dict[str, dict]:
        with self._lock:
            labels = list(self._samples)
        return {label: s for label in labels if (s := self.stats(label)) is not None}

    def reset(self, label: Optional[str] = None) -> None:
        with self._lock:
            if label is None:
                self._samples.clear()
                self._last.clear()
                self._count.clear()
            else:
                self._samples.pop(label, None)
                self._last.pop(label, None)
                self._count.pop(label, None)


class ResourceMonitor:
    """Aggregates system memory, process metrics and latency statistics."""

    def __init__(self, latency: Optional[LatencyTracker] = None) -> None:
        self.latency = latency or LatencyTracker()

    # ---- system ------------------------------------------------------------------

    def system_memory(self) -> dict:
        return win32.system_memory()

    # ---- processes -----------------------------------------------------------------

    def process_metrics(self, pid: int, *, cpu_sample: float = 0.0,
                        name: Optional[str] = None) -> Optional[dict]:
        """Metrics for one process.

        ``cpu_sample`` > 0 takes two GetProcessTimes observations separated by
        that many seconds and reports the busy percent over the interval.
        Returns None when the process cannot be opened or has exited.
        """
        times_before = win32.process_times(pid)
        if times_before is None:
            return None
        if cpu_sample > 0:
            time.sleep(cpu_sample)
            times_after = win32.process_times(pid)
            if times_after is None:
                return None
            elapsed_100ns = times_after["kernel_100ns"] - times_before["kernel_100ns"] \
                + times_after["user_100ns"] - times_before["user_100ns"]
            cpu_percent = round(elapsed_100ns / (_100NS_PER_SECOND * cpu_sample) * 100.0, 1)
        else:
            cpu_percent = None
        memory = win32.process_memory(pid) or {}
        result: dict = {"pid": int(pid)}
        if name:
            result["name"] = name
        if cpu_percent is not None:
            result["cpu_percent"] = cpu_percent
        result.update(memory)
        if times_before is not None:
            result["cpu_time_seconds"] = round(
                (times_before["kernel_100ns"] + times_before["user_100ns"]) / _100NS_PER_SECOND, 3)
        return result

    def top_processes(self, limit: int = 10, *, cpu_sample: float = 0.0,
                      sort_by: str = "working_set") -> list[dict]:
        """Enumerate processes and keep the largest by working set.

        Processes that refuse OpenProcess (protected/system) are skipped rather
        than failing the whole query.
        """
        limit = max(1, int(limit))
        names = {p.pid: p.name for p in win32_proc_names()}
        metrics: list[dict] = []
        for pid in names:
            m = self.process_metrics(pid, cpu_sample=cpu_sample, name=names.get(pid))
            if m is not None and sort_by in m:
                metrics.append(m)
        key = sort_by if sort_by in ("working_set", "pagefile_usage", "peak_working_set") else "working_set"
        metrics.sort(key=lambda m: m.get(key, 0), reverse=True)
        return metrics[:limit]

    # ---- aggregate -----------------------------------------------------------------

    def usage(self, pid: Optional[int] = None, *, top: int = 0,
              cpu_sample: float = 0.0) -> dict:
        """Single-call aggregate used by computer.get_resource_usage."""
        data: dict = {"system": {}}
        try:
            data["system"] = self.system_memory()
        except OSError as exc:  # pragma: no cover - defensive
            data["system"] = {"error": str(exc)}
        if pid is not None:
            data["process"] = self.process_metrics(int(pid), cpu_sample=cpu_sample)
        if top > 0:
            data["top_processes"] = self.top_processes(top, cpu_sample=cpu_sample)
        data["latency"] = self.latency.summary()
        return data


def win32_proc_names() -> list:
    """Lazy import guard: ProcessExecutor lives in execution.process which imports
    win32; importing it here would be circular at module load, so resolve late."""
    from .execution.process import ProcessExecutor

    return ProcessExecutor().list_processes()