"""Process executor (spec part 4.2, programmatic channel).

Launches applications and commands with timeouts. Process enumeration via
CreateToolhelp32Snapshot. Termination is classified HIGH_RISK by the risk
table and must pass the policy engine before reaching this module.
"""

from __future__ import annotations

import subprocess
import time
from typing import Any, Optional

from ..errors import CIEError, ProcessError
from ..contracts import ProcessInfo
from . import win32


class ProcessExecutor:
    def list_processes(self) -> list[ProcessInfo]:
        snapshot = win32.kernel32.CreateToolhelp32Snapshot(win32.TH32CS_SNAPPROCESS, 0)
        if snapshot == -1 or snapshot is None:
            raise ProcessError(f"CreateToolhelp32Snapshot failed (error {win32.last_error()})")
        results: list[ProcessInfo] = []
        try:
            entry = win32.PROCESSENTRY32W()
            entry.dwSize = win32.ctypes.sizeof(win32.PROCESSENTRY32W)
            ok = win32.kernel32.Process32FirstW(snapshot, win32.ctypes.byref(entry))
            while ok:
                results.append(ProcessInfo(pid=int(entry.th32ProcessID), name=entry.szExeFile or ""))
                entry.dwSize = win32.ctypes.sizeof(win32.PROCESSENTRY32W)
                ok = win32.kernel32.Process32NextW(snapshot, win32.ctypes.byref(entry))
        finally:
            win32.kernel32.CloseHandle(snapshot)
        # dedupe by pid keeping first occurrence
        seen: set[int] = set()
        unique: list[ProcessInfo] = []
        for p in results:
            if p.pid not in seen:
                seen.add(p.pid)
                unique.append(p)
        return unique

    def launch(self, command: str, args: Optional[list[str]] = None, *,
               cwd: Optional[str] = None, timeout: Optional[float] = None,
               shell: bool = False, hidden: Optional[bool] = None) -> subprocess.Popen:
        """Start a process without waiting. Caller tracks the Popen handle.

        ``hidden`` controls the child's window show state:
        - None: environment default (Kerniq core may hide child windows);
        - False: force a visible window (GUI apps for desktop automation);
        - True: force hidden + no console window.

        Kerniq core installs a process-wide ``subprocess.Popen`` patch that adds
        STARTF_USESHOWWINDOW/SW_HIDE to every child. It only adds a startupinfo
        when the caller did not provide one, so an explicit startupinfo here wins.
        """
        cmd: list[str] = [command] + list(args or [])
        kwargs: dict[str, Any] = {
            "cwd": cwd,
            "shell": shell,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if hidden is False:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 1  # SW_SHOWNORMAL
            kwargs["startupinfo"] = si
        elif hidden is True:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0  # SW_HIDE
            kwargs["startupinfo"] = si
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        try:
            return subprocess.Popen(cmd, **kwargs)
        except FileNotFoundError as exc:
            raise ProcessError(f"Command not found: {command}") from exc
        except OSError as exc:
            raise ProcessError(f"Failed to launch {command}: {exc}") from exc

    def run(self, command: str, args: Optional[list[str]] = None, *,
            cwd: Optional[str] = None, timeout: float = 30.0) -> tuple[int, str]:
        """Run a command to completion with a timeout. Returns (exit_code, stdout)."""
        cmd: list[str] = [command] + list(args or [])
        try:
            proc = subprocess.run(
                cmd,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=timeout,
                stdin=subprocess.DEVNULL,
            )
            out = (proc.stdout or "") + (proc.stderr or "")
            return proc.returncode, out.strip()
        except subprocess.TimeoutExpired as exc:
            raise CIEError(f"Command timed out after {timeout}s: {command}", code="TIMEOUT") from exc
        except FileNotFoundError as exc:
            raise ProcessError(f"Command not found: {command}") from exc
        except OSError as exc:
            raise ProcessError(f"Failed to run {command}: {exc}") from exc

    def is_running(self, pid: int) -> bool:
        for p in self.list_processes():
            if p.pid == pid:
                return True
        return False

    def terminate(self, pid: int, *, force: bool = False) -> bool:
        """Terminate by pid. HIGH_RISK — the engine must approve before calling."""
        import os
        import signal

        try:
            os.kill(pid, signal.SIGTERM if not force else signal.SIGKILL)
            return True
        except ProcessLookupError:
            return False
        except PermissionError as exc:
            raise ProcessError(f"No permission to terminate pid {pid}") from exc
        except OSError as exc:
            raise ProcessError(f"Failed to terminate pid {pid}: {exc}") from exc

    def wait_for_exit(self, pid: int, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.is_running(pid):
                return True
            time.sleep(0.1)
        return False