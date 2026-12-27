"""Named Pipe JSON-RPC client (spec part IX).

Blocking client with per-call timeouts. Used by the Python Runtime to talk to
a native Windows Runtime process (future C# backend) or to another CIE
instance. Authentication: when the server requires a token, the client performs
the ``auth`` handshake first.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from typing import Any, Callable, Optional

from .protocol import (
    INTERNAL_ERROR,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    JsonRpcRequest,
    decode_frame,
    encode_message,
)
from .server import (
    AUTH_METHOD,
    ERROR_BROKEN_PIPE,
    ERROR_TIMEOUT,
    kernel32,
)

logger = logging.getLogger(__name__)

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
FILE_FLAG_OVERLAPPED = 0x40000000

# 64-bit handles: without an explicit restype ctypes truncates them to c_int.
kernel32.CreateFileW.restype = ctypes.c_void_p
kernel32.CreateFileW.argtypes = [
    ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
    ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
]

_INVALID_HANDLES = (None, 0, -1, 18446744073709551615)


class PipeClientError(Exception):
    pass


class PipeClient:
    def __init__(self, pipe_name: str, *, auth_token: Optional[str] = None,
                 connect_timeout: float = 5.0, call_timeout: float = 30.0) -> None:
        self.pipe_name = pipe_name
        self._auth_token = auth_token
        self._connect_timeout = connect_timeout
        self._call_timeout = call_timeout
        self._handle: Optional[int] = None
        self._lock = threading.RLock()
        self._authenticated = False
        self._next_id = 1

    # ---- connection --------------------------------------------------------------------------

    def connect(self) -> None:
        if self._handle is not None:
            return
        deadline = time.monotonic() + self._connect_timeout
        handle = None
        while time.monotonic() < deadline:
            handle = kernel32.CreateFileW(
                self.pipe_name,
                GENERIC_READ | GENERIC_WRITE,
                0,
                None,
                OPEN_EXISTING,
                0,  # blocking mode
                None,
            )
            if handle not in _INVALID_HANDLES:
                break
            err = ctypes.get_last_error()
            if err == 2:  # ERROR_FILE_NOT_FOUND: pipe not created yet
                time.sleep(0.05)
                continue
            if err == 231:  # ERROR_PIPE_BUSY (shouldn't happen with 1 instance)
                time.sleep(0.05)
                continue
            raise PipeClientError(f"CreateFileW failed (Win32 error {err})")
        if handle in _INVALID_HANDLES:
            raise PipeClientError(
                f"Could not connect to {self.pipe_name} within {self._connect_timeout}s"
            )
        self._handle = handle
        if self._auth_token is not None:
            self._handshake()

    def _handshake(self) -> None:
        response = self._call_raw(AUTH_METHOD, {"token": self._auth_token})
        if isinstance(response, dict) and response.get("authenticated"):
            self._authenticated = True
        else:
            raise PipeClientError(f"IPC auth failed: {response}")

    def close(self) -> None:
        handle, self._handle = self._handle, None
        self._authenticated = False
        if handle:
            kernel32.CloseHandle(handle)

    def __enter__(self) -> "PipeClient":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- RPC ---------------------------------------------------------------------------------

    def call(self, method: str, params: Any = None,
             timeout: Optional[float] = None) -> Any:
        """Blocking request/response. Raises PipeClientError on transport failure."""
        with self._lock:
            return self._call_raw(method, params, timeout=timeout)

    def notify(self, method: str, params: Any = None) -> None:
        """Fire-and-forget notification (no id, no response expected)."""
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._write(encode_message(msg))

    def _call_raw(self, method: str, params: Any,
                   timeout: Optional[float] = None) -> Any:
        self.connect()
        with self._lock:
            id_ = self._next_id
            self._next_id += 1
            request = JsonRpcRequest(method=method, params=params, id=id_)
            self._write(encode_message(request.to_dict()))
            response = self._read(timeout or self._call_timeout)
        if response.get("jsonrpc") != "2.0":
            raise PipeClientError(f"malformed response: {response}")
        if "error" in response:
            err = response["error"]
            raise PipeClientError(
                f"RPC error {err.get('code')}: {err.get('message')}"
            )
        return response.get("result")

    def _write(self, data: bytes) -> None:
        handle = self._handle
        if not handle:
            raise PipeClientError("client is not connected")
        written = ctypes.c_uint()
        ok = kernel32.WriteFile(handle, data, len(data), ctypes.byref(written), None)
        if not ok:
            err = ctypes.get_last_error()
            self._handle = None
            logger.error("IPC client WriteFile failed (Win32 error %d) handle=%s", err, handle)
            raise PipeClientError(f"WriteFile failed (Win32 error {err})")

    def _read(self, timeout: float) -> dict[str, Any]:
        handle = self._handle
        if not handle:
            raise PipeClientError("client is not connected")
        # Byte-mode pipes may return partial reads; every read is exact.
        header = self._read_exact(handle, 4)
        if header is None:
            raise PipeClientError("client disconnected while reading header")
        length = int.from_bytes(header, "little")
        if length == 0 or length > 16 * 1024 * 1024:
            raise PipeClientError(f"invalid frame length: {length}")
        body = self._read_exact(handle, length)
        if body is None:
            raise PipeClientError("client disconnected while reading body")
        try:
            return decode_frame(header, body)
        except Exception as exc:
            raise PipeClientError(f"invalid frame: {exc}") from exc

    def _read_exact(self, handle: int, n: int) -> Optional[bytes]:
        buf = (ctypes.c_ubyte * n)()
        total = 0
        while total < n:
            got = ctypes.c_uint()
            ok = kernel32.ReadFile(
                handle,
                ctypes.cast(ctypes.addressof(buf) + total, ctypes.POINTER(ctypes.c_ubyte)),
                n - total,
                ctypes.byref(got),
                None,
            )
            if not ok:
                err = ctypes.get_last_error()
                logger.error("IPC client ReadFile failed (Win32 error %d) handle=%s", err, handle)
                self._handle = None
                raise PipeClientError(f"ReadFile failed (Win32 error {err})")
            total += int(got.value)
        return bytes(buf)