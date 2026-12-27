"""Queue, slots, retries, cancellation, and file conflicts.

The scheduler does not decide how to solve the user's task.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import time
from typing import Any, Awaitable, Callable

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

_result_manager = _import_submodule("core.result_manager")
compact = _result_manager.compact
_task_graph = _import_submodule("core.task_graph")
failed_dependencies = _task_graph.failed_dependencies
_task_manager = _import_submodule("core.task_manager")
TaskRecord = _task_manager.TaskRecord
now_iso = _task_manager.now_iso

TERMINAL = frozenset({"completed", "failed", "cancelled", "interrupted"})
RunOne = Callable[[TaskRecord, dict[str, Any]], Awaitable[dict[str, Any]]]
Release = Callable[[int], Awaitable[None]]


class FileLocks:
    """Writers exclude everyone. Two readers of the same path may share it."""

    def __init__(self) -> None:
        self._writes: dict[str, str] = {}
        self._reads: dict[str, set[str]] = {}

    def acquire(self, owner: str, paths: list[str], *, read_only: bool) -> bool:
        wanted = [path for path in paths if path]
        if read_only:
            for path in wanted:
                holder = self._writes.get(path)
                if holder and holder != owner:
                    return False
            for path in wanted:
                self._reads.setdefault(path, set()).add(owner)
            return True
        for path in wanted:
            holder = self._writes.get(path)
            if holder and holder != owner:
                return False
            readers = self._reads.get(path) or set()
            if any(reader != owner for reader in readers):
                return False
        for path in wanted:
            self._writes[path] = owner
        return True

    def release(self, owner: str) -> None:
        for path, holder in list(self._writes.items()):
            if holder == owner:
                del self._writes[path]
        for path, readers in list(self._reads.items()):
            readers.discard(owner)
            if not readers:
                del self._reads[path]


def conflicts(task: TaskRecord, active: list[TaskRecord]) -> bool:
    mine = set(task.files)
    if not mine:
        return False
    for other in active:
        shared = mine & set(other.files)
        if not shared:
            continue
        if task.read_only and other.read_only:
            continue
        return True
    return False


def retryable(exc: BaseException) -> bool:
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return True
    text = str(exc).lower()
    if any(token in text for token in ("429", "rate limit", "too many requests", "timeout", "timed out")):
        return True
    if any(token in text for token in ("connection", "temporarily", "unavailable", "overloaded")):
        return True
    code = getattr(exc, "status_code", None)
    return code in (429, 502, 503, 504)


def _slots(slots: Any, settings: dict[str, Any]) -> tuple[int, str]:
    value = slots() if callable(slots) else slots
    if isinstance(value, tuple):
        count, why = value[0], str(value[1] if len(value) > 1 else "")
    else:
        count, why = value, ""
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = 0
    try:
        user_cap = int(settings.get("maximum_agents") or 1)
    except (TypeError, ValueError):
        user_cap = 1
    return max(0, min(count, max(1, user_cap))), why


def widest_layer(tasks: list[TaskRecord]) -> int:
    """How many tasks in the busiest dependency layer. That is how many agents to load."""
    remaining = {task.task_id: set(task.depends_on) for task in tasks}
    done: set[str] = set()
    width = 1 if tasks else 0
    for _ in range(len(tasks) + 1):
        layer = [task_id for task_id, deps in remaining.items() if task_id not in done and deps <= done]
        if not layer:
            break
        width = max(width, len(layer))
        done.update(layer)
    return max(1, width) if tasks else 0


def planned_agents(tasks: list[TaskRecord], settings: dict[str, Any], *, local: bool, shared: bool) -> tuple[int, int, str]:
    """How many agents to load: the widest layer, the user cap, and free memory."""
    width = widest_layer(tasks)
    try:
        user_cap = max(1, int(settings.get("maximum_agents") or 1))
    except (TypeError, ValueError):
        user_cap = 1
    cap = min(user_cap, width, max(1, len(tasks))) if tasks else 0
    note = ""
    if not tasks or not settings.get("auto_scale", True):
        return cap, width, note
    try:
        _monitor = _import_submodule("resources.monitor")
        snapshot = _monitor.snapshot
        _model_estimator = _import_submodule("resources.model_estimator")
        estimate_model = _model_estimator.estimate_model
        _capacity_planner = _import_submodule("resources.capacity_planner")
        plan_capacity = _capacity_planner.plan_capacity

        snap = snapshot()
        bg_model = next((task.model for task in tasks if task.model), "") or ""
        estimate = estimate_model(bg_model, int(settings.get("worker_context") or 0) or 8192) if bg_model else {}
        plan = plan_capacity(
            snap,
            settings,
            estimate,
            local=local,
            shared_instance=shared,
        ) if estimate else None
        slots = int(plan.slots) if plan is not None else cap
        if slots < cap:
            cap = max(1, slots)
            note = f"Not enough memory for every agent. Running {cap}."
    except Exception:
        pass
    return cap, width, note


def _memory_failure(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(token in text for token in ("out of memory", "cuda", "oom", "not enough memory", "insufficient memory"))


async def run_agent_pool(
    tasks: list[TaskRecord],
    run_one: RunOne,
    *,
    max_agents: int,
    settings: dict[str, Any],
    cancel: asyncio.Event | None = None,
    persist: Callable[[list[TaskRecord], str], None] | None = None,
    pause: float = 0.05,
    notes: list[str] | None = None,
    on_release: Release | None = None,
) -> list[TaskRecord]:
    """N agents pull from one queue. Whoever finishes first takes the next task.

    Agents stay loaded between layers. A download layer and an unpack layer are
    not started together: unpack waits on depends_on. When the queue is empty
    and nothing is left, that idle agent stops and on_release unloads it.
    The main model comes back only after the last agent has stopped.
    """
    by_id = {task.task_id: task for task in tasks}
    ready: asyncio.Queue[TaskRecord] = asyncio.Queue()
    parked: set[str] = set()
    stop = asyncio.Event()
    live = {"cap": 1}
    try:
        task_timeout = float(settings.get("task_timeout") or 180)
    except (TypeError, ValueError):
        task_timeout = 180.0
    try:
        retries = max(0, int(settings.get("retry_attempts") or 0))
    except (TypeError, ValueError):
        retries = 0

    def save(status: str) -> None:
        if persist is not None:
            persist(tasks, status)

    def fail_blocked() -> None:
        changed = True
        while changed:
            changed = False
            for task in tasks:
                if task.status in TERMINAL or task.task_id in parked:
                    continue
                bad = failed_dependencies(task, by_id)
                if not bad:
                    continue
                bits = []
                for dep_id in bad:
                    other = by_id.get(dep_id)
                    why = str(getattr(other, "error", "") or "") if other is not None else ""
                    bits.append(f"{dep_id}: {why}" if why else dep_id)
                task.status = "failed"
                task.error = "dependency failed (" + "; ".join(bits) + ")"
                task.finished_at = now_iso()
                changed = True

    def enqueue_ready() -> None:
        fail_blocked()
        waiting = [task for task in tasks if task.status in ("queued", "waiting")]
        waiting.sort(key=lambda task: (-int(task.priority), task.created_at, task.task_id))
        for task in waiting:
            if task.task_id in parked:
                continue
            if any(by_id.get(dep) is None or by_id[dep].status != "completed" for dep in task.depends_on):
                task.status = "waiting"
                continue
            parked.add(task.task_id)
            task.status = "ready"
            ready.put_nowait(task)

    def finished() -> bool:
        return all(task.status in TERMINAL for task in tasks)

    async def worker(worker_id: int) -> None:
        try:
            while not stop.is_set():
                if worker_id >= live["cap"]:
                    return
                try:
                    task = await asyncio.wait_for(ready.get(), timeout=0.2)
                except asyncio.TimeoutError:
                    if finished() or stop.is_set():
                        return
                    continue
                task.status = "running"
                task.started_at = task.started_at or now_iso()
                task.worker_id = f"worker-{worker_id}"
                task.attempts += 1
                deps = {}
                for dep in task.depends_on:
                    other = by_id.get(dep)
                    deps[dep] = compact(other) if other is not None else {}
                result = None
                error: BaseException | None = None
                for attempt in range(retries + 1):
                    try:
                        result = await asyncio.wait_for(run_one(task, deps), timeout=task_timeout)
                        error = None
                        break
                    except Exception as exc:
                        error = exc
                        if attempt < retries and retryable(exc):
                            task.attempts += 1
                            continue
                        break
                if error is not None:
                    if _memory_failure(error) and live["cap"] > 1:
                        live["cap"] -= 1
                        if notes is not None:
                            notes.append(f"Not enough memory. Agents reduced to {live['cap']}.")
                    task.status = "failed"
                    task.error = str(error)
                    task.finished_at = now_iso()
                else:
                    task.result = result if isinstance(result, dict) else {"summary": str(result or "")}
                    reported = str((task.result or {}).get("status") or "completed").lower()
                    task.status = "failed" if reported == "failed" else "completed"
                    if task.status == "failed" and not task.error:
                        task.error = str((task.result or {}).get("summary") or "worker failed")
                    task.finished_at = now_iso()
                ready.task_done()
                enqueue_ready()
                save("running")
                if finished():
                    stop.set()
                    return
        finally:
            if on_release is not None:
                try:
                    await on_release(worker_id)
                except Exception:
                    pass

    for task in tasks:
        if task.status not in TERMINAL:
            task.status = "queued"
            task.error = ""
    width = widest_layer(tasks)
    cap = min(max(1, int(max_agents or 1)), width, max(1, len(tasks))) if tasks else 0
    live["cap"] = max(1, cap) if tasks else 0
    if notes is not None and tasks:
        notes.append(f"{live['cap']} agent(s) for {len(tasks)} task(s). The widest layer has {width}.")
    enqueue_ready()
    save("running")
    if not tasks:
        return tasks
    if cancel is not None and cancel.is_set():
        for task in tasks:
            if task.status not in TERMINAL:
                task.status = "cancelled"
                task.error = "cancelled"
                task.finished_at = now_iso()
        save("cancelled")
        return tasks
    workers = [asyncio.create_task(worker(index)) for index in range(live["cap"])]

    async def watch() -> None:
        while not stop.is_set():
            if cancel is not None and cancel.is_set():
                for task in tasks:
                    if task.status not in TERMINAL:
                        task.status = "cancelled"
                        task.error = "cancelled"
                        task.finished_at = now_iso()
                stop.set()
                return
            enqueue_ready()
            if finished():
                stop.set()
                return
            await asyncio.sleep(max(pause, 0.05))

    await asyncio.gather(watch(), *workers)
    save("completed" if finished() else "failed")
    return tasks


async def run_queue(
    tasks: list[TaskRecord],
    run_one: RunOne,
    *,
    slots: Any,
    settings: dict[str, Any],
    cancel: asyncio.Event | None = None,
    persist: Callable[[list[TaskRecord], str], None] | None = None,
    pause: float = 0.05,
    max_waits: int = 3,
) -> list[TaskRecord]:
    """Legacy queue runner — creates one asyncio.Task per task.

    Kept for backwards compatibility. run_agent_pool is the path run_agents uses.
    """
    by_id = {task.task_id: task for task in tasks}
    active: dict[str, asyncio.Task] = {}
    waits = 0
    last_reason = ""
    frozen: tuple[int, str] | None = None
    spent = 0.0
    try:
        spend_limit = float(settings.get("spend_limit") or 0)
    except (TypeError, ValueError):
        spend_limit = 0.0
    last_launch = 0.0

    def save(status: str) -> None:
        if persist is not None:
            persist(tasks, status)

    def mark_bad_deps() -> None:
        for task in tasks:
            if task.status in TERMINAL or task.task_id in active:
                continue
            bad = failed_dependencies(task, by_id)
            if bad:
                bits = []
                for dep_id in bad:
                    other = by_id.get(dep_id)
                    why = ""
                    if other is not None:
                        why = str(other.error or "")
                        result = other.result if isinstance(other.result, dict) else {}
                        if not why:
                            found = result.get("problems") or []
                            why = str(found[0] if found else result.get("summary") or "")
                    bits.append(f"{dep_id}: {why}" if why else dep_id)
                task.status = "failed"
                task.error = "dependency failed (" + "; ".join(bits) + ")"
                task.finished_at = now_iso()

    while True:
        if cancel is not None and cancel.is_set():
            for task in tasks:
                if task.status not in TERMINAL and task.task_id not in active:
                    task.status = "cancelled"
                    task.error = "cancelled"
                    task.finished_at = now_iso()
            for job in active.values():
                job.cancel()
            if active:
                await asyncio.wait(set(active.values()), timeout=1)
            for task_id in list(active):
                task = by_id[task_id]
                if task.status == "running":
                    task.status = "cancelled"
                    task.error = "cancelled"
                    task.finished_at = now_iso()
            active.clear()
            save("cancelled")
            break

        mark_bad_deps()
        count, why = _slots(slots, settings)
        if not settings.get("auto_scale", True) and frozen is not None and frozen[0] > 0:
            count, why = frozen
        elif not settings.get("auto_scale", True) and count > 0:
            frozen = (count, why)
        if why:
            last_reason = why
        ready: list[TaskRecord] = []
        for task in tasks:
            if task.status in TERMINAL or task.task_id in active:
                continue
            if any(by_id[dep].status != "completed" for dep in task.depends_on if dep in by_id):
                task.status = "waiting"
                continue
            task.status = "queued"
            ready.append(task)
        ready.sort(key=lambda task: (-int(task.priority), task.created_at, task.task_id))

        room = count - len(active)
        if room > 0:
            running = [by_id[task_id] for task_id in active]
            for task in ready:
                if room <= 0:
                    break
                if conflicts(task, running):
                    continue
                if spend_limit and spent >= spend_limit:
                    for item in tasks:
                        if item.status not in TERMINAL and item.task_id not in active:
                            item.status = "failed"
                            item.error = "spend limit"
                            item.finished_at = now_iso()
                    break
                rpm = int(settings.get("api_rpm") or 0)
                if rpm > 0 and last_launch:
                    gap = 60.0 / rpm
                    delay = gap - (time.monotonic() - last_launch)
                    if delay > 0:
                        await asyncio.sleep(delay)
                task.status = "running"
                task.started_at = task.started_at or now_iso()
                task.worker_id = task.worker_id or f"worker-{task.task_id}"
                task.attempts += 1
                active[task.task_id] = asyncio.create_task(_guard(task, tasks, run_one, settings))
                last_launch = time.monotonic()
                running.append(task)
                room -= 1
            save("running")

        if not active:
            unfinished = [task for task in tasks if task.status not in TERMINAL]
            if not unfinished:
                break
            waits += 1
            if waits > max_waits:
                reason = last_reason or why or "Not enough resources"
                for task in unfinished:
                    task.status = "failed"
                    task.error = reason
                    task.finished_at = now_iso()
                save("failed")
                break
            await asyncio.sleep(pause)
            continue

        waits = 0
        done, _pending = await asyncio.wait(
            set(active.values()),
            timeout=0.1,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if not done:
            if cancel is not None and cancel.is_set():
                for job in active.values():
                    job.cancel()
            continue
        for job in done:
            task_id = next(key for key, value in active.items() if value is job)
            task = by_id[task_id]
            active.pop(task_id, None)
            try:
                result = job.result()
            except asyncio.CancelledError:
                task.status = "cancelled"
                task.error = "cancelled"
                task.finished_at = now_iso()
            except Exception as exc:
                attempts_left = task.attempts <= int(settings.get("retry_attempts") or 0)
                if retryable(exc) and attempts_left:
                    task.status = "queued"
                    task.error = str(exc)
                    delay = float(settings.get("retry_delay") or 0)
                    if delay > 0:
                        await asyncio.sleep(delay)
                else:
                    task.status = "failed"
                    task.error = str(exc)
                    task.finished_at = now_iso()
            else:
                task.result = result if isinstance(result, dict) else {"summary": str(result or "")}
                reported = str((task.result or {}).get("status") or "completed").lower()
                task.status = "failed" if reported == "failed" else "completed"
                if task.status == "failed" and not task.error:
                    task.error = str((task.result or {}).get("summary") or "worker failed")
                task.finished_at = now_iso()
                usage = (task.result or {}).get("usage") if isinstance(task.result, dict) else None
                if isinstance(usage, dict):
                    try:
                        spent += float(usage.get("cost") or 0)
                    except (TypeError, ValueError):
                        pass
            save("running")
    return tasks


async def _guard(task: TaskRecord, tasks: list[TaskRecord], run_one: RunOne, settings: dict[str, Any]) -> dict[str, Any]:
    deps = {}
    by_id = {item.task_id: item for item in tasks}
    for dep in task.depends_on:
        other = by_id.get(dep)
        deps[dep] = compact(other) if other is not None else {}
    timeout = float(settings.get("task_timeout") or 180)
    return await asyncio.wait_for(run_one(task, deps), timeout=timeout)
