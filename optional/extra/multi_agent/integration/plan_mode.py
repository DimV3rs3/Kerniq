"""Turn plan rows the main model already marked into briefs. Nothing starts here."""

from __future__ import annotations

from typing import Any


def briefs_from_plan(items: list[dict[str, Any]] | None, *, goal: str = "") -> list[dict[str, Any]]:
    briefs = []
    for item in items or []:
        if not isinstance(item, dict) or not item.get("delegate"):
            continue
        text = str(item.get("instructions") or item.get("text") or "").strip()
        title = str(item.get("goal") or item.get("title") or text[:120]).strip()
        if not title or not text:
            continue
        briefs.append({
            "task_id": str(item.get("id") or item.get("task_id") or ""),
            "goal": title,
            "instructions": text,
            "depends_on": list(item.get("depends_on") or []),
            "files": list(item.get("files") or []),
            "read_only": bool(item.get("read_only", False)),
            "priority": int(item.get("priority") or 0),
            "materials": str(item.get("materials") or ""),
            "acceptance_criteria": list(item.get("acceptance_criteria") or []),
            "parent_goal": goal,
        })
    return [row for row in briefs if row["task_id"]]
