"""Unit tests: planner (DAG validation, topology)."""

import pytest

from cie.planner import DeterministicPlanner, PlanStep, TaskPlan, PlanValidationError
from cie.contracts import ActionSpec


def _plan(actions):
    return DeterministicPlanner().plan("goal", {"actions": actions})


def test_linear_plan():
    plan = _plan([
        {"type": "clipboard_write", "params": {"text": "a"}},
        {"type": "clipboard_read", "depends_on": []},
    ])
    assert len(plan.steps) == 2
    order = plan.topological_order()
    assert len(order) == 2


def test_unknown_dependency_rejected():
    with pytest.raises(PlanValidationError):
        _plan([
            {"type": "clipboard_read", "depends_on": ["nope"]},
        ])


def test_cycle_rejected():
    # Build a cycle manually through step ids.
    plan = TaskPlan(task_id="t", goal="g")
    s1 = PlanStep(step_id="s1", action=ActionSpec(action_type="clipboard_read"))
    s2 = PlanStep(step_id="s2", action=ActionSpec(action_type="clipboard_read"))
    s1.depends_on = ["s2"]
    s2.depends_on = ["s1"]
    plan.steps = [s1, s2]
    with pytest.raises(PlanValidationError):
        plan.validate()


def test_duplicate_ids_rejected():
    plan = TaskPlan(task_id="t", goal="g")
    s1 = PlanStep(step_id="same", action=ActionSpec(action_type="clipboard_read"))
    s2 = PlanStep(step_id="same", action=ActionSpec(action_type="clipboard_read"))
    plan.steps = [s1, s2]
    with pytest.raises(PlanValidationError):
        plan.validate()


def test_topological_order_respects_deps():
    plan = TaskPlan(task_id="t", goal="g")
    a = PlanStep(step_id="a", action=ActionSpec(action_type="clipboard_read"))
    b = PlanStep(step_id="b", action=ActionSpec(action_type="clipboard_read"), depends_on=["a"])
    c = PlanStep(step_id="c", action=ActionSpec(action_type="clipboard_read"), depends_on=["a"])
    plan.steps = [b, a, c]
    order = [s.step_id for s in plan.topological_order()]
    assert order.index("a") < order.index("b")
    assert order.index("a") < order.index("c")


def test_topological_order_is_stable_for_independent_steps():
    # Regression: independent steps must execute in declaration order, not in
    # random order sorted by random hex step ids. Nondeterministic order made
    # timing-sensitive live scenarios (e.g. window killed mid-task) flaky.
    plan = _plan([
        {"type": "semantic_get_text", "params": {"control_type": "Edit"}},
        {"type": "run_command", "params": {"command": "cmd"}},
        {"type": "semantic_get_text", "params": {"control_type": "Edit"}},
        {"type": "semantic_get_text", "params": {"control_type": "Edit"}},
    ])
    types = [s.action.action_type for s in plan.topological_order()]
    assert types == [
        "semantic_get_text", "run_command",
        "semantic_get_text", "semantic_get_text",
    ]
    # Repeated plans with random ids keep declaration order deterministically.
    for _ in range(20):
        p = _plan([
            {"type": "clipboard_write", "params": {"text": "a"}},
            {"type": "clipboard_read"},
            {"type": "clipboard_clear"},
        ])
        types = [s.action.action_type for s in p.topological_order()]
        assert types == ["clipboard_write", "clipboard_read", "clipboard_clear"]


def test_empty_actions_rejected():
    with pytest.raises(PlanValidationError):
        DeterministicPlanner().plan("goal", {"actions": []})


def test_step_ids_unique_when_not_given():
    plan = _plan([
        {"type": "clipboard_read"},
        {"type": "clipboard_read"},
    ])
    ids = [s.step_id for s in plan.steps]
    assert len(ids) == len(set(ids))