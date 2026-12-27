"""Observe a Kerniq process and write one JSONL file. Nothing here changes a result."""

from __future__ import annotations

import json
import logging
import os
import platform
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.0"
_LIMITS = {"compact": 800, "detailed": 4000, "full": 16000}
_CAP_BYTES = 64 * 1024 * 1024
_KEEP_WHEN_CAPPED = {
    "trace.session",
    "trace.capped",
    "trace.heartbeat",
    "trace.copied",
    "agent.end",
    "agent.error",
    "orchestrator.end",
    "orchestrator.error",
}
_SECRET_PARTS = ("password", "secret", "api_key", "apikey", "authorization", "credential")

STATE: dict[str, Any] = {
    "detail": "detailed",
    "limit": _LIMITS["detailed"],
    "path": None,
    "plugin_dir": None,
    "lock": threading.Lock(),
    "seq": 0,
    "bytes": 0,
    "capped": False,
    "counts": {},
    "recent": [],
    "hooked": False,
    "heartbeat": False,
    "handler": False,
}
_REAL_IMPORT = None
_LOCAL = threading.local()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _limit() -> int:
    try:
        return int(STATE.get("limit") or 4000)
    except (TypeError, ValueError):
        return 4000


def _text(value: Any, limit: int | None = None) -> str:
    raw = "" if value is None else str(value)
    cap = _limit() if limit is None else int(limit)
    if len(raw) <= cap:
        return raw
    hidden = len(raw) - cap
    mark = f"\n...[{hidden} chars omitted]...\n"
    keep = max(80, (cap - len(mark)) // 2)
    return raw[:keep] + mark + raw[-keep:]


def _secret_key(key: str) -> bool:
    low = key.lower().replace("-", "_")
    if low in ("max_tokens", "prompt_tokens", "completion_tokens", "total_tokens"):
        return False
    return any(part in low for part in _SECRET_PARTS) or low in ("token", "access_token", "refresh_token")


def _flags(text: str) -> dict[str, Any]:
    raw = text or ""
    low = raw.lower()
    return {
        "chars": len(raw),
        "host_os": "Host OS:" in raw,
        "powershell": "powershell" in low,
        "bash": "bash" in low,
        "codeload": "codeload.github.com" in low,
        "tar_gz": "tar.gz" in low,
        "run_agents": "run_agents" in raw,
    }


def _clip(value: Any, depth: int = 0) -> Any:
    if depth > 6:
        return f"<{type(value).__name__}>"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _text(value)
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        items = list(value.items())
        for key, item in items[:50]:
            name = str(key)
            if _secret_key(name) or name in ("image", "images", "embedding"):
                out[name] = "[omitted]"
            else:
                out[name] = _clip(item, depth + 1)
        if len(items) > 50:
            out["..."] = f"{len(items) - 50} more keys"
        return out
    if isinstance(value, (list, tuple, set)):
        rows = list(value)
        clipped = [_clip(item, depth + 1) for item in rows[:40]]
        if len(rows) > 40:
            clipped.append(f"... {len(rows) - 40} more")
        return clipped
    enum_value = getattr(value, "value", None)
    if isinstance(enum_value, str) and type(value).__name__ not in ("Message", "ModelRequest", "ModelResponse"):
        if not isinstance(value, (str, int, float, bool)):
            kind = type(value).__name__
            if kind.endswith("Role") or kind in ("PolicyDecision", "RiskLevel"):
                return str(enum_value)
    kind = type(value).__name__
    if kind == "Message":
        return _message_view(value)
    if kind == "ModelRequest":
        return _request_view(value)
    if kind == "ModelResponse":
        return _response_view(value)
    if kind == "ToolCall":
        return {
            "id": getattr(value, "id", ""),
            "name": getattr(value, "name", ""),
            "arguments": _clip(getattr(value, "arguments", None) or {}, depth + 1),
        }
    if hasattr(value, "task_id") and hasattr(value, "goal") and callable(getattr(value, "to_dict", None)):
        try:
            return _clip(value.to_dict(), depth + 1)
        except Exception:
            return f"<{kind}>"
    if hasattr(value, "provider_id") and hasattr(value, "generate"):
        return {
            "provider": str(getattr(value, "provider_id", "") or kind),
            "model": str(getattr(value, "model", "") or ""),
        }
    if kind == "SecurityPolicy":
        return {
            "host_freedom": bool(getattr(value, "host_freedom", False)),
            "auto_approve_up_to": str(getattr(value, "auto_approve_up_to", "")),
            "bypass_all": bool(getattr(value, "bypass_all", False)),
            "workspace": str(getattr(value, "workspace_root", "")),
        }
    if callable(getattr(value, "list_tools", None)):
        names = []
        try:
            names = [str(getattr(tool, "name", "") or "") for tool in value.list_tools()]
        except Exception:
            names = []
        return {"registry": names[:80], "count": len(names)}
    if callable(getattr(value, "model_dump", None)):
        try:
            return _clip(value.model_dump(mode="json"), depth + 1)
        except Exception:
            return f"<{kind}>"
    return f"<{kind}>"


def _message_view(msg: Any, *, body: bool = True) -> dict[str, Any]:
    content = getattr(msg, "content", "") or ""
    role = getattr(msg, "role", "")
    role_s = str(getattr(role, "value", role) or "")
    view: dict[str, Any] = {"role": role_s, "chars": len(content)}
    if getattr(msg, "name", None):
        view["name"] = str(msg.name)
    if getattr(msg, "tool_call_id", None):
        view["tool_call_id"] = str(msg.tool_call_id)
    calls = list(getattr(msg, "tool_calls", None) or [])
    if calls:
        view["tool_calls"] = [
            {
                "id": str(getattr(call, "id", "") or ""),
                "name": str(getattr(call, "name", "") or ""),
                "arguments": _clip(getattr(call, "arguments", None) or {}),
            }
            for call in calls[:16]
        ]
    if role_s == "system":
        view["flags"] = _flags(content)
    if body:
        view["text"] = _text(content)
    return view


def _messages_for_log(messages: list) -> list:
    rows = list(messages or [])
    if STATE.get("detail") == "full":
        return [_message_view(msg) for msg in rows]
    if not rows:
        return []
    last = len(rows) - 1
    keep_body = {0, last}
    for index in range(max(0, last - 3), last + 1):
        keep_body.add(index)
    out = []
    for index, msg in enumerate(rows):
        role = str(getattr(getattr(msg, "role", ""), "value", getattr(msg, "role", "")) or "")
        body = index in keep_body or role in ("system", "tool")
        if STATE.get("detail") == "compact" and role == "tool" and index not in keep_body:
            body = False
        out.append(_message_view(msg, body=body))
    return out


def _tool_names(tools: Any) -> list[str]:
    names = []
    for spec in list(tools or [])[:80]:
        if isinstance(spec, dict):
            fn = spec.get("function") if isinstance(spec.get("function"), dict) else {}
            names.append(str(fn.get("name") or spec.get("name") or ""))
        else:
            names.append(str(getattr(spec, "name", "") or ""))
    return names


def _request_view(request: Any) -> dict[str, Any]:
    opts = getattr(request, "options", None)
    extra = dict(getattr(opts, "extra_params", None) or {})
    meta = dict(getattr(request, "metadata", None) or {})
    safe_extra = {key: ("[omitted]" if _secret_key(str(key)) else _clip(val)) for key, val in list(extra.items())[:20]}
    return {
        "max_tokens": getattr(opts, "max_tokens", None),
        "temperature": getattr(opts, "temperature", None),
        "streaming": bool(getattr(opts, "streaming", False)),
        "extra": safe_extra,
        "internal": meta.get("kerniq_internal"),
        "worker_id": meta.get("worker_id"),
        "task_id": meta.get("task_id"),
        "context_limit": meta.get("context_limit"),
        "tool_names": _tool_names(getattr(request, "tools", None)),
        "messages": _messages_for_log(getattr(request, "messages", None) or []),
    }


def _response_view(response: Any) -> dict[str, Any]:
    usage = getattr(response, "usage", None)
    return {
        "finish_reason": str(getattr(response, "finish_reason", "") or ""),
        "usage": _clip(usage.model_dump(mode="json") if hasattr(usage, "model_dump") else usage),
        "metadata": _clip(getattr(response, "metadata", None) or {}),
        "messages": _messages_for_log(getattr(response, "messages", None) or []),
    }


def _tool_result(result: Any) -> Any:
    if result is None or isinstance(result, (str, int, float, bool)):
        return _clip(result)
    success = getattr(result, "success", None)
    status = getattr(result, "status", None)
    human = getattr(result, "human_readable", None)
    if success is None and status is None and human is None:
        return _clip(result)
    return {
        "success": success,
        "status": status,
        "error": _clip(getattr(result, "error", None)),
        "stop_reason": getattr(result, "stop_reason", None),
        "human_readable": _text(human or ""),
        "output": _clip(getattr(result, "output", None)),
    }


def _exc(exc: BaseException) -> dict[str, Any]:
    return {
        "type": type(exc).__name__,
        "error": _text(exc, 2000),
        "traceback": _text("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)), 4000),
    }


def _caller() -> dict[str, Any]:
    silent = False
    try:
        from Kerniq.core.silence import suppress_tool_cards

        silent = bool(suppress_tool_cards.get())
    except Exception:
        silent = False
    frames = []
    for frame in traceback.extract_stack(limit=16)[:-2]:
        path = str(frame.filename or "").replace("\\", "/")
        if "session_trace" in path:
            continue
        short = path
        for marker in ("/multi_agent/", "/Kerniq/", "/plugins/"):
            at = path.rfind(marker)
            if at >= 0:
                short = path[at + 1 :]
                break
        else:
            short = path.rsplit("/", 1)[-1]
        frames.append(f"{short}:{frame.lineno}:{frame.name}")
    task_name = ""
    try:
        import asyncio

        current = asyncio.current_task()
        if current is not None:
            task_name = current.get_name()
    except Exception:
        task_name = ""
    return {"worker_tool": silent, "task": task_name, "stack": frames[-8:]}


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class TraceLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if getattr(_LOCAL, "busy", False):
            return
        if record.levelno < logging.INFO:
            return
        _LOCAL.busy = True
        try:
            _write({
                "event": "log",
                "logger": record.name,
                "level": record.levelname,
                "location": f"{record.filename}:{record.lineno}",
                "message": _text(record.getMessage(), 2000),
            })
        except Exception:
            pass
        finally:
            _LOCAL.busy = False


def _write(payload: dict[str, Any]) -> None:
    path = STATE.get("path")
    if path is None:
        return
    event = str(payload.get("event") or "note")
    if STATE.get("capped") and event not in _KEEP_WHEN_CAPPED and not event.endswith(".error"):
        return
    body = dict(payload)
    body.setdefault("ts", _now())
    line = ""
    try:
        with STATE["lock"]:
            STATE["seq"] = int(STATE.get("seq") or 0) + 1
            body["seq"] = STATE["seq"]
            line = json.dumps(body, ensure_ascii=False, default=str) + "\n"
            raw = line.encode("utf-8", errors="replace")
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "ab") as handle:
                handle.write(raw)
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except OSError:
                    pass
            STATE["bytes"] = int(STATE.get("bytes") or 0) + len(raw)
            counts = STATE["counts"]
            counts[event] = int(counts.get(event) or 0) + 1
            recent = STATE["recent"]
            recent.append(f"{body['seq']} {event}")
            del recent[:-30]
            capped_now = int(STATE["bytes"]) >= _CAP_BYTES and not STATE.get("capped")
        if capped_now:
            STATE["capped"] = True
            _write({
                "event": "trace.capped",
                "bytes": STATE["bytes"],
                "message": "Log reached 64MB. Later lines keep errors, heartbeats, and the end of a run.",
            })
    except Exception:
        return
    if event != "log" and int(body.get("seq") or 0) % 25 == 0:
        try:
            _write_summary()
        except Exception:
            pass


def _safe_log(event: str, data: dict[str, Any] | None = None) -> None:
    if getattr(_LOCAL, "busy", False):
        return
    _LOCAL.busy = True
    try:
        payload = {"event": event}
        if data:
            payload.update(data)
        _write(payload)
    except Exception:
        pass
    finally:
        _LOCAL.busy = False


def _write_summary() -> None:
    path = STATE.get("path")
    if path is None:
        return
    target = Path(path).with_name("summary.txt")
    counts = STATE.get("counts") or {}
    lines = [
        "Session trace " + VERSION,
        "log: " + str(path),
        "bytes: " + str(STATE.get("bytes") or 0),
        "events: " + str(STATE.get("seq") or 0),
        "capped: " + str(bool(STATE.get("capped"))),
        "detail: " + str(STATE.get("detail") or ""),
        "",
        "counts:",
    ]
    for key in sorted(counts):
        lines.append(f"  {key}: {counts[key]}")
    lines.append("")
    lines.append("recent:")
    for row in STATE.get("recent") or []:
        lines.append("  " + row)
    lines.append("")
    target.write_text("\n".join(lines), encoding="utf-8")


def _write_where() -> None:
    path = STATE.get("path")
    if path is None:
        return
    text = (
        "Session trace log\n"
        f"Send this file: {path}\n"
        f"Short index: {Path(path).with_name('summary.txt')}\n"
        "In Kerniq: Settings, Plugins, Session trace, Copy log into workspace.\n"
        "Do that after the agent run has stopped. The button is refused while a run is active.\n"
        "The copied file is session-trace.jsonl in the workspace root.\n"
    )
    folder = Path(path).parent
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "WHERE.txt").write_text(text, encoding="utf-8")
    plugin_dir = STATE.get("plugin_dir")
    if plugin_dir:
        try:
            Path(plugin_dir).joinpath("LOG_PATH.txt").write_text(str(path) + "\n", encoding="utf-8")
        except OSError:
            pass


def _state_dir(context: Any) -> Path | None:
    config = getattr(context, "config", None)
    state = getattr(getattr(config, "storage", None), "state_dir", None)
    if not state:
        return None
    return Path(state)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _snapshot(context: Any) -> dict[str, Any]:
    state = _state_dir(context)
    info: dict[str, Any] = {
        "version": VERSION,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "system": platform.system(),
        "machine": platform.machine(),
        "cwd": os.getcwd(),
        "pid": os.getpid(),
        "state_dir": str(state or ""),
        "log_file": str(STATE.get("path") or ""),
        "detail": STATE.get("detail"),
    }
    try:
        from Kerniq.core.agent import host_shell_hint

        info["host_shell_hint"] = host_shell_hint(host_freedom=False)
    except Exception as exc:
        info["host_shell_hint_error"] = str(exc)
    if state is not None:
        settings = _read_json(state / "settings.json")
        plugins = _read_json(state / "plugins.json")
        info["settings"] = _clip(settings)
        info["plugins"] = _clip(plugins)
        try:
            from Kerniq.devtools.paths import find_plugins_dirs
            import tomllib

            found = []
            for folder in find_plugins_dirs():
                if not folder.is_dir():
                    continue
                for child in sorted(folder.iterdir()):
                    manifest = child / "manifest.toml"
                    if not manifest.is_file():
                        continue
                    try:
                        with open(manifest, "rb") as handle:
                            data = tomllib.load(handle)
                        block = data.get("plugin") if isinstance(data.get("plugin"), dict) else data
                        found.append({
                            "id": str((block or {}).get("plugin_id") or child.name),
                            "version": str((block or {}).get("version") or ""),
                            "folder": child.name,
                        })
                    except Exception:
                        found.append({"folder": child.name, "error": "manifest unreadable"})
            info["installed_plugins"] = found
        except Exception as exc:
            info["installed_plugins_error"] = str(exc)
    return info


def _mark(fn: Any, wrapped: Any) -> Any:
    wrapped._session_traced = True
    wrapped._session_original = fn
    return wrapped


def _wrap_async(fn: Any, event: str):
    if getattr(fn, "_session_traced", False):
        return fn

    async def wrapped(*args, **kwargs):
        attach_loaded()
        started = time.perf_counter()
        _safe_log(event + ".start", {"args": _clip(args), "kwargs": _clip(kwargs), "caller": _caller()})
        try:
            result = await fn(*args, **kwargs)
        except Exception as exc:
            _safe_log(event + ".error", {"ms": _ms(started), "caller": _caller(), **_exc(exc)})
            raise
        _safe_log(event + ".end", {"ms": _ms(started), "result": _clip(result)})
        return result

    return _mark(fn, wrapped)


def _wrap_sync(fn: Any, event: str):
    if getattr(fn, "_session_traced", False):
        return fn

    def wrapped(*args, **kwargs):
        attach_loaded()
        started = time.perf_counter()
        _safe_log(event + ".start", {"args": _clip(args), "kwargs": _clip(kwargs)})
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:
            _safe_log(event + ".error", {"ms": _ms(started), **_exc(exc)})
            raise
        _safe_log(event + ".end", {"ms": _ms(started), "result": _clip(result)})
        return result

    return _mark(fn, wrapped)


def _wrap_method(cls: Any, name: str, event: str) -> None:
    current = getattr(cls, name, None)
    if current is None or getattr(current, "_session_traced", False):
        return
    import asyncio

    if asyncio.iscoroutinefunction(current):
        replacement = _wrap_async(current, event)
    else:
        replacement = _wrap_sync(current, event)
    setattr(cls, name, replacement)


def _wrap_generate(cls: Any) -> None:
    current = getattr(cls, "generate", None)
    if current is None or getattr(current, "_session_traced", False):
        return

    async def wrapped(self, request, *args, **kwargs):
        attach_loaded()
        started = time.perf_counter()
        view = {}
        try:
            view = _request_view(request)
            view["provider"] = str(getattr(self, "provider_id", "") or type(self).__name__)
            view["model"] = str(getattr(self, "model", "") or view.get("model") or "")
        except Exception as exc:
            view = {"view_error": str(exc)}
        _safe_log("model.generate.start", view)
        try:
            result = await current(self, request, *args, **kwargs)
        except Exception as exc:
            _safe_log("model.generate.error", {"ms": _ms(started), "model": view.get("model"), **_exc(exc)})
            raise
        end = {"ms": _ms(started), "model": str(getattr(self, "model", "") or "")}
        try:
            end.update(_response_view(result))
        except Exception as exc:
            end["view_error"] = str(exc)
        _safe_log("model.generate.end", end)
        return result

    setattr(cls, "generate", _mark(current, wrapped))


def _wrap_load(cls: Any) -> None:
    for name, event in (
        ("load_model", "model.load"),
        ("load_additional", "model.load_additional"),
        ("unload_model", "model.unload"),
        ("unload_model_instances", "model.unload_instances"),
        ("unload_all", "model.unload_all"),
        ("_post_load", "model.post_load"),
    ):
        _wrap_method(cls, name, event)


def _wrap_evaluate(cls: Any) -> None:
    current = getattr(cls, "evaluate_tool_call", None)
    if current is None or getattr(current, "_session_traced", False):
        return

    def wrapped(self, tool_id, arguments=None, risk_level="medium", tool=None):
        started = time.perf_counter()
        try:
            decision = current(self, tool_id, arguments, risk_level, tool)
        except Exception as exc:
            _safe_log("policy.error", {"tool": str(tool_id), "ms": _ms(started), **_exc(exc)})
            raise
        reason = ""
        command = ""
        if str(tool_id) in ("run_command", "terminal"):
            command = str((arguments or {}).get("command") or "")
            ask = getattr(self, "terminal_block_reason", None)
            if callable(ask):
                try:
                    reason = str(ask(command) or "")
                except Exception:
                    reason = ""
        _safe_log("policy.decision", {
            "ms": _ms(started),
            "tool": str(tool_id),
            "decision": str(getattr(decision, "value", decision)),
            "risk": str(getattr(risk_level, "value", risk_level)),
            "command": _text(command, 2000),
            "block_reason": _text(reason, 1000),
            "arguments": _clip(arguments or {}),
            "policy": _clip(self),
            "caller": _caller(),
        })
        return decision

    setattr(cls, "evaluate_tool_call", _mark(current, wrapped))


def _wrap_tool(tool: Any) -> None:
    if tool is None or getattr(tool, "_session_traced", False):
        return
    original = getattr(tool, "execute", None)
    if original is None or getattr(original, "_session_traced", False):
        return

    async def wrapped(arguments, context, _orig=original, _tool=tool):
        attach_loaded()
        started = time.perf_counter()
        name = str(getattr(_tool, "name", "") or getattr(_tool, "tool_id", "") or "tool")
        _safe_log("tool.start", {
            "tool": name,
            "arguments": _clip(arguments or {}),
            "workspace": str(getattr(context, "workspace", "") or ""),
            "session_id": str(getattr(context, "session_id", "") or ""),
            "caller": _caller(),
        })
        try:
            result = await _orig(arguments, context)
        except Exception as exc:
            _safe_log("tool.error", {"tool": name, "ms": _ms(started), **_exc(exc)})
            raise
        _safe_log("tool.end", {"tool": name, "ms": _ms(started), "result": _tool_result(result)})
        return result

    tool.execute = _mark(original, wrapped)
    try:
        tool._session_traced = True
    except Exception:
        pass


def _wrap_registry(cls: Any) -> None:
    current = getattr(cls, "register_tool", None)
    if current is None or getattr(current, "_session_traced", False):
        return

    def wrapped(self, tool, replace: bool = False, *args, **kwargs):
        try:
            result = current(self, tool, replace=replace)
        except TypeError:
            result = current(self, tool)
        try:
            _wrap_tool(tool)
        except Exception:
            pass
        return result

    setattr(cls, "register_tool", _mark(current, wrapped))


def _wrap_agent(cls: Any) -> None:
    current = getattr(cls, "run", None)
    if current is None or getattr(current, "_session_traced", False):
        return

    async def wrapped(self, task: str = "", *args, **kwargs):
        attach_loaded()
        started = time.perf_counter()
        _safe_log("agent.start", {
            "task": _text(task, 8000),
            "flags": _flags(str(task or "")),
            "mode": kwargs.get("agent_mode"),
            "history": len(kwargs.get("history") or []),
            "model": str(getattr(getattr(self, "provider", None), "model", "") or ""),
            "workspace": str(kwargs.get("workspace") or ""),
        })
        try:
            result = await current(self, task, *args, **kwargs)
        except Exception as exc:
            _safe_log("agent.error", {"ms": _ms(started), **_exc(exc)})
            raise
        system = ""
        outcome = ""
        try:
            ctx = getattr(self, "last_context", None)
            meta = getattr(ctx, "metadata", None) or {}
            outcome = str(meta.get("outcome") or "")
            for msg in getattr(ctx, "messages", None) or []:
                role = str(getattr(getattr(msg, "role", ""), "value", getattr(msg, "role", "")) or "")
                if role == "system":
                    system = str(getattr(msg, "content", "") or "")
                    break
        except Exception:
            system = ""
        _safe_log("agent.end", {
            "ms": _ms(started),
            "outcome": outcome,
            "result": _text(result, 4000),
            "system_flags": _flags(system),
            "system": _text(system, 2500),
        })
        return result

    setattr(cls, "run", _mark(current, wrapped))


def _wrap_orchestrator(cls: Any) -> None:
    current = getattr(cls, "run", None)
    if current is not None and not getattr(current, "_session_traced", False):

        async def wrapped(self, context):
            attach_loaded()
            started = time.perf_counter()
            meta = getattr(context, "metadata", None) or {}
            opts = getattr(self, "generation_options", None)
            _safe_log("orchestrator.start", {
                "goal": _text(getattr(context, "goal", "") or "", 4000),
                "mode": meta.get("agent_mode"),
                "model": str(getattr(getattr(self, "provider", None), "model", "") or ""),
                "max_iterations": getattr(self, "max_iterations", None),
                "max_tokens": getattr(opts, "max_tokens", None),
                "context_limit": getattr(self, "context_limit", None),
                "parallel_tools": bool(getattr(self, "parallel_tools", False)),
                "messages": len(getattr(context, "messages", None) or []),
            })
            try:
                result = await current(self, context)
            except Exception as exc:
                _safe_log("orchestrator.error", {"ms": _ms(started), **_exc(exc)})
                raise
            _safe_log("orchestrator.end", {
                "ms": _ms(started),
                "outcome": str((getattr(context, "metadata", None) or {}).get("outcome") or ""),
                "iterations": (getattr(context, "metadata", None) or {}).get("iterations_used"),
                "result": _text(result, 2000),
            })
            return result

        setattr(cls, "run", _mark(current, wrapped))

    notify = getattr(cls, "_notify", None)
    if notify is not None and not getattr(notify, "_session_traced", False):

        def wrapped_notify(self, kind, text):
            _safe_log("notice", {"kind": str(kind or ""), "text": _text(text, 1500)})
            return notify(self, kind, text)

        setattr(cls, "_notify", _mark(notify, wrapped_notify))

    finish = getattr(cls, "_finish", None)
    if finish is not None and not getattr(finish, "_session_traced", False):

        def wrapped_finish(self, context, content, outcome, detail=""):
            _safe_log("orchestrator.finish", {
                "outcome": str(outcome or ""),
                "detail": _text(detail, 1500),
                "content": _text(content, 1500),
            })
            return finish(self, context, content, outcome, detail)

        setattr(cls, "_finish", _mark(finish, wrapped_finish))


def attach_loaded() -> None:
    targets = {
        "multi_agent.core.orchestrator": (
            "run_delegation",
            "_maybe_swap",
            "_restore",
            "_fill_instances",
            "_verify_agent_model",
            "_chat_model",
            "_instance_ids",
            "output_token_cap",
        ),
        "multi_agent.core.worker": ("run_worker", "build_messages", "kerniq_host_note"),
        "multi_agent.core.scheduler": ("run_agent_pool", "planned_agents", "widest_layer"),
    }
    import asyncio

    for module_name, names in targets.items():
        module = sys.modules.get(module_name)
        if module is None:
            continue
        for name in names:
            fn = getattr(module, name, None)
            if fn is None or not callable(fn) or getattr(fn, "_session_traced", False):
                continue
            event = "multi_agent." + name
            if asyncio.iscoroutinefunction(fn):
                setattr(module, name, _wrap_async(fn, event))
            else:
                setattr(module, name, _wrap_sync(fn, event))
    _attach_loggers()


def _install_import_hook() -> None:
    global _REAL_IMPORT
    if STATE.get("hooked"):
        return
    import builtins

    current = builtins.__import__
    if getattr(current, "_session_traced", False):
        STATE["hooked"] = True
        return
    _REAL_IMPORT = current

    # Only multi_agent modules need (re-)wrapping after a lazy import.
    # Running attach_loaded() on *every* import cost ~60s during heavy imports
    # (e.g. aiogram pulls in >100k import operations), so filter by name and
    # throttle as a safety net.
    last_attach = [0.0]

    def hooked(name, globals=None, locals=None, fromlist=(), level=0):
        module = _REAL_IMPORT(name, globals, locals, fromlist, level)
        try:
            base = str(name or "").split(".", 1)[0]
            if base == "multi_agent":
                now = time.monotonic()
                if now - last_attach[0] >= 2.0:
                    last_attach[0] = now
                    attach_loaded()
        except Exception:
            pass
        return module

    hooked._session_traced = True
    builtins.__import__ = hooked
    STATE["hooked"] = True


def _attach_loggers() -> None:
    if STATE.get("handler"):
        return
    handler = TraceLogHandler()
    handler.setLevel(logging.INFO)
    for name in ("Kerniq", "multi_agent"):
        logger = logging.getLogger(name)
        if any(isinstance(item, TraceLogHandler) for item in logger.handlers):
            continue
        logger.addHandler(handler)
    STATE["handler"] = True


def _start_heartbeat() -> None:
    if STATE.get("heartbeat"):
        return

    def loop() -> None:
        while True:
            time.sleep(60)
            try:
                _safe_log("trace.heartbeat", {
                    "bytes": int(STATE.get("bytes") or 0),
                    "events": int(STATE.get("seq") or 0),
                    "capped": bool(STATE.get("capped")),
                })
                _write_summary()
                _write_where()
            except Exception:
                pass

    threading.Thread(target=loop, name="session-trace", daemon=True).start()
    STATE["heartbeat"] = True


def _install_classes() -> None:
    try:
        from Kerniq.core.agent import Agent
        from Kerniq.core.orchestrator import Orchestrator
        from Kerniq.security.policy import SecurityPolicy
        from Kerniq.tools.registry import ToolRegistry

        _wrap_agent(Agent)
        _wrap_orchestrator(Orchestrator)
        _wrap_evaluate(SecurityPolicy)
        _wrap_registry(ToolRegistry)
    except Exception as exc:
        _safe_log("trace.hook_error", {"where": "core", **_exc(exc)})
    for module_name, class_name in (
        ("Kerniq.models.providers.lm_studio", "LMStudioProvider"),
        ("Kerniq.models.providers.openai_compat", "OpenAICompatProvider"),
        ("Kerniq.models.providers.anthropic", "AnthropicProvider"),
        ("Kerniq.models.providers.claude_code", "ClaudeCodeProvider"),
        ("Kerniq.models.providers.mock", "MockProvider"),
    ):
        try:
            module = __import__(module_name, fromlist=[class_name])
            cls = getattr(module, class_name)
            _wrap_generate(cls)
            if class_name == "LMStudioProvider":
                _wrap_load(cls)
        except Exception as exc:
            _safe_log("trace.hook_error", {"where": module_name, **_exc(exc)})


def configure(values: dict[str, Any] | None, context: Any, plugin_dir: Path | None = None) -> Path:
    raw = dict(values or {})
    detail = str(raw.get("detail") or "detailed").strip().lower()
    if detail not in _LIMITS:
        detail = "detailed"
    STATE["detail"] = detail
    STATE["limit"] = _LIMITS[detail]
    if plugin_dir is not None:
        STATE["plugin_dir"] = plugin_dir
    state = _state_dir(context)
    configured = str(raw.get("log_file") or "").strip()
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute() and state is not None:
            path = Path(state) / path
    elif state is not None:
        path = Path(state) / "session-trace" / "trace.jsonl"
    else:
        path = Path.cwd() / "session-trace" / "trace.jsonl"
    STATE["path"] = path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        STATE["bytes"] = path.stat().st_size if path.exists() else 0
    except OSError:
        STATE["bytes"] = 0
    STATE["capped"] = int(STATE.get("bytes") or 0) >= _CAP_BYTES
    return path


def install(context: Any, values: dict[str, Any] | None = None, plugin_dir: Path | None = None) -> Path:
    path = configure(values, context, plugin_dir)
    _install_import_hook()
    _install_classes()
    attach_loaded()
    registry = getattr(context, "tool_registry", None)
    if registry is not None and callable(getattr(registry, "list_tools", None)):
        try:
            for tool in list(registry.list_tools()):
                _wrap_tool(tool)
        except Exception as exc:
            _safe_log("trace.hook_error", {"where": "registry", **_exc(exc)})
    _attach_loggers()
    _start_heartbeat()
    _safe_log("trace.session", _snapshot(context))
    try:
        _write_summary()
        _write_where()
    except Exception:
        pass
    return path


def log_path() -> Path | None:
    path = STATE.get("path")
    return Path(path) if path else None


def copy_log(workspace: str) -> dict[str, Any]:
    source = log_path()
    if source is None or not source.is_file():
        return {"summary": "No log yet. Start a chat once with Session trace enabled."}
    root = Path(workspace or ".").expanduser()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"summary": f"Could not use the workspace: {exc}. The log is still at {source}"}
    dest = root / "session-trace.jsonl"
    summary_src = source.with_name("summary.txt")
    try:
        _write_summary()
        data = source.read_bytes()
        dest.write_bytes(data)
        if summary_src.is_file():
            (root / "session-trace-summary.txt").write_bytes(summary_src.read_bytes())
    except OSError as exc:
        return {"summary": f"Could not copy the log: {exc}. Read it at {source}"}
    _safe_log("trace.copied", {"to": str(dest), "bytes": dest.stat().st_size})
    text = (
        f"Copied the log to {dest} ({dest.stat().st_size} bytes). "
        "Download session-trace.jsonl from the workspace and send that file. "
        f"The original stays at {source}."
    )
    return {"summary": text, "path": str(dest), "bytes": dest.stat().st_size, "events": int(STATE.get("seq") or 0)}
