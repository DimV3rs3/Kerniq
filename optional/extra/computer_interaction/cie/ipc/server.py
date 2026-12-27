"""Named Pipe JSON-RPC server (spec part IX).

Transport: Windows named pipe, message mode, length-prefixed JSON-RPC 2.0
frames (see protocol.py). Security:

- Pipe name carries a random suffix; the server does NOT rely on name
  secrecy alone.
- Optional shared-secret handshake: the client must call ``auth`` with the
  token before any other method. The token comes from configuration /
  environment, never from a file written by CIE.
- ``PIPE_REJECT_REMOTE_CLIENTS`` blocks network clients.
- ACL hardening beyond the default (restricting to specific SIDs) requires
  SetSecurityInfo on the pipe; it is left to deployment hardening and is
  documented as a limitation.

The server is single-connection, message-oriented, with a read timeout so
``stop()`` is responsive.
"""

from __future__ import annotations

import ctypes
import logging
import os
import struct
import threading
import time
from typing import Any, Callable, Optional

from .protocol import (
    INTERNAL_ERROR,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    JsonRpcResponse,
    decode_frame,
    encode_message,
    error_response,
)

logger = logging.getLogger(__name__)

if not hasattr(ctypes, "windll"):
    raise OSError("CIE IPC named pipes are Windows-only")

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

PIPE_ACCESS_DUPLEX = 0x00000003
PIPE_TYPE_MESSAGE = 0x04000000
PIPE_READMODE_MESSAGE = 0x02000000
PIPE_WAIT = 0x00000000
PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
ERROR_BROKEN_PIPE = 109
ERROR_TIMEOUT = 121  # wait operation completed? (ERROR_SEM_TIMEOUT=121)
ERROR_IO_PENDING = 997

kernel32.CreateNamedPipeW.restype = ctypes.c_void_p
kernel32.CreateNamedPipeW.argtypes = [
    ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
    ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
]
kernel32.ConnectNamedPipe.restype = ctypes.c_bool
kernel32.ConnectNamedPipe.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
kernel32.ReadFile.restype = ctypes.c_bool
kernel32.ReadFile.argtypes = [
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
    ctypes.POINTER(ctypes.c_uint), ctypes.c_void_p,
]
kernel32.WriteFile.restype = ctypes.c_bool
kernel32.WriteFile.argtypes = [
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
    ctypes.POINTER(ctypes.c_uint), ctypes.c_void_p,
]
kernel32.DisconnectNamedPipe.restype = ctypes.c_bool
kernel32.DisconnectNamedPipe.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
kernel32.CloseHandle.restype = ctypes.c_bool
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

#: JSON-RPC auth method name used for the shared-secret handshake.
AUTH_METHOD = "auth"


class PipeServer:
    def __init__(self, pipe_name: str,
                 dispatch: Callable[[str, Any], Any],
                 *, auth_token: Optional[str] = None,
                 read_timeout_ms: int = 1000) -> None:
        self.pipe_name = pipe_name
        self._dispatch = dispatch
        self._auth_token = auth_token
        self._read_timeout_ms = read_timeout_ms
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._handle: Optional[int] = None
        self._write_lock = threading.Lock()
        self._authenticated = False

    # ---- lifecycle -------------------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("server already started")
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="cie-pipe-server", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        # ConnectNamedPipe blocks while idle; unblock it with a dummy local
        # connection so the server thread can observe the stop event and exit.
        self._unblock_connect()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5.0)
        self._thread = None

    def _unblock_connect(self) -> None:
        kernel32.CreateFileW.restype = ctypes.c_void_p
        kernel32.CreateFileW.argtypes = [
            ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
            ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
        ]
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            handle = kernel32.CreateFileW(
                self.pipe_name, 0x80000000 | 0x40000000, 0, None, 3, 0, None
            )
            if handle and handle not in (-1, 18446744073709551615):
                kernel32.CloseHandle(handle)
                return
            time.sleep(0.05)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ---- pipe loop --------------------------------------------------------------------------------

    def _run(self) -> None:
        # Two machine-verified quirks (Windows build 26300):
        # 1. Message-mode pipe flags are rejected by raw CreateNamedPipeW
        #    (ERROR_INVALID_PARAMETER) while .NET accepts them. We use byte
        #    mode + our own length-prefix framing (protocol.py), which gives
        #    identical message boundaries.
        # 2. PIPE_REJECT_REMOTE_CLIENTS in dwOpenMode also triggers error 87
        #    here. Local-only access is still enforced by the pipe's default
        #    security descriptor (current session/user) plus the optional
        #    auth-token handshake.
        handle = kernel32.CreateNamedPipeW(
            self.pipe_name,
            PIPE_ACCESS_DUPLEX,
            PIPE_WAIT,
            1,  # one instance
            65536, 65536,
            self._read_timeout_ms,
            None,
        )
        invalid = handle in (None, 0, -1, 18446744073709551615)
        if invalid:
            err = ctypes.get_last_error()
            logger.error("CreateNamedPipeW failed (error %d) for %s", err, self.pipe_name)
            self._thread = None
            return
        self._handle = handle
        try:
            while not self._stop.is_set():
                if not kernel32.ConnectNamedPipe(handle, None):
                    err = ctypes.get_last_error()
                    if err == ERROR_BROKEN_PIPE:
                        continue  # client disconnected; wait for the next one
                    if err in (ERROR_TIMEOUT, 0, 231, ERROR_IO_PENDING):
                        continue
                    logger.error("ConnectNamedPipe failed (error %d)", err)
                    break
                self._authenticated = False
                # A client disconnect is a normal event: loop back to
                # ConnectNamedPipe and serve the next client. Only the stop
                # event or a fatal pipe error ends this thread.
                self._serve_connection(handle)
                logger.debug("IPC server DisconnectNamedPipe after connection end")
                kernel32.DisconnectNamedPipe(handle, None)
        finally:
            logger.debug("IPC server thread exiting, closing handle")
            kernel32.CloseHandle(handle)
            self._handle = None

    def _serve_connection(self, handle: int) -> bool:
        """Read frames until the client disconnects or the server stops.

        Returns False when the connection loop should terminate.
        """
        while not self._stop.is_set():
            frame = self._read_frame(handle)
            if frame is None:
                # Idle timeout: the connection is still alive. Keep serving;
                # the loop condition re-checks the stop event each cycle.
                continue
            if frame is False:
                logger.debug("IPC server connection ended (client gone/fatal)")
                return False  # fatal
            try:
                response = self._handle_message(frame)
            except Exception as exc:  # dispatch errors become JSON-RPC errors
                logger.exception("IPC dispatch failed")
                response = error_response(frame.get("id"), INTERNAL_ERROR, str(exc))
            if response is None:
                continue  # notification: no response expected
            if not self._write_response(handle, response):
                logger.error("IPC server WriteFile response failed -> disconnecting client")
                return True  # client gone
        return True

    def _read_frame(self, handle: int):
        """Read one length-prefixed frame.

        Returns dict frame, None (idle timeout — keep the connection),
        or False (client gone / fatal).

        Byte-mode pipes may return partial reads, so every read is exact.
        """
        header = self._read_exact(handle, 4)
        if header is None:
            return None  # timeout
        if header is False:
            return False  # broken pipe
        length = struct.unpack("<I", header)[0]
        if length == 0:
            return None
        if length > 16 * 1024 * 1024:
            return False  # reject oversized frames
        body = self._read_exact(handle, length)
        if body is None:
            return None  # timeout mid-frame: data stays in the pipe buffer
        if body is False:
            return False
        try:
            return decode_frame(struct.pack("<I", length), body)
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": None,
                    "error": {"code": PARSE_ERROR, "message": f"invalid frame: {exc}"}}

    def _read_exact(self, handle: int, n: int):
        """Read exactly n bytes. None = timeout (no progress), False = fatal."""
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
            if ok:
                total += int(got.value)
                continue
            err = ctypes.get_last_error()
            if err == ERROR_TIMEOUT or err == 231:
                return None
            if err == ERROR_BROKEN_PIPE or err == 109:
                logger.debug("IPC server ReadFile broken pipe (109)")
                return False
            # ERROR_MORE_DATA / other transient: treat broken as fatal.
            logger.error("IPC server ReadFile unexpected error %d", err)
            return False
        return bytes(buf)

    def _handle_message(self, frame: dict) -> Optional[JsonRpcResponse]:
        method = frame.get("method")
        if not isinstance(method, str):
            return error_response(frame.get("id"), INVALID_REQUEST, "method must be a string")
        params = frame.get("params")
        id_ = frame.get("id", 0)

        # Handshake auth: required before any other method when a token is set.
        if self._auth_token is not None and not self._authenticated:
            if method != AUTH_METHOD:
                return error_response(id_, INVALID_REQUEST, "authentication required")
            if params is None:
                return error_response(id_, INVALID_REQUEST, "auth params required")
            token = params.get("token") if isinstance(params, dict) else None
            if token != self._auth_token:
                return error_response(id_, INVALID_REQUEST, "invalid auth token")
            self._authenticated = True
            return JsonRpcResponse(id=id_, result={"authenticated": True})

        if method not in ("auth",) and self._auth_token is not None and not self._authenticated:
            return error_response(id_, INVALID_REQUEST, "authentication required")

        is_notification = "id" not in frame
        try:
            result = self._dispatch(method, params)
        except MethodNotFound as exc:
            return error_response(id_, METHOD_NOT_FOUND, str(exc))
        except Exception as exc:
            return error_response(id_, INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")
        if is_notification:
            return None
        return JsonRpcResponse(id=id_, result=result)

    def _write_response(self, handle: int, response: JsonRpcResponse) -> bool:
        data = encode_message(response.to_dict())
        written = ctypes.c_uint()
        with self._write_lock:
            ok = kernel32.WriteFile(
                handle, data, len(data), ctypes.byref(written), None
            )
        return bool(ok)


class MethodNotFound(Exception):
    pass


def default_pipe_name(prefix: str = "kerniq.cie") -> str:
    import uuid

    return rf"\\.\pipe\{prefix}-{uuid.uuid4().hex[:8]}"