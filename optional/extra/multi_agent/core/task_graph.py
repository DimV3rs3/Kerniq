"""Dependency graph. A cycle is rejected. A failed dependency does not start the child."""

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

TERMINAL_BAD = frozenset({"failed", "cancelled", "interrupted"})


class TaskGraphError(ValueError):
    pass


def validate_graph(tasks: list[TaskRecord]) -> None:
    ids = [task.task_id for task in tasks]
    if len(ids) != len(set(ids)):
        raise TaskGraphError("duplicate task id")
    known = set(ids)
    edges: dict[str, list[str]] = {}
    for task in tasks:
        deps = []
        for dep in task.depends_on:
            if dep not in known:
                raise TaskGraphError(f"dependency {dep} does not exist")
            if dep == task.task_id:
                raise TaskGraphError("a task cannot depend on itself")
            deps.append(dep)
        edges[task.task_id] = deps
    color = {task_id: 0 for task_id in ids}

    def visit(task_id: str) -> None:
        color[task_id] = 1
        for dep in edges[task_id]:
            if color[dep] == 1:
                raise TaskGraphError("cyclic dependency")
            if color[dep] == 0:
                visit(dep)
        color[task_id] = 2

    for task_id in ids:
        if color[task_id] == 0:
            visit(task_id)


def failed_dependencies(task: TaskRecord, by_id: dict[str, TaskRecord]) -> list[str]:
    bad = []
    for dep in task.depends_on:
        other = by_id.get(dep)
        if other is None or other.status in TERMINAL_BAD:
            bad.append(dep)
    return bad


def ready(tasks: list[TaskRecord]) -> list[TaskRecord]:
    """Queued tasks whose dependencies are all completed."""
    by_id = {task.task_id: task for task in tasks}
    found = []
    for task in tasks:
        if task.status not in ("queued", "waiting"):
            continue
        if failed_dependencies(task, by_id):
            continue
        if any(by_id[dep].status != "completed" for dep in task.depends_on if dep in by_id):
            continue
        found.append(task)
    found.sort(key=lambda task: (-int(task.priority), task.created_at, task.task_id))
    return found
