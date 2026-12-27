"""Per-user task files. One user's queue is not readable as another's."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

def _import_submodule(name: str):
    plug_dir = os.path.dirname(os.path.abspath(__file__))
    parent_dir = os.path.dirname(plug_dir)
    parts = name.split(".")
    path = os.path.join(parent_dir, *parts) + ".py"
    if not os.path.exists(path):
        raise ImportError(f"Submodule {name} not found at {path}")
    module_name = f"kerniq_plugin_multi_agent.{name}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot create spec for {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module

_task_manager = _import_submodule("core.task_manager")
now_iso = _task_manager.now_iso

_OPEN = frozenset({"running", "queued", "waiting"})


def safe_user(user_id: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(user_id or "local"))
    cleaned = cleaned.strip("._") or "local"
    return cleaned[:80]


def safe_id(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(value or "task"))
    return (cleaned.strip("._") or "task")[:80]


def current_user_id(context: Any) -> str:
    meta = getattr(context, "metadata", None)
    if isinstance(context, dict):
        meta = context.get("metadata") or context
    if isinstance(meta, dict) and meta.get("user_id"):
        return safe_user(str(meta.get("user_id")))
    try:
        import contextvars
        import sys
        for module in list(sys.modules.values()):
            var = getattr(module, "_ui_user", None)
            if isinstance(var, contextvars.ContextVar):
                value = var.get()
                if value:
                    return safe_user(str(value))
    except Exception:
        pass
    return "local"


def folder_for(state_dir: Path | str, user_id: str) -> Path:
    path = Path(state_dir) / "multi_agent" / safe_user(user_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_parent(state_dir: Path | str, user_id: str, record: dict[str, Any]) -> Path:
    record = dict(record)
    record["updated"] = now_iso()
    path = folder_for(state_dir, user_id) / f"{safe_id(str(record.get('parent_id') or 'task'))}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_user(state_dir: Path | str, user_id: str) -> list[dict[str, Any]]:
    folder = Path(state_dir) / "multi_agent" / safe_user(user_id)
    if not folder.is_dir():
        return []
    rows = []
    for file in sorted(folder.glob("*.json")):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            rows.append(data)
    return rows


def queue_counts(state_dir: Path | str | None, user_id: str) -> dict[str, int]:
    counts = {"running": 0, "queued": 0, "waiting": 0}
    if not state_dir:
        return counts
    for record in load_user(state_dir, user_id):
        for task in record.get("tasks") or []:
            status = str((task or {}).get("status") or "")
            if status in counts:
                counts[status] += 1
    return counts


def recover(state_dir: Path | str) -> int:
    """A dead process does not resume work. Open tasks are marked interrupted."""
    root = Path(state_dir) / "multi_agent"
    if not root.is_dir():
        return 0
    changed = 0
    for file in root.glob("*/*.json"):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        dirty = False
        if data.get("status") == "running":
            data["status"] = "interrupted"
            dirty = True
        for task in data.get("tasks") or []:
            if isinstance(task, dict) and task.get("status") in _OPEN:
                task["status"] = "interrupted"
                task["error"] = task.get("error") or "interrupted"
                dirty = True
        if dirty:
            data["updated"] = now_iso()
            file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            changed += 1
    return changed
