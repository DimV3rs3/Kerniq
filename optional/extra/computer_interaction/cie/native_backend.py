"""Native execution backend bridge (C# Windows runtime).

When ``native_execution`` is enabled in configuration, physical input actions
(mouse, keyboard, clipboard) are executed by the separate C# runtime process
(``native/windows/CIE.Windows``) over the IPC layer instead of in-process
ctypes calls. The C# runtime is a pure execution backend: policy, risk
classification and audit stay on the Python side (DECISION #20), so enabling
native execution does not change the security semantics of any action.

Lifecycle:
- ``NativeBackend.start()`` launches the runtime as a child process with a
  unique pipe name and an auth token (token only in memory / child env).
- Calls are wrapped: transport failures raise ``NativeBackendError``; the
  engine falls back to the local executor and records the fallback in audit.
- ``NativeBackend.stop()`` asks the runtime to shut down and reaps the child.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Optional

from .errors import CIEError
from .ipc.client import PipeClient, PipeClientError
from .ipc.server import default_pipe_name


class NativeBackendError(CIEError):
    code = "NATIVE_BACKEND_ERROR"


#: Default location of the built C# runtime, relative to the plugin root.
_DEFAULT_EXE_RELPATH = Path("native/windows/CIE.Windows/bin/Release/net8.0-windows/CIE.Windows.exe")

#: Key names accepted by the Python keyboard executor map to virtual-key codes
#: via cie.execution.win32.vk_for; the native runtime takes raw VK ints, so the
#: bridge converts names here and keeps one naming contract for callers.
def _vk(name: str) -> int:
    from .execution import win32

    return win32.vk_for(name)


def default_exe_path() -> Optional[Path]:
    """Resolve the built C# runtime exe, if present."""
    plugin_root = Path(__file__).resolve().parents[1]
    candidate = plugin_root / _DEFAULT_EXE_RELPATH
    return candidate if candidate.exists() else None


class NativeBackend:
    """Manages the C# runtime child process and exposes typed operations."""

    def __init__(self, *, exe_path: Optional[str] = None,
                 pipe_prefix: str = "kerniq.cie.native",
                 auth_token: Optional[str] = None,
                 connect_timeout: float = 10.0,
                 call_timeout: float = 30.0,
                 hidden: bool = True) -> None:
        self._exe = Path(exe_path) if exe_path else default_exe_path()
        if self._exe is None or not self._exe.exists():
            raise NativeBackendError(
                "C# native runtime executable not found; build it with: "
                "dotnet build native/windows/CIE.Windows/CIE.Windows.csproj -c Release"
            )
        self._pipe = default_pipe_name(pipe_prefix)
        self._token = auth_token or secrets.token_hex(16)
        self._connect_timeout = connect_timeout
        self._call_timeout = call_timeout
        self._hidden = hidden
        self._proc: Optional[subprocess.Popen] = None
        self._client: Optional[PipeClient] = None
        self._started_at: Optional[float] = None

    # ---- lifecycle -----------------------------------------------------------------

    @property
    def exe_path(self) -> str:
        return str(self._exe)

    @property
    def pipe_name(self) -> str:
        return self._pipe

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        """Launch the runtime child process and connect."""
        if self.running:
            return
        env = dict(os.environ)
        env["CIE_IPC_AUTH_TOKEN"] = self._token
        # The runtime is a console app: hide its console window when requested
        # (the Kerniq core patches subprocess.Popen process-wide to hide children;
        # an explicit startupinfo keeps behavior deterministic either way).
        startupinfo: Optional[subprocess.STARTUPINFO] = None
        creationflags = 0
        if self._hidden and sys.platform == "win32":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0  # SW_HIDE
            creationflags = 0x08000000  # CREATE_NO_WINDOW
        try:
            self._proc = subprocess.Popen(
                [str(self._exe), "--pipe", self._pipe],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                startupinfo=startupinfo,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise NativeBackendError(f"Failed to launch native runtime: {exc}") from exc
        self._started_at = time.monotonic()
        self._connect()

    def _connect(self) -> None:
        # The child creates the pipe instance; give it a moment on first connect.
        deadline = time.monotonic() + self._connect_timeout
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline:
            if self._proc is not None and self._proc.poll() is not None:
                raise NativeBackendError(
                    f"Native runtime exited early (code {self._proc.returncode})"
                )
            try:
                client = PipeClient(self._pipe, auth_token=self._token,
                                    connect_timeout=2.0, call_timeout=self._call_timeout)
                client.connect()
                self._client = client
                return
            except (PipeClientError, OSError) as exc:
                last_err = exc
                time.sleep(0.05)
        raise NativeBackendError(f"Native runtime not reachable on {self._pipe}: {last_err}")

    def stop(self) -> None:
        """Ask the runtime to shut down, then reap the child."""
        client, self._client = self._client, None
        if client is not None:
            try:
                client.call("shutdown", timeout=2.0)
            except Exception:
                pass
            try:
                client.close()
            except Exception:
                pass
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()

    # ---- call plumbing -----------------------------------------------------------------

    def call(self, method: str, params: Any = None, *,
             timeout: Optional[float] = None) -> Any:
        """RPC with one reconnect attempt on transport failure."""
        if self._client is None:
            self._connect()
        assert self._client is not None
        try:
            return self._client.call(method, params, timeout=timeout or self._call_timeout)
        except PipeClientError as exc:
            # Transport-level failure: try to re-establish once, then give up.
            try:
                if self._client is not None:
                    self._client.close()
            except Exception:
                pass
            self._client = None
            if self._proc is not None and self._proc.poll() is not None:
                raise NativeBackendError(
                    f"Native runtime died (code {self._proc.returncode}): {exc}"
                ) from exc
            self._connect()
            try:
                assert self._client is not None
                return self._client.call(method, params, timeout=timeout or self._call_timeout)
            except PipeClientError as exc2:
                raise NativeBackendError(f"Native RPC '{method}' failed: {exc2}") from exc2

    # ---- typed operations ------------------------------------------------------------------

    def ping(self) -> dict:
        return self.call("ping")

    def server_info(self) -> dict:
        return self.call("server_info")

    def list_windows(self, include_invisible: bool = False) -> list[dict]:
        return self.call("list_windows", {"include_invisible": include_invisible})

    def cursor_position(self) -> tuple[int, int]:
        data = self.call("cursor_position")
        return int(data["x"]), int(data["y"])

    def mouse_move(self, x: int, y: int) -> None:
        self.call("mouse_move", {"x": int(x), "y": int(y)})

    def mouse_click(self, button: str = "left", x: Optional[int] = None,
                    y: Optional[int] = None, double: bool = False) -> None:
        params: dict[str, Any] = {"button": button, "double": double}
        if x is not None:
            params["x"] = int(x)
        if y is not None:
            params["y"] = int(y)
        self.call("mouse_click", params)

    def mouse_scroll(self, amount: int = 3, horizontal: bool = False) -> None:
        self.call("mouse_scroll", {"amount": int(amount), "horizontal": horizontal})

    def key_tap(self, key: str) -> None:
        self.call("key_tap", {"vk": _vk(key)})

    def key_combo(self, keys: list[str]) -> None:
        self.call("key_combo", {"vks": [_vk(k) for k in keys]})

    def type_text(self, text: str) -> None:
        self.call("type_text", {"text": text})

    def clipboard_read(self) -> str:
        data = self.call("clipboard_read")
        return str(data.get("text", ""))

    def clipboard_write(self, text: str) -> None:
        self.call("clipboard_write", {"text": text})

    def clipboard_clear(self) -> None:
        self.call("clipboard_clear")

    def launch_process(self, command: str, args: Optional[list[str]] = None,
                       cwd: Optional[str] = None, hidden: Optional[bool] = None) -> int:
        params: dict[str, Any] = {"command": command}
        if args:
            params["args"] = [str(a) for a in args]
        if cwd:
            params["cwd"] = cwd
        if hidden is not None:
            params["hidden"] = bool(hidden)
        data = self.call("launch_process", params)
        return int(data.get("pid", 0))

    def terminate_process(self, pid: int) -> bool:
        data = self.call("terminate_process", {"pid": int(pid)})
        return bool(data.get("ok", False))