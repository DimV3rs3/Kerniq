from multi_agent.core.task_graph import TaskGraphError, ready, validate_graph
from multi_agent.core.task_manager import TaskRecord, normalize_tasks


def _task(task_id, **kwargs):
    base = dict(parent_id="parent", goal="goal", instructions=task_id, created_at="t")
    base.update(kwargs)
    return TaskRecord(task_id=task_id, **base)


def test_cycle_is_rejected():
    tasks = [
        _task("a", depends_on=["b"]),
        _task("b", depends_on=["a"]),
    ]
    try:
        validate_graph(tasks)
    except TaskGraphError as exc:
        assert "cyclic" in str(exc)
    else:
        raise AssertionError("cycle was accepted")


def test_missing_dependency_is_rejected():
    try:
        validate_graph([_task("a", depends_on=["missing"])])
    except TaskGraphError:
        return
    raise AssertionError("missing dependency was accepted")


def test_ready_skips_a_task_whose_dependency_failed():
    first = _task("a", status="failed")
    second = _task("b", depends_on=["a"], status="queued")
    assert ready([first, second]) == []


def test_ready_waits_until_the_dependency_completes():
    first = _task("a", status="running")
    second = _task("b", depends_on=["a"])
    assert ready([first, second]) == []
    first.status = "completed"
    assert [item.task_id for item in ready([first, second])] == ["b"]


def test_normalize_requires_explicit_briefs():
    rows = normalize_tasks(
        [{"goal": "Read", "instructions": "Look at loader.py", "files": ["src/a.py"]}],
        "parent",
    )
    assert rows[0].task_id == "worker_001"
    assert rows[0].files == ["src/a.py"]
    try:
        normalize_tasks([{"goal": "only goal"}], "parent")
    except ValueError:
        return
    raise AssertionError("a brief without instructions was accepted")
