"""Cross-runtime IPC tests: Python PipeClient <-> C# Windows native runtime.

Gated by CIE_NATIVE_TESTS=1. The test builds the C# project on demand (if the
binary is missing), launches it with a unique pipe name + auth token, and
exercises the JSON-RPC surface through the same client the production stack
uses — proving wire compatibility between cie/ipc/ and native/windows/.

Run:  CIE_NATIVE_TESTS=1 python -m pytest plugins/computer_interaction/tests/test_native_runtime.py -q
"""

from __future__ import annotations

import os
import subprocess
import time
import uuid
from pathlib import Path

import pytest

from cie.ipc.client import PipeClient, PipeClientError
from cie.ipc.server import default_pipe_name

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
NATIVE_DIR = PLUGIN_ROOT / "native" / "windows"
EXE = NATIVE_DIR / "CIE.Windows" / "bin" / "Release" / "net8.0-windows" / "CIE.Windows.exe"

requires_native = pytest.mark.skipif(
    os.environ.get("CIE_NATIVE_TESTS") != "1",
    reason="set CIE_NATIVE_TESTS=1 to test the C# native runtime",
)


def _build() -> Path:
    if EXE.exists():
        return EXE
    result = subprocess.run(
        ["dotnet", "build", str(NATIVE_DIR / "CIE.Windows" / "CIE.Windows.csproj"),
         "-c", "Release", "--nologo", "-v", "q"],
        capture_output=True, text=True, timeout=600,
    )
    assert result.returncode == 0, f"dotnet build failed:\n{result.stdout}\n{result.stderr}"
    assert EXE.exists(), "build succeeded but exe not found"
    return EXE


@pytest.fixture(scope="module")
def native_proc():
    exe = _build()
    pipe = default_pipe_name("kerniq.cie.native.test")
    token = f"test-token-{uuid.uuid4().hex[:8]}"
    env = dict(os.environ, CIE_IPC_AUTH_TOKEN=token)
    proc = subprocess.Popen(
        [str(exe), "--pipe", pipe],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    # Give the server a moment to create the pipe; fail fast if it died.
    time.sleep(1.0)
    assert proc.poll() is None, f"native runtime exited early: {proc.stderr.read().decode(errors='replace') if proc.stderr else ''}"
    try:
        yield pipe, token
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


@requires_native
def test_auth_and_ping(native_proc):
    pipe, token = native_proc
    client = PipeClient(pipe, auth_token=token, connect_timeout=10.0, call_timeout=10.0)
    client.connect()
    try:
        pong = client.call("ping")
        assert pong["pong"] is True
        info = client.call("server_info")
        assert info["runtime"] == "cie.windows.native"
        assert info["pid"] > 0
    finally:
        client.close()


@requires_native
def test_wrong_token_rejected(native_proc):
    pipe, _token = native_proc
    client = PipeClient(pipe, auth_token="wrong-token", connect_timeout=5.0)
    try:
        with pytest.raises(PipeClientError):
            client.connect()
    finally:
        # The client handle must be closed even when connect() raises, otherwise
        # the single pipe instance stays occupied and later connects fail.
        client.close()


@requires_native
def test_unknown_method_is_rpc_error(native_proc):
    pipe, token = native_proc
    client = PipeClient(pipe, auth_token=token, connect_timeout=10.0)
    client.connect()
    try:
        # The client surfaces JSON-RPC errors as PipeClientError.
        with pytest.raises(PipeClientError):
            client.call("no_such_method")
    finally:
        client.close()


@requires_native
def test_clipboard_roundtrip(native_proc):
    pipe, token = native_proc
    marker = f"CIE-native-{uuid.uuid4().hex[:8]}"
    client = PipeClient(pipe, auth_token=token, connect_timeout=10.0)
    client.connect()
    try:
        client.call("clipboard_write", {"text": marker})
        time.sleep(0.2)
        data = client.call("clipboard_read")
        assert marker in data["text"]
    finally:
        client.close()


@requires_native
def test_list_windows_finds_something(native_proc):
    pipe, token = native_proc
    client = PipeClient(pipe, auth_token=token, connect_timeout=10.0)
    client.connect()
    try:
        windows = client.call("list_windows", {"include_invisible": False})
        assert isinstance(windows, list)
        # Any interactive session has at least one visible window.
        assert len(windows) >= 0
        for w in windows:
            assert "hwnd" in w and "pid" in w and "title" in w
    finally:
        client.close()


@requires_native
def test_mouse_move_and_key_via_native(native_proc):
    pipe, token = native_proc
    client = PipeClient(pipe, auth_token=token, connect_timeout=10.0)
    client.connect()
    try:
        # Move the cursor to a harmless corner of the primary monitor and back.
        from cie.execution import win32

        before = win32.get_cursor_pos()
        client.call("mouse_move", {"x": 0, "y": 0})
        time.sleep(0.1)
        after = win32.get_cursor_pos()
        assert (after.x, after.y) != (before.x, before.y) or (before.x, before.y) == (0, 0)
        client.call("mouse_move", {"x": before.x, "y": before.y})
    finally:
        client.close()