"""SSH Connector plugin for Kerniq.

A CLI SSH connector with locally stored credentials and tunnels:

* ``ssh_exec``         – one command over a fresh connection (connect, exec, close).
* ``ssh_tunnel_open``  – open a persistent tunnel (no parameters; credentials come
                         from the local config).
* ``ssh_tunnel_list``  – list tunnels and their status.
* ``ssh_tunnel_close`` – close a tunnel by id.
* ``ssh_tunnel_exec``  – run a command inside an existing tunnel.

Configuration (host, port, user, password) is edited in Settings → Plugins →
SSH Connector and stored locally in ``config.json`` next to this file. The
password is sealed before it is written: DPAPI on Windows, a local key
``<state>/ssh_connector.key`` elsewhere. The model never sees the address,
login, or password – it only opens tunnels and sends commands.

Command timeouts apply to execution on the server, not to the connection.
"""

from __future__ import annotations

import base64
import ctypes as _ct
import hashlib
import hmac
import importlib.util
import json
import os
import secrets
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Optional

# --- paramiko (optional, required at runtime) --------------------------------
try:
    import paramiko  # type: ignore
except ImportError:  # pragma: no cover
    paramiko = None  # type: ignore

# --- Kerniq imports -----------------------------------------------------------
try:
    from Kerniq.plugins.base import Plugin, PluginContext
    from Kerniq.plugins.manifest import PluginManifest
    from Kerniq.interfaces.tools import Tool, ToolResult
    from Kerniq.interfaces.settings_schema import (
        SettingsSchema, SettingField, SettingType,
    )
except ImportError:  # pragma: no cover – standalone fallback
    class Plugin:  # type: ignore
        pass

    class PluginContext:  # type: ignore
        def __init__(self):
            self.logger = None

    class PluginManifest:  # type: ignore
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

    class Tool:  # type: ignore
        tool_id = ""
        name = ""
        description = ""
        input_schema: Dict[str, Any] = {}

        async def execute(self, arguments, context):
            raise NotImplementedError

    class ToolResult:  # type: ignore
        def __init__(self, tool_call_id="", tool_id="", status="", success=False,
                     output=None, error=None, human_readable=""):
            self.tool_call_id = tool_call_id
            self.tool_id = tool_id
            self.status = status
            self.success = success
            self.output = output
            self.error = error
            self.human_readable = human_readable

    class SettingsSchema:  # type: ignore
        def __init__(self, **kwargs):
            self.component_id = kwargs.get("component_id")
            self.component_type = kwargs.get("component_type")
            self.title = kwargs.get("title")
            self.fields = kwargs.get("fields", [])

    class SettingField:  # type: ignore
        def __init__(self, **kwargs):
            self.key = kwargs.get("key")
            self.label = kwargs.get("label")
            self.type = kwargs.get("type")
            self.default = kwargs.get("default")
            self.description = kwargs.get("description", "")

    class SettingType:  # type: ignore
        STRING = "string"
        INT = "int"
        BOOL = "bool"


# --------------------------------------------------------------------------- #
#  Secret sealing (DPAPI on Windows, local key elsewhere)
# --------------------------------------------------------------------------- #

_ENTROPY = b"ssh-connector"


def _chmod_secret(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _key_path(state: Path) -> Path:
    return Path(state) / "ssh_connector.key"


def _local_key(state: Path) -> bytes:
    path = _key_path(state)
    if path.is_file():
        raw = path.read_bytes()
        if len(raw) >= 32:
            return raw[:32]
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = secrets.token_bytes(32)
    path.write_bytes(raw)
    _chmod_secret(path)
    return raw


def _keystream(key: bytes, nonce: bytes, size: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < size:
        block = hmac.new(
            key, b"sshstream" + nonce + counter.to_bytes(4, "big"), hashlib.sha256
        ).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:size])


def _seal_local(state: Path, secret: str) -> str:
    key = _local_key(state)
    nonce = secrets.token_bytes(16)
    body = secret.encode("utf-8")
    cipher = bytes(a ^ b for a, b in zip(body, _keystream(key, nonce, len(body))))
    tag = hmac.new(key, b"ssh" + nonce + cipher, hashlib.sha256).digest()
    return "v1:" + base64.b64encode(nonce + tag + cipher).decode("ascii")


def _open_local(state: Path, token: str) -> str:
    try:
        raw = base64.b64decode(token[3:], validate=True)
    except Exception as exc:
        raise ValueError("The saved SSH password is damaged.") from exc
    if len(raw) < 48:
        raise ValueError("The saved SSH password is damaged.")
    nonce, tag, cipher = raw[:16], raw[16:48], raw[48:]
    key = _local_key(state)
    expect = hmac.new(key, b"ssh" + nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expect):
        raise ValueError("The saved SSH password cannot be opened on this computer.")
    body = bytes(a ^ b for a, b in zip(cipher, _keystream(key, nonce, len(cipher))))
    return body.decode("utf-8")


class _Blob(_ct.Structure):
    _fields_ = [("cbData", _ct.c_ulong), ("pbData", _ct.POINTER(_ct.c_char))]


def _fill_blob(data: bytes):
    buf = _ct.create_string_buffer(data)
    blob = _Blob()
    blob.cbData = len(data)
    blob.pbData = _ct.cast(buf, _ct.POINTER(_ct.c_char))
    return blob, buf


def _dpapi_call(name: str):
    fn = getattr(_ct.windll.crypt32, name)
    fn.argtypes = [
        _ct.POINTER(_Blob),
        _ct.c_wchar_p,
        _ct.POINTER(_Blob),
        _ct.c_void_p,
        _ct.c_void_p,
        _ct.c_ulong,
        _ct.POINTER(_Blob),
    ]
    fn.restype = _ct.c_int
    return fn


def _local_free(pointer) -> None:
    free = _ct.windll.kernel32.LocalFree
    free.argtypes = [_ct.c_void_p]
    free.restype = _ct.c_void_p
    free(pointer)


def _dpapi_protect(secret: bytes) -> bytes:
    data, hold_data = _fill_blob(secret)
    entropy, hold_entropy = _fill_blob(_ENTROPY)
    out = _Blob()
    ok = _dpapi_call("CryptProtectData")(
        _ct.byref(data), None, _ct.byref(entropy), None, None, 0, _ct.byref(out),
    )
    if not ok:
        raise OSError("The SSH password could not be sealed.")
    try:
        return _ct.string_at(out.pbData, out.cbData)
    finally:
        _local_free(out.pbData)
        del hold_data, hold_entropy


def _dpapi_unprotect(blob: bytes) -> bytes:
    data, hold_data = _fill_blob(blob)
    entropy, hold_entropy = _fill_blob(_ENTROPY)
    out = _Blob()
    ok = _dpapi_call("CryptUnprotectData")(
        _ct.byref(data), None, _ct.byref(entropy), None, None, 0, _ct.byref(out),
    )
    if not ok:
        raise OSError("The saved SSH password cannot be opened on this computer.")
    try:
        return _ct.string_at(out.pbData, out.cbData)
    finally:
        _local_free(out.pbData)
        del hold_data, hold_entropy


def seal_password(state: Path, secret: str) -> str:
    """Seal the password before writing it to disk."""
    if not secret:
        return ""
    if sys.platform == "win32":
        try:
            sealed = _dpapi_protect(secret.encode("utf-8"))
            return "dpapi:" + base64.b64encode(sealed).decode("ascii")
        except Exception:
            pass
    return _seal_local(state, secret)


def open_password(state: Path, token: str) -> str:
    """Reverse of seal_password; tolerates legacy plaintext tokens."""
    token = str(token or "")
    if not token:
        return ""
    if token.startswith("dpapi:"):
        if sys.platform != "win32":
            raise ValueError("The password was sealed on Windows and cannot be opened here.")
        return _dpapi_unprotect(base64.b64decode(token[6:])).decode("utf-8")
    if token.startswith("v1:"):
        return _open_local(state, token)
    return token  # legacy plaintext


# --------------------------------------------------------------------------- #
#  Config
# --------------------------------------------------------------------------- #

@dataclass
class SSHConfig:
    """Connection settings; the password lives here in memory, sealed on disk."""

    host: str = ""
    port: int = 22
    user: str = ""
    password: str = ""

    def is_complete(self) -> bool:
        return bool(self.host) and bool(self.user)

    @classmethod
    def load(cls, path: Path, state: Path) -> "SSHConfig":
        cfg = cls()
        if not path.is_file():
            return cfg
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return cfg
        cfg.host = str(raw.get("host") or "").strip()
        cfg.port = int(raw.get("port") or 22)
        cfg.user = str(raw.get("user") or "").strip()
        try:
            cfg.password = open_password(state, str(raw.get("password_enc") or ""))
        except Exception:
            cfg.password = ""
        return cfg

    def save(self, path: Path, state: Path) -> None:
        raw = {
            "host": self.host,
            "port": self.port,
            "user": self.user,
            "password_enc": seal_password(state, self.password),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


@dataclass
class TunnelSession:
    """One persistent SSH connection (tunnel) kept alive between commands."""

    tunnel_id: str
    client: Any
    created_at: float
    last_used: Optional[float] = None
    last_command: Optional[str] = None
    last_output: Optional[str] = None
    status: str = "active"

    def is_active(self) -> bool:
        try:
            transport = self.client.get_transport()
            return bool(transport and transport.is_active())
        except Exception:
            return False

    def run(self, command: str, timeout: float) -> str:
        # timeout applies to execution on the server, connection is already up
        stdin, stdout, stderr = self.client.exec_command(command, timeout=timeout)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        self.last_used = time.time()
        self.last_command = command
        self.last_output = (out + err)[-4000:]
        return out + err

# --------------------------------------------------------------------------- #
#  Plugin
# --------------------------------------------------------------------------- #

class SSHConnectorPlugin(Plugin):
    """SSH Connector: credentials in local config, tunnels for the agent."""

    PLUGIN_ID = "ssh_connector"

    def __init__(self) -> None:
        self._manifest_obj: Optional[PluginManifest] = None
        self._context: Optional[PluginContext] = None
        self._config = SSHConfig()
        self._sessions: Dict[str, TunnelSession] = {}
        self._lock = Lock()
        self._counter = 0

    # -- manifest ---------------------------------------------------------- #

    @property
    def manifest(self) -> PluginManifest:
        if not self._manifest_obj:
            self._manifest_obj = PluginManifest(
                plugin_id=self.PLUGIN_ID,
                name="SSH Connector",
                version="0.1.1",
                api_version="1.0",
                entry_point="main.PluginImpl",
                description="CLI SSH connector with encrypted credentials and tunnels.",
                capabilities=["tools"],
            )
        return self._manifest_obj

    # -- paths -------------------------------------------------------------- #

    @staticmethod
    def _config_path() -> Path:
        return Path(__file__).resolve().parent / "config.json"

    def _state_dir(self) -> Path:
        try:
            return Path(self._context.config.storage.state_dir)
        except Exception:
            try:
                from Kerniq.settings.loader import SettingsProvider

                return Path(SettingsProvider().config.storage.state_dir)
            except Exception:
                return Path(__file__).resolve().parent / "state"

    def _save_config(self) -> None:
        self._config.save(self._config_path(), self._state_dir())

    # -- lifecycle ---------------------------------------------------------- #

    async def initialize(self, context: PluginContext) -> bool:
        self._context = context
        config_path = self._config_path()
        state = self._state_dir()

        # 1) local config file (host, port, user, sealed password)
        self._config = SSHConfig.load(config_path, state)

        # 2) overlay values already saved in the settings store
        self._overlay_saved_settings()
        self._save_config()

        # 3) tools
        tools_mod = self._load_tools_module()
        for tool in tools_mod.create_tools(self):
            context.register_tool(tool, expose_to_agent=True)

        logger = getattr(context, "logger", None)
        if logger is not None:
            logger.info(
                "SSH Connector initialized (host=%s port=%s user=%s tunnels=%d)",
                self._config.host or "-", self._config.port, self._config.user or "-",
                len(self._sessions),
            )
        return True

    def _overlay_saved_settings(self) -> None:
        try:
            from Kerniq.settings.component_store import ComponentSettingsStore

            state_dir = Path(self._context.config.storage.state_dir)
            values = ComponentSettingsStore(state_dir).load("plugin", self.PLUGIN_ID)
        except Exception:
            return
        if values.get("host"):
            self._config.host = str(values["host"]).strip()
        if values.get("port"):
            self._config.port = int(values["port"])
        if values.get("user"):
            self._config.user = str(values["user"]).strip()
        password = str(values.get("password") or "")
        if password:
            self._config.password = password

    @staticmethod
    def _load_tools_module():
        tools_path = Path(__file__).resolve().parent / "tools" / "__init__.py"
        spec = importlib.util.spec_from_file_location("ssh_connector_tools", tools_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    async def shutdown(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            try:
                session.client.close()
            except Exception:
                pass

    # -- settings (UI) -------------------------------------------------------- #

    def settings_schema(self):
        cfg = self._config
        return SettingsSchema(
            component_id=self.PLUGIN_ID,
            component_type="plugin",
            title="SSH Connector",
            fields=[
                SettingField(
                    key="host",
                    label="Server",
                    type=SettingType.STRING,
                    default=cfg.host,
                    description="Address of the SSH server, e.g. 192.168.3.100.",
                ),
                SettingField(
                    key="port",
                    label="Port",
                    type=SettingType.INT,
                    default=cfg.port,
                    minimum=1,
                    maximum=65535,
                    description="Port of sshd, e.g. 64213.",
                ),
                SettingField(
                    key="user",
                    label="Login",
                    type=SettingType.STRING,
                    default=cfg.user,
                    description="Username the server expects, e.g. dimverse.",
                ),
                SettingField(
                    key="password",
                    label="Password",
                    type=SettingType.STRING,
                    default="",
                    description="Password for the login. Sealed on disk (DPAPI on Windows, local key elsewhere).",
                ),
            ],
        )

    def apply_settings(self, values: Dict[str, Any]) -> None:
        if not values:
            return
        changed = False
        if values.get("host") is not None:
            self._config.host = str(values["host"]).strip()
            changed = True
        if values.get("port") is not None:
            self._config.port = int(values["port"])
            changed = True
        if values.get("user") is not None:
            self._config.user = str(values["user"]).strip()
            changed = True
        password = str(values.get("password") or "")
        if password:
            self._config.password = password
            changed = True
        if changed:
            self._save_config()

    # -- SSH plumbing --------------------------------------------------------- #

    def _connect(self) -> Any:
        if paramiko is None:
            raise RuntimeError(
                "paramiko is required: pip install paramiko"
            )
        cfg = self._config
        if not cfg.is_complete():
            raise RuntimeError(
                "SSH Connector is not configured: open Settings → Plugins → "
                "SSH Connector and set server, port, login and password."
            )
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            hostname=cfg.host,
            port=cfg.port,
            username=cfg.user,
            password=cfg.password or None,
            timeout=30,
            banner_timeout=30,
            auth_timeout=30,
            allow_agent=False,
            look_for_keys=False,
        )
        return client

    # -- tunnels ---------------------------------------------------------------- #

    def open_tunnel(self) -> str:
        client = self._connect()
        with self._lock:
            self._counter += 1
            tunnel_id = f"t{self._counter}-{uuid.uuid4().hex[:8]}"
            self._sessions[tunnel_id] = TunnelSession(
                tunnel_id=tunnel_id, client=client, created_at=time.time()
            )
        return tunnel_id

    def close_tunnel(self, tunnel_id: str) -> bool:
        with self._lock:
            session = self._sessions.pop(tunnel_id, None)
        if session is None:
            return False
        try:
            session.client.close()
        except Exception:
            pass
        return True

    def list_tunnels(self) -> List[Dict[str, Any]]:
        with self._lock:
            sessions = list(self._sessions.values())
        result = []
        for session in sessions:
            result.append(
                {
                    "id": session.tunnel_id,
                    "status": "active" if session.is_active() else "closed",
                    "created_at": session.created_at,
                    "last_used": session.last_used,
                    "last_command": session.last_command,
                    "last_output": session.last_output,
                }
            )
        return result

    def exec_in_tunnel(self, tunnel_id: str, command: str, timeout: float = 60) -> str:
        with self._lock:
            session = self._sessions.get(tunnel_id)
        if session is None:
            raise KeyError(
                f"Tunnel '{tunnel_id}' not found. List tunnels with ssh_tunnel_list."
            )
        return session.run(command, timeout=timeout)

    def exec_once(self, command: str, timeout: float = 60) -> str:
        """Fresh connection, execute, close – in all cases."""
        client = self._connect()
        try:
            stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
            out = stdout.read().decode("utf-8", errors="replace")
            err = stderr.read().decode("utf-8", errors="replace")
            return out + err
        finally:
            client.close()

# Alias used by the plugin manager
PluginImpl = SSHConnectorPlugin
