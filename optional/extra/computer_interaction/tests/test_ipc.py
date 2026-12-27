"""Tests: IPC named pipe server/client (JSON-RPC 2.0)."""

import sys
import threading
import time
from typing import Optional

import pytest

if sys.platform != "win32":
    pytest.skip("Windows-only", allow_module_level=True)

from cie.ipc.client import PipeClient, PipeClientError
from cie.ipc.protocol import (
    METHOD_NOT_FOUND,
    encode_message,
    decode_frame,
    ProtocolError,
)
from cie.ipc.server import MethodNotFound, PipeServer, default_pipe_name


def _echo(method, params):
    if method == "echo":
        return params
    if method == "boom":
        raise ValueError("intentional")
    raise MethodNotFound(f"unknown method: {method}")


@pytest.fixture()
def server():
    srv = PipeServer(default_pipe_name(), _echo)
    srv.start()
    deadline = time.monotonic() + 5
    while not srv.running and time.monotonic() < deadline:
        time.sleep(0.05)
    yield srv
    srv.stop()


def _pipe_name_of(server) -> str:
    # The server uses a generated name; tests recreate it deterministically.
    return server.pipe_name


def _connect(client, attempts=6, delay=0.25):
    """Connect with retries: under full-suite load the pipe server thread may
    not be scheduled immediately; transient connect failures must not flake."""
    last: Optional[PipeClientError] = None
    for _ in range(attempts):
        try:
            client.connect()
            return
        except PipeClientError as exc:
            last = exc
            time.sleep(delay)
    assert last is not None
    raise last


def test_roundtrip(server):
    client = PipeClient(server.pipe_name, connect_timeout=5)
    _connect(client)
    try:
        assert client.call("echo", {"hello": "world"}) == {"hello": "world"}
        assert client.call("echo", [1, 2, 3]) == [1, 2, 3]
    finally:
        client.close()


def test_method_not_found(server):
    client = PipeClient(server.pipe_name)
    _connect(client)
    try:
        with pytest.raises(PipeClientError) as exc_info:
            client.call("no_such_method")
        assert str(METHOD_NOT_FOUND) in str(exc_info.value) or "unknown method" in str(exc_info.value)
    finally:
        client.close()


def test_server_exception_becomes_rpc_error(server):
    client = PipeClient(server.pipe_name)
    _connect(client)
    try:
        with pytest.raises(PipeClientError):
            client.call("boom")
    finally:
        client.close()


def test_auth_required(server):
    token = "test-token-123"
    srv = PipeServer(default_pipe_name(), _echo, auth_token=token)
    srv.start()
    time.sleep(0.3)
    try:
        # Unauthenticated client is rejected.
        client = PipeClient(srv.pipe_name)
        _connect(client)
        try:
            with pytest.raises(PipeClientError):
                client.call("echo", {"x": 1})
        finally:
            client.close()
        # Authenticated client works.
        good = PipeClient(srv.pipe_name, auth_token=token)
        _connect(good)
        try:
            assert good.call("echo", {"ok": True}) == {"ok": True}
        finally:
            good.close()
        # Wrong token is rejected: the handshake fails during connect().
        bad = PipeClient(srv.pipe_name, auth_token="wrong")
        with pytest.raises(PipeClientError):
            bad.connect()
        try:
            bad.close()
        except Exception:
            pass
    finally:
        srv.stop()


def test_connect_timeout_for_missing_pipe():
    client = PipeClient(r"\\.\pipe\kerniq.cie-nonexistent-pipe-test",
                        connect_timeout=0.5)
    with pytest.raises(PipeClientError):
        client.connect()


def test_protocol_frame_roundtrip():
    msg = {"jsonrpc": "2.0", "method": "x", "id": 1}
    data = encode_message(msg)
    header, body = data[:4], data[4:]
    assert decode_frame(header, body) == msg


def test_protocol_rejects_oversize():
    with pytest.raises(ProtocolError):
        encode_message({"data": "x" * (17 * 1024 * 1024)})


def test_server_stop_is_clean(server):
    client = PipeClient(server.pipe_name)
    _connect(client)
    try:
        assert client.call("echo", 1) == 1
    finally:
        client.close()
    server.stop()
    assert not server.running