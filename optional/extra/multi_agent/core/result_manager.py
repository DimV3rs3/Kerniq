"""Compact results for the main model. The worker transcript is not included."""

from __future__ import annotations

import importlib.util
import os
import sys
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
TaskRecord = _task_manager.TaskRecord


def _list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def compact(task: TaskRecord) -> dict[str, Any]:
    raw = task.result if isinstance(task.result, dict) else {}
    status = task.status
    if status == "completed" and str(raw.get("status") or "") == "failed":
        status = "failed"
    summary = str(raw.get("summary") or task.error or "")
    return {
        "task_id": task.task_id,
        "status": status,
        "summary": summary[:500],
        "detail": str(raw.get("detail") or "")[:2000],
        "created_files": _list(raw.get("created_files")),
        "changed_files": _list(raw.get("changed_files")),
        "problems": _list(raw.get("problems")) or ([task.error] if task.error and status != "completed" else []),
        "errors": _list(raw.get("errors")) or ([task.error] if task.error and status != "completed" else []),
        "tools_used": _list(raw.get("tools_used")),
        "needs_more_work": bool(raw.get("needs_more_work")) or status != "completed",
        "usage": raw.get("usage") if isinstance(raw.get("usage"), dict) else {},
        "attempts": task.attempts,
        "worker_id": task.worker_id,
        "model": task.model,
    }


def parent_report(tasks: list[TaskRecord], notes: list[str] | None = None) -> dict[str, Any]:
    rows = [compact(task) for task in tasks]
    done = sum(1 for row in rows if row["status"] == "completed")
    if rows and done == len(rows):
        status = "completed"
    elif rows and all(row["status"] == "cancelled" for row in rows):
        status = "cancelled"
    elif done:
        status = "partial"
    elif rows and all(row["status"] == "interrupted" for row in rows):
        status = "interrupted"
    else:
        status = "failed"
    created: list[str] = []
    changed: list[str] = []
    problems: list[str] = []
    errors: list[str] = []
    tools: list[str] = []
    prompt = completion = 0
    for row in rows:
        for bucket, dest in (
            (row["created_files"], created),
            (row["changed_files"], changed),
            (row["problems"], problems),
            (row["errors"], errors),
            (row["tools_used"], tools),
        ):
            for item in bucket:
                if item not in dest:
                    dest.append(item)
        usage = row["usage"]
        prompt += int(usage.get("prompt_tokens") or 0)
        completion += int(usage.get("completion_tokens") or 0)
    summary = (
        f"{done}/{len(rows)} background tasks finished. "
        "A worker saying success is not proof. Check the files before you accept the work."
    )
    return {
        "status": status,
        "summary": summary,
        "detail": "",
        "tasks": rows,
        "created_files": created,
        "changed_files": changed,
        "problems": problems,
        "errors": errors,
        "tools_used": tools,
        "needs_more_work": any(row["needs_more_work"] for row in rows),
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": prompt + completion,
        },
        "notes": list(notes or []),
    }


def render(report: dict[str, Any]) -> str:
    lines = [str(report.get("summary") or ""), ""]
    for row in report.get("tasks") or []:
        lines.append(f"- {row.get('task_id')}: {row.get('status')}. {row.get('summary')}")
        if row.get("changed_files"):
            lines.append("  changed: " + ", ".join(row["changed_files"]))
        if row.get("created_files"):
            lines.append("  created: " + ", ".join(row["created_files"]))
        if row.get("problems"):
            lines.append("  problems: " + "; ".join(row["problems"]))
        if row.get("errors"):
            lines.append("  errors: " + "; ".join(row["errors"]))
    if report.get("notes"):
        lines.append("")
        lines.extend(str(note) for note in report["notes"])
    lines.append("")
    lines.append("Worker status is not proof. Check the work before you accept it.")
    text = "\n".join(lines).strip()
    return text[:8000]
