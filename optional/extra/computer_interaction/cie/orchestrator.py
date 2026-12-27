"""Orchestrator (spec part 2.4).

Owns the task finite state machine and the execution loop:

CREATED -> VALIDATING -> PLANNING -> EXECUTING -> VERIFYING -> COMPLETED

with WAITING_FOR_APPROVAL / PAUSED / RECOVERING / FAILED / CANCELLED /
TIMED_OUT as terminal or intermediate states. Transitions are validated
against an explicit table; illegal transitions raise.

Tasks run on background threads so the MCP/agent loop stays responsive.
Cancellation is cooperative: a per-task event is checked between steps and
by every action (Emergency Stop cancels all tasks).
"""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .errors import CIEError
from .contracts import ActionSpec, ActionResult, TaskState, new_id
from .planner import DeterministicPlanner, Planner, TaskPlan
from .recovery.engine import RecoveryEngine
from .verification.engine import VerificationEngine, VerificationResult


class TaskNotFoundError(CIEError):
    code = "TASK_NOT_FOUND"


#: Allowed FSM transitions (spec part 2.4).
_TRANSITIONS: dict[TaskState, set[TaskState]] = {
    TaskState.CREATED: {TaskState.VALIDATING, TaskState.CANCELLED, TaskState.FAILED},
    TaskState.VALIDATING: {TaskState.PLANNING, TaskState.FAILED, TaskState.CANCELLED},
    TaskState.PLANNING: {TaskState.EXECUTING, TaskState.WAITING_FOR_APPROVAL,
                          TaskState.FAILED, TaskState.CANCELLED, TaskState.TIMED_OUT},
    TaskState.EXECUTING: {TaskState.VERIFYING, TaskState.RECOVERING, TaskState.PAUSED,
                           TaskState.WAITING_FOR_APPROVAL, TaskState.FAILED,
                           TaskState.CANCELLED, TaskState.TIMED_OUT},
    TaskState.VERIFYING: {TaskState.COMPLETED, TaskState.EXECUTING, TaskState.RECOVERING,
                           TaskState.FAILED, TaskState.CANCELLED},
    TaskState.WAITING_FOR_APPROVAL: {TaskState.EXECUTING, TaskState.FAILED,
                                       TaskState.CANCELLED, TaskState.TIMED_OUT},
    TaskState.RECOVERING: {TaskState.EXECUTING, TaskState.FAILED, TaskState.CANCELLED},
    TaskState.PAUSED: {TaskState.EXECUTING, TaskState.CANCELLED, TaskState.TIMED_OUT},
    TaskState.COMPLETED: set(),
    TaskState.FAILED: set(),
    TaskState.CANCELLED: set(),
    TaskState.TIMED_OUT: set(),
}


@dataclass
class Task:
    task_id: str
    goal: str
    session_id: str = ""
    state: TaskState = TaskState.CREATED
    plan: Optional[TaskPlan] = None
    actions: list[dict[str, Any]] = field(default_factory=list)
    results: list[ActionResult] = field(default_factory=list)
    verifications: list[VerificationResult] = field(default_factory=list)
    error: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    deadline: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "goal": self.goal,
            "session_id": self.session_id,
            "state": self.state.value,
            "steps": len(self.plan.steps) if self.plan else 0,
            "results": [r.to_dict() for r in self.results],
            "verifications": [v.to_dict() for v in self.verifications],
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class Orchestrator:
    def __init__(self, engine, *, planner: Optional[Planner] = None,
                 recovery: Optional[RecoveryEngine] = None,
                 task_timeout: float = 600.0) -> None:
        self._engine = engine
        self._planner: Planner = planner or DeterministicPlanner()
        self._recovery = recovery or RecoveryEngine()
        self._verification = VerificationEngine(engine)
        self._tasks: dict[str, Task] = {}
        self._lock = threading.RLock()
        self._task_timeout = task_timeout

    # ---- public API -----------------------------------------------------------------

    def submit(self, goal: str, *, actions: list[dict[str, Any]] | None = None,
                session_id: str = "", timeout: Optional[float] = None) -> Task:
        """Submit a task; execution starts on a background thread."""
        task = Task(
            task_id=new_id("task"),
            goal=goal,
            session_id=session_id,
            actions=list(actions or []),
            deadline=time.monotonic() + (timeout or self._task_timeout),
        )
        with self._lock:
            self._tasks[task.task_id] = task
        thread = threading.Thread(
            target=self._run, args=(task,), name=f"cie-task-{task.task_id}", daemon=True
        )
        thread.start()
        return task

    def cancel(self, task_id: str) -> Task:
        task = self._get(task_id)
        task.cancel_event.set()
        with self._lock:
            task.updated_at = time.time()
        return task

    def get(self, task_id: str) -> Task:
        return self._get(task_id)

    def list(self, *, limit: int = 50) -> list[Task]:
        with self._lock:
            tasks = sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)
        return tasks[:limit]

    def _get(self, task_id: str) -> Task:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            raise TaskNotFoundError(f"Unknown task: {task_id}")
        return task

    def _transition(self, task: Task, new_state: TaskState) -> None:
        with self._lock:
            allowed = _TRANSITIONS.get(task.state, set())
            if new_state not in allowed:
                raise CIEError(
                    f"Illegal task transition {task.state.value} -> {new_state.value}",
                    code="TASK_FSM",
                )
            task.state = new_state
            task.updated_at = time.time()
            self._engine.audit.record(
                "task_state", session_id=task.session_id,
                detail={"task_id": task.task_id, "state": new_state.value},
            )

    # ---- execution loop ------------------------------------------------------------------

    def _run(self, task: Task) -> None:
        try:
            self._transition(task, TaskState.VALIDATING)
            self._validate(task)

            self._transition(task, TaskState.PLANNING)
            plan = self._planner.plan(task.goal, {"actions": self._task_actions(task)})
            plan.validate()
            task.plan = plan

            self._transition(task, TaskState.EXECUTING)
            # Each task thread gets its own event loop; engine.execute and
            # recovery.run_step are async.
            asyncio.run(self._execute_async(task))
        except Exception as exc:
            task.error = f"{type(exc).__name__}: {exc}"
            self._engine.audit.record(
                "task_failed", session_id=task.session_id,
                detail={"task_id": task.task_id, "error": task.error},
            )
            self._safe_transition(task, TaskState.FAILED)

    def _task_actions(self, task: Task) -> list[dict[str, Any]]:
        return task.actions

    def _validate(self, task: Task) -> None:
        self._engine.emergency.check()
        if task.cancel_event.is_set():
            self._safe_transition(task, TaskState.CANCELLED)
            raise CIEError("Task cancelled before validation", code="CANCELLED")
        if task.deadline is not None and time.monotonic() > task.deadline:
            self._safe_transition(task, TaskState.TIMED_OUT)
            raise CIEError("Task timed out before start", code="TIMEOUT")

    async def _execute_async(self, task: Task) -> None:
        assert task.plan is not None
        order = task.plan.topological_order()
        completed: set[str] = set()
        failed = False
        for step in order:
            self._engine.emergency.check()
            if task.cancel_event.is_set():
                self._safe_transition(task, TaskState.CANCELLED)
                return
            if task.deadline is not None and time.monotonic() > task.deadline:
                self._safe_transition(task, TaskState.TIMED_OUT)
                return
            # Dependency gate: a step whose deps failed is skipped.
            if any(dep not in completed for dep in step.depends_on):
                task.results.append(ActionResult(
                    action_id=step.step_id, action_type=step.action.action_type,
                    success=False, status="skipped",
                    error="dependency not satisfied",
                ))
                failed = True
                continue

            result = await self._recovery.run_step(self._engine, step, task.session_id)
            task.results.append(result)
            if result.success:
                completed.add(step.step_id)
                if step.verify:
                    self._transition(task, TaskState.VERIFYING)
                    verification = self._verification.verify(step.verify)
                    task.verifications.append(verification)
                    if verification.status == "failed":
                        failed = True
                        self._safe_transition(task, TaskState.EXECUTING)
                    else:
                        self._transition(task, TaskState.EXECUTING)
            else:
                failed = True
                if result.status == "denied":
                    # Approval-required: task waits, caller resolves via approve.
                    self._safe_transition(task, TaskState.WAITING_FOR_APPROVAL)
                    return

        # Spec FSM: EXECUTING -> VERIFYING -> COMPLETED. Route the final state
        # through VERIFYING so the transition table stays authoritative.
        final = TaskState.COMPLETED if not failed else TaskState.FAILED
        if task.state is TaskState.EXECUTING:
            self._transition(task, TaskState.VERIFYING)
        self._safe_transition(task, final)

    def _safe_transition(self, task: Task, new_state: TaskState) -> None:
        try:
            self._transition(task, new_state)
        except CIEError:
            # Already terminal or cancelled; keep the last legal state.
            pass