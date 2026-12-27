"""Task records. The main model writes the briefs. This module does not invent a split."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def norm_path(path: str) -> str:
    text = str(path or "").strip().replace("\\", "/")
    if not text:
        return ""
    # normcase keeps Windows' case-insensitive comparison, but it also flips
    # separators to backslashes; task files travel as strings through briefs,
    # tool calls and the UI, so the result is always returned slash-separated.
    return os.path.normcase(os.path.normpath(text)).replace("\\", "/")


@dataclass
class TaskRecord:
    task_id: str
    parent_id: str
    goal: str
    instructions: str
    files: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    read_only: bool = False
    priority: int = 0
    acceptance: list[str] = field(default_factory=list)
    materials: str = ""
    status: str = "queued"
    error: str = ""
    result: dict[str, Any] | None = None
    attempts: int = 0
    worker_id: str = ""
    model: str = ""
    created_at: str = ""
    started_at: str = ""
    finished_at: str = ""
    max_context: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "parent_id": self.parent_id,
            "goal": self.goal,
            "instructions": self.instructions,
            "files": list(self.files),
            "depends_on": list(self.depends_on),
            "read_only": self.read_only,
            "priority": self.priority,
            "acceptance": list(self.acceptance),
            "materials": self.materials,
            "status": self.status,
            "error": self.error,
            "result": self.result,
            "attempts": self.attempts,
            "worker_id": self.worker_id,
            "model": self.model,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "max_context": self.max_context,
        }


def normalize_tasks(raw: Any, parent_id: str) -> list[TaskRecord]:
    """Require an explicit list. A missing brief is an error, not a guess."""
    if isinstance(raw, str):
        import json
        raw = json.loads(raw)
    if not isinstance(raw, list) or not raw:
        raise ValueError("tasks must be a non-empty list of briefs")
    records: list[TaskRecord] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"task {index} is not an object")
        goal = str(item.get("goal") or "").strip()
        instructions = str(item.get("instructions") or "").strip()
        if not goal or not instructions:
            raise ValueError(f"task {index} needs both goal and instructions")
        task_id = str(item.get("task_id") or f"worker_{index:03d}").strip()
        if not task_id or task_id in seen:
            raise ValueError(f"duplicate or empty task id near {index}")
        seen.add(task_id)
        files = item.get("files") or item.get("context", {}).get("files") if isinstance(item.get("context"), dict) else item.get("files") or []
        if isinstance(item.get("context"), dict) and not item.get("files"):
            files = item["context"].get("files") or []
        if isinstance(files, str):
            files = [files]
        deps = item.get("depends_on") or item.get("dependencies") or []
        if isinstance(deps, str):
            deps = [deps]
        criteria = item.get("acceptance_criteria") or item.get("acceptance") or []
        if isinstance(criteria, str):
            criteria = [criteria]
        constraints = item.get("constraints") if isinstance(item.get("constraints"), dict) else {}
        read_only = item.get("read_only")
        if read_only is None:
            read_only = constraints.get("read_only", False)
        max_context = item.get("max_context") or constraints.get("max_context") or 0
        try:
            max_context = int(max_context or 0)
        except (TypeError, ValueError):
            max_context = 0
        try:
            priority = int(item.get("priority") or 0)
        except (TypeError, ValueError):
            priority = 0
        materials = str(item.get("materials") or item.get("context_text") or "")
        if isinstance(item.get("context"), dict):
            extra = item["context"].get("notes") or item["context"].get("materials") or ""
            if extra and not materials:
                materials = str(extra)
        records.append(TaskRecord(
            task_id=task_id,
            parent_id=parent_id,
            goal=goal,
            instructions=instructions,
            files=[norm_path(path) for path in files if str(path).strip()],
            depends_on=[str(dep).strip() for dep in deps if str(dep).strip()],
            read_only=bool(read_only),
            priority=priority,
            acceptance=[str(row) for row in criteria if str(row).strip()],
            materials=materials[:8000],
            created_at=now_iso(),
            max_context=max(0, max_context),
        ))
    return records
