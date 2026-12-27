"""Planner (spec part 2.5).

Converts a high-level goal into an ordered plan of steps with explicit
dependencies. Two planners ship:

- DeterministicPlanner: from an explicit action list (the model-free path).
- LlmPlanner (stage 5/6): goal decomposition via the Model Router.

A step carries verification criteria and a retry policy; the Orchestrator
executes the plan in dependency order.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

from .errors import CIEError
from .contracts import ActionSpec, new_id


class PlanValidationError(CIEError):
    code = "PLAN_INVALID"


@dataclass
class PlanStep:
    step_id: str
    action: ActionSpec
    depends_on: list[str] = field(default_factory=list)
    #: Verification criteria interpreted by VerificationEngine. Empty means
    #: the step result is taken at face value (verified=False).
    verify: dict[str, Any] = field(default_factory=dict)
    max_retries: int = 0
    #: Non-idempotent steps must not be auto-retried (spec part 7.4).
    idempotent: bool = True
    timeout: float = 30.0

    def __post_init__(self) -> None:
        if not self.step_id:
            self.step_id = new_id("step")


@dataclass
class TaskPlan:
    task_id: str
    goal: str
    steps: list[PlanStep] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        ids = [s.step_id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise PlanValidationError("Duplicate step ids in plan")
        id_set = set(ids)
        for step in self.steps:
            for dep in step.depends_on:
                if dep not in id_set:
                    raise PlanValidationError(
                        f"Step '{step.step_id}' depends on unknown step '{dep}'"
                    )
        # Cycle detection (Kahn).
        indegree = {s.step_id: 0 for s in self.steps}
        children: dict[str, list[str]] = {s.step_id: [] for s in self.steps}
        for step in self.steps:
            for dep in step.depends_on:
                indegree[step.step_id] += 1
                children[dep].append(step.step_id)
        queue = [sid for sid, d in indegree.items() if d == 0]
        visited = 0
        while queue:
            sid = queue.pop()
            visited += 1
            for child in children[sid]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    queue.append(child)
        if visited != len(self.steps):
            raise PlanValidationError("Plan contains a dependency cycle")

    def topological_order(self) -> list[PlanStep]:
        self.validate()
        # Stable topological order: among steps whose dependencies are already
        # satisfied, preserve the plan's declaration order. Step ids are random
        # hex (new_id), so sorting by id alone would shuffle independent steps
        # and make execution order nondeterministic run-to-run.
        index_of = {s.step_id: i for i, s in enumerate(self.steps)}
        indegree = {s.step_id: 0 for s in self.steps}
        children: dict[str, list[str]] = {s.step_id: [] for s in self.steps}
        by_id = {s.step_id: s for s in self.steps}
        for step in self.steps:
            for dep in step.depends_on:
                indegree[step.step_id] += 1
                children[dep].append(step.step_id)
        queue = sorted((sid for sid, d in indegree.items() if d == 0),
                       key=index_of.__getitem__)
        order: list[PlanStep] = []
        while queue:
            sid = queue.pop(0)
            order.append(by_id[sid])
            newly_ready: list[str] = []
            for child in children[sid]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    newly_ready.append(child)
            newly_ready.sort(key=index_of.__getitem__)
            queue.extend(newly_ready)
        return order


class Planner(ABC):
    @abstractmethod
    def plan(self, goal: str, context: dict[str, Any] | None = None) -> TaskPlan:
        ...


class DeterministicPlanner(Planner):
    """Builds a plan from explicit actions.

    Accepts action dicts; an optional ``depends_on`` list per action wires the
    DAG. Missing required parameters are reported, not invented (spec 2.5).
    """

    #: Action types whose absence of params is always an error.
    def plan(self, goal: str, context: dict[str, Any] | None = None) -> TaskPlan:
        context = context or {}
        actions = context.get("actions") or []
        if not isinstance(actions, list) or not actions:
            raise PlanValidationError("DeterministicPlanner requires a non-empty 'actions' context")
        steps: list[PlanStep] = []
        id_map: dict[str, str] = {}
        for item in actions:
            if not isinstance(item, dict) or "type" not in item:
                raise PlanValidationError(f"Action entry must be an object with 'type': {item!r}")
            action = ActionSpec(
                action_type=str(item["type"]),
                params=dict(item.get("params") or {}),
                target=str(item.get("target") or ""),
                timeout=float(item.get("timeout") or 30.0),
                action_id=str(item["id"]) if item.get("id") else "",
            )
            step = PlanStep(
                step_id="",
                action=action,
                depends_on=[str(d) for d in (item.get("depends_on") or [])],
                verify=dict(item.get("verify") or {}),
                max_retries=int(item.get("max_retries") or 0),
                idempotent=bool(item.get("idempotent", True)),
                timeout=action.timeout,
            )
            steps.append(step)
            id_map[action.action_id] = step.step_id
        # Remap dependency references from action ids to step ids when the
        # caller used action ids.
        for step in steps:
            step.depends_on = [id_map.get(d, d) for d in step.depends_on]
        plan = TaskPlan(task_id=new_id("task"), goal=goal, steps=steps)
        plan.validate()
        return plan