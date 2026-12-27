"""computer.get_resource_usage — resource monitoring (spec part 8.4, 13.2).

READ_ONLY: system memory, optional per-process CPU/RAM, top processes by
working set, and rolling latency statistics for CIE operations.
"""

from __future__ import annotations

from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class GetResourceUsageTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.get_resource_usage"

    @property
    def name(self) -> str:
        return "computer.get_resource_usage"

    @property
    def risk_level(self) -> str:
        return "read_only"

    @property
    def description(self) -> str:
        return (
            "Resource usage report: system memory (GlobalMemoryStatusEx), "
            "optional metrics for one pid (CPU%, working set) when pid is given, "
            "optional top-N processes by working set, and rolling latency "
            "statistics (avg/p95/max ms) for CIE actions and screenshot capture."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "pid": {"type": "integer", "description": "Optional process id to measure."},
                "top": {"type": "integer", "minimum": 0, "maximum": 100, "default": 0,
                        "description": "Include the top-N processes by working set (0 = skip)."},
                "cpu_sample": {"type": "number", "minimum": 0, "maximum": 10, "default": 0,
                               "description": "Seconds between the two CPU-time samples (0 = no CPU%)."},
            },
            "required": [],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            pid = arguments.get("pid")
            top = int(arguments.get("top", 0) or 0)
            cpu_sample = float(arguments.get("cpu_sample", 0) or 0.0)
            if pid is not None:
                pid = int(pid)
            if top < 0:
                top = 0
            if cpu_sample < 0:
                cpu_sample = 0.0
            data = self.engine.resource_usage(pid, top=top, cpu_sample=cpu_sample)
            return self._result(
                call_id, True, output=data,
                human_readable=(
                    f"System memory load: {data.get('system', {}).get('memory_load_percent', '?')}%"
                ),
            )
        except Exception as exc:
            return self._error(call_id, exc)