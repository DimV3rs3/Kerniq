"""Background tool jobs.

A slow tool may be started and left running. The model keeps calling other
tools that do not need that result, then reads it with ``background_jobs``.
"""

from __future__ import annotations

import asyncio
from typing import Any


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def split_background(tool: Any, arguments: Any) -> tuple[bool, dict]:
    """Return (run in background, arguments without the background flag).

    The flag is removed only when this tool allows it, so a foreign key is
    left untouched for tools that do not support the feature.
    """
    args = dict(arguments or {})
    if not getattr(tool, "can_background", False) or "background" not in args:
        return False, args
    return _flag(args.pop("background")), args


class BackgroundHub:
    """Jobs for one agent run. Not serialized: the Task objects stay here."""

    def __init__(self) -> None:
        self.jobs: dict[str, dict[str, Any]] = {}
        self._seq = 0

    def reserve(self, tool_name: str) -> str:
        self._seq += 1
        job_id = f"bg{self._seq}"
        self.jobs[job_id] = {
            "id": job_id,
            "tool": tool_name,
            "status": "running",
            "task": None,
            "result_text": "",
        }
        return job_id

    def attach(self, job_id: str, task: asyncio.Task) -> None:
        job = self.jobs.get(job_id)
        if job is not None:
            job["task"] = task

    def mark(self, job_id: str, text: str, *, ok: bool) -> None:
        job = self.jobs.get(job_id)
        if job is None:
            return
        job["status"] = "done" if ok else "error"
        job["result_text"] = text or ""
        job["task"] = None

    def pending(self) -> bool:
        return any(job.get("status") == "running" for job in self.jobs.values())

    def public(self) -> list[dict[str, str]]:
        return [
            {"id": job["id"], "tool": job["tool"], "status": job["status"]}
            for job in self.jobs.values()
        ]

    async def wait(self, job_id: str) -> str:
        job = self.jobs.get(job_id)
        if job is None:
            return f"No background job {job_id}."
        task = job.get("task")
        if task is not None and not task.done():
            try:
                await task
            except Exception as exc:
                if job.get("status") == "running":
                    self.mark(job_id, str(exc), ok=False)
        status = job.get("status") or "running"
        text = job.get("result_text") or ""
        return f"{job_id} {job.get('tool')} {status}: {text}".strip()

    async def wait_all(self) -> str:
        if not self.jobs:
            return ""
        lines = [await self.wait(job_id) for job_id in list(self.jobs)]
        return "Background jobs finished.\n" + "\n".join(lines)
