"""Blender adapter (stage 11).

Blender is not a hard dependency: ``available()`` returns False when the
executable is missing and every method raises ``AdapterUnavailable`` — the
engine degrades to generic UIA/semantic actions in that case.

Two invocation channels, cheapest first:
1. CLI background mode (``blender --background --python-expr``) — works for
   any Blender >= 2.8 without add-ons, scripts run out-of-process and the
   adapter captures stdout.
2. (future) Blender's socket API / add-on for live sessions — not implemented;
   the CLI channel covers the spec's acceptance scenario (Test 5) headlessly.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

from ...contracts import RiskLevel
from ..base import (
    AdapterError,
    AdapterMethod,
    AdapterMethodNotFound,
    AdapterUnavailable,
    ApplicationAdapter,
)

#: Environment override for the executable (also used by tests with a stub).
EXECUTABLE_ENV = "CIE_BLENDER_EXECUTABLE"

#: Common install locations on Windows.
_WINDOWS_GLOBS = (
    r"C:\Program Files\Blender Foundation\Blender*\blender.exe",
)


class BlenderAdapter(ApplicationAdapter):
    name = "blender"
    description = "Blender background CLI: run scripts/expressions, query version."

    methods = (
        AdapterMethod("version", "Blender version string (background --version).",
                      {}, RiskLevel.READ_ONLY),
        AdapterMethod("run_script", "Run a Python script file in background mode.",
                      {"path": "string", "timeout": "number"}, RiskLevel.MEDIUM),
        AdapterMethod("run_expr", "Run a Python expression in background mode.",
                      {"expr": "string", "timeout": "number"}, RiskLevel.MEDIUM),
    )

    def __init__(self, engine: Any = None, executable: Optional[str] = None) -> None:
        self._engine = engine
        self._executable_override = executable

    # ---- detection -----------------------------------------------------------------

    def _find_executable(self) -> Optional[str]:
        candidates: list[str] = []
        if self._executable_override:
            candidates.append(self._executable_override)
        env_value = os.environ.get(EXECUTABLE_ENV)
        if env_value:
            candidates.append(env_value)
        for candidate in candidates:
            path = Path(candidate)
            if path.exists():
                return str(path)
            resolved = shutil.which(candidate)
            if resolved:
                return resolved
        resolved = shutil.which("blender")
        if resolved:
            return resolved
        import glob as _glob

        for pattern in _WINDOWS_GLOBS:
            matches = _glob.glob(pattern)
            if matches:
                return matches[0]
        return None

    def available(self) -> bool:
        return self._find_executable() is not None

    def _require_executable(self) -> str:
        exe = self._find_executable()
        if exe is None:
            raise AdapterUnavailable(
                "Blender executable not found; set CIE_BLENDER_EXECUTABLE or install Blender",
                code="ADAPTER_UNAVAILABLE",
            )
        return exe

    # ---- dispatch ----------------------------------------------------------------------------

    def invoke(self, method: str, params: dict[str, Any]) -> Any:
        handler = {
            "version": self._version,
            "run_script": self._run_script,
            "run_expr": self._run_expr,
        }.get(method)
        if handler is None:
            raise AdapterMethodNotFound(f"blender adapter has no method '{method}'")
        return handler(params or {})

    # ---- methods ---------------------------------------------------------------------------------

    def _run_blender(self, args: list[str], timeout: float) -> str:
        exe = self._require_executable()
        cmd = [exe, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                stdin=subprocess.DEVNULL,
                cwd=None,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdapterError(
                f"blender timed out after {timeout}s", code="ADAPTER_TIMEOUT"
            ) from exc
        except OSError as exc:
            raise AdapterError(f"blender launch failed: {exc}", code="ADAPTER_BLENDER") from exc
        if proc.returncode != 0:
            stderr = (proc.stderr or "").strip()
            raise AdapterError(
                f"blender exited with code {proc.returncode}: {stderr[:500]}",
                code="ADAPTER_BLENDER",
            )
        return proc.stdout or ""

    def _version(self, params: dict[str, Any]) -> dict[str, Any]:
        timeout = float(params.get("timeout", 30.0))
        out = self._run_blender(["--background", "--version"], timeout)
        first_line = out.strip().splitlines()[0] if out.strip() else ""
        return {"version": first_line, "output": out.strip()[:2000]}

    def _run_script(self, params: dict[str, Any]) -> dict[str, Any]:
        path = str(params.get("path") or "")
        if not path:
            raise AdapterError("run_script requires 'path'", code="ADAPTER_PARAMS")
        if not Path(path).exists():
            raise AdapterError(f"script not found: {path}", code="ADAPTER_PARAMS")
        timeout = float(params.get("timeout", 120.0))
        out = self._run_blender(["--background", "--python", path], timeout)
        return {"output": out[-4000:], "script": path}

    def _run_expr(self, params: dict[str, Any]) -> dict[str, Any]:
        expr = str(params.get("expr") or "")
        if not expr:
            raise AdapterError("run_expr requires 'expr'", code="ADAPTER_PARAMS")
        timeout = float(params.get("timeout", 120.0))
        out = self._run_blender(["--background", "--python-expr", expr], timeout)
        return {"output": out[-4000:], "expr": expr[:500]}