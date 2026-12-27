"""JSON-RPC 2.0 protocol for CIE IPC (spec part IX).

Framing over the transport: each message is a JSON object encoded UTF-8,
preceded by a 4-byte little-endian length. Strict validation on receive;
unknown fields are rejected, missing required fields are errors.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from typing import Any, Optional

MAX_MESSAGE_SIZE = 16 * 1024 * 1024  # 16 MiB hard cap


class ProtocolError(Exception):
    pass


@dataclass
class JsonRpcRequest:
    method: str
    params: Any = None
    id: Any = 0

    def to_dict(self) -> dict[str, Any]:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": self.method, "id": self.id}
        if self.params is not None:
            msg["params"] = self.params
        return msg


@dataclass
class JsonRpcResponse:
    id: Any = 0
    result: Any = None
    error: Optional[dict[str, Any]] = None

    def to_dict(self) -> dict[str, Any]:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": self.id}
        if self.error is not None:
            msg["error"] = self.error
        else:
            msg["result"] = self.result
        return msg


@dataclass
class JsonRpcNotification:
    method: str
    params: Any = None

    def to_dict(self) -> dict[str, Any]:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": self.method}
        if self.params is not None:
            msg["params"] = self.params
        return msg


def encode_message(obj: dict[str, Any]) -> bytes:
    payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    if len(payload) > MAX_MESSAGE_SIZE:
        raise ProtocolError(f"message too large: {len(payload)} bytes")
    return struct.pack("<I", len(payload)) + payload


def decode_frame(header: bytes, body: bytes) -> dict[str, Any]:
    (length,) = struct.unpack("<I", header)
    if length > MAX_MESSAGE_SIZE:
        raise ProtocolError(f"declared length too large: {length}")
    if len(body) != length:
        raise ProtocolError(f"frame length mismatch: header {length}, body {len(body)}")
    try:
        obj = json.loads(body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ProtocolError(f"invalid JSON frame: {exc}") from exc
    if not isinstance(obj, dict):
        raise ProtocolError("frame is not a JSON object")
    return obj


def validate_response(obj: dict[str, Any]) -> JsonRpcResponse:
    if obj.get("jsonrpc") != "2.0":
        raise ProtocolError("missing jsonrpc 2.0 field")
    if "id" not in obj:
        raise ProtocolError("response missing id")
    if "error" in obj:
        err = obj["error"]
        if not isinstance(err, dict) or "code" not in err:
            raise ProtocolError("malformed error object")
        return JsonRpcResponse(id=obj["id"], error=err)
    if "result" not in obj:
        raise ProtocolError("response has neither result nor error")
    return JsonRpcResponse(id=obj["id"], result=obj.get("result"))


def error_response(id_: Any, code: int, message: str, data: Any = None) -> JsonRpcResponse:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return JsonRpcResponse(id=id_, error=err)


#: Standard JSON-RPC error codes plus CIE-specific range.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
CIE_EMERGENCY_STOP = -32000
CIE_PERMISSION_DENIED = -32001
CIE_TIMEOUT = -32002