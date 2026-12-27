import asyncio

from multi_agent.core.scheduler import FileLocks, run_agent_pool, run_queue, widest_layer
from multi_agent.core.task_manager import TaskRecord


def _task(task_id, **kwargs):
    data = dict(parent_id="parent", goal="goal", instructions=task_id, created_at=task_id, priority=0, depends_on=[], files=[], read_only=False)
    data.update(kwargs)
    return TaskRecord(task_id=task_id, **data)


def _settings(**extra):
    base = {
        "parallel": True,
        "maximum_agents": 2,
        "retry_attempts": 1,
        "retry_delay": 0,
        "task_timeout": 5,
        "auto_scale": True,
        "api_rpm": 0,
        "spend_limit": 0,
    }
    base.update(extra)
    return base


def _ok(summary="done"):
    return {
        "status": "completed",
        "summary": summary,
        "detail": "",
        "created_files": [],
        "changed_files": [],
        "problems": [],
        "errors": [],
        "needs_more_work": False,
        "usage": {},
    }


def test_ten_tasks_never_exceed_two_workers():
    state = {"current": 0, "peak": 0}

    async def run_one(task, deps):
        state["current"] += 1
        state["peak"] = max(state["peak"], state["current"])
        await asyncio.sleep(0.02)
        state["current"] -= 1
        return _ok(task.task_id)

    tasks = [_task(f"t{i}") for i in range(10)]
    asyncio.run(run_queue(tasks, run_one, slots=2, settings=_settings(), pause=0.01, max_waits=2))
    assert state["peak"] <= 2
    assert state["peak"] == 2
    assert all(task.status == "completed" for task in tasks)


def test_same_file_writers_do_not_overlap_and_readers_may():
    active = set()
    overlap = {"write": False, "read": False}

    async def write(task, deps):
        if task.files[0] in active:
            overlap["write"] = True
        active.add(task.files[0])
        await asyncio.sleep(0.04)
        active.discard(task.files[0])
        return _ok()

    tasks = [_task("a", files=["same.py"]), _task("b", files=["same.py"])]
    asyncio.run(run_queue(tasks, write, slots=2, settings=_settings(), pause=0.01))
    assert overlap["write"] is False
    assert all(task.status == "completed" for task in tasks)

    async def read(task, deps):
        if task.files[0] in active:
            overlap["read"] = True
        active.add(task.files[0])
        await asyncio.sleep(0.04)
        active.discard(task.files[0])
        return _ok()

    readers = [_task("c", files=["same.py"], read_only=True), _task("d", files=["same.py"], read_only=True)]
    asyncio.run(run_queue(readers, read, slots=2, settings=_settings(), pause=0.01))
    assert overlap["read"] is True


def test_dependency_order_and_failed_dependency_skips_the_child():
    order = []

    async def run_one(task, deps):
        order.append(task.task_id)
        if task.task_id == "a":
            raise RuntimeError("boom")
        assert "a" not in deps or deps["a"]["status"] == "completed"
        return _ok(task.task_id)

    tasks = [
        _task("a"),
        _task("b", depends_on=["a"]),
        _task("c"),
    ]
    asyncio.run(run_queue(tasks, run_one, slots=2, settings=_settings(retry_attempts=0), pause=0.01))
    assert "b" not in order
    assert "a" in order and "c" in order
    assert next(task for task in tasks if task.task_id == "b").error == "dependency failed (a: boom)"


def test_http_429_is_retried_and_a_hard_error_does_not_stop_the_other_task():
    calls = {"n": 0}

    async def flaky(task, deps):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("HTTP 429")
        return _ok("retried")

    done = asyncio.run(run_queue([_task("only")], flaky, slots=1, settings=_settings(), pause=0.01))
    assert done[0].status == "completed"
    assert calls["n"] == 2

    seen = []

    async def mixed(task, deps):
        seen.append(task.task_id)
        if task.task_id == "bad":
            raise ValueError("bad brief")
        return _ok()

    mixed_tasks = [_task("bad"), _task("good")]
    asyncio.run(run_queue(mixed_tasks, mixed, slots=2, settings=_settings(retry_attempts=0), pause=0.01))
    assert {task.task_id: task.status for task in mixed_tasks} == {"bad": "failed", "good": "completed"}


def test_cancel_marks_queued_work_and_does_not_start_it():
    called = []

    async def run_one(task, deps):
        called.append(task.task_id)
        return _ok()

    cancel = asyncio.Event()
    cancel.set()
    tasks = [_task("a"), _task("b")]
    asyncio.run(run_queue(tasks, run_one, slots=2, settings=_settings(), cancel=cancel, pause=0.01))
    assert called == []
    assert all(task.status == "cancelled" for task in tasks)


def test_cancel_during_a_run_stops_the_rest():
    cancel = asyncio.Event()

    async def run_one(task, deps):
        if task.task_id == "a":
            cancel.set()
            return _ok()
        return _ok()

    tasks = [_task("a"), _task("b"), _task("c")]
    asyncio.run(run_queue(tasks, run_one, slots=1, settings=_settings(), cancel=cancel, pause=0.01))
    assert next(task for task in tasks if task.task_id == "a").status == "completed"
    assert all(task.status == "cancelled" for task in tasks if task.task_id != "a")


def test_zero_capacity_fails_without_calling_the_worker():
    called = []

    async def run_one(task, deps):
        called.append(task.task_id)
        return _ok()

    tasks = [_task("a")]
    asyncio.run(run_queue(
        tasks,
        run_one,
        slots=lambda: (0, "Not enough VRAM"),
        settings=_settings(),
        pause=0.01,
        max_waits=0,
    ))
    assert called == []
    assert tasks[0].status == "failed"
    assert "VRAM" in tasks[0].error


def test_file_locks_let_readers_share_and_block_a_writer():
    locks = FileLocks()
    assert locks.acquire("a", ["same.py"], read_only=True)
    assert locks.acquire("b", ["same.py"], read_only=True)
    assert locks.acquire("c", ["same.py"], read_only=False) is False
    locks.release("a")
    locks.release("b")
    assert locks.acquire("c", ["same.py"], read_only=False)
    assert locks.acquire("d", ["same.py"], read_only=False) is False


def test_agents_pull_the_next_layer_instead_of_cancelling_it():
    order = []

    async def run_one(task, deps):
        order.append(task.task_id)
        await asyncio.sleep(0.05)
        return _ok(task.task_id)

    tasks = [
        _task("download"),
        _task("unpack", depends_on=["download"]),
        _task("edit", depends_on=["unpack"]),
        _task("other"),
    ]
    assert widest_layer(tasks) == 2
    asyncio.run(run_agent_pool(tasks, run_one, max_agents=6, settings=_settings(maximum_agents=6), pause=0.01))
    assert [task.status for task in tasks] == ["completed"] * 4
    assert order.index("download") < order.index("unpack") < order.index("edit")
    assert "other" in order
    assert all("cancelled" not in (task.error or "") for task in tasks)


def test_an_agent_unloads_only_after_its_queue_is_empty():
    released = []

    async def run_one(task, deps):
        await asyncio.sleep(0.01)
        return _ok(task.task_id)

    async def on_release(worker_id):
        released.append((worker_id, []))

    tasks = [
        _task("download"),
        _task("unpack", depends_on=["download"]),
    ]
    assert widest_layer(tasks) == 1
    asyncio.run(run_agent_pool(
        tasks, run_one, max_agents=4, settings=_settings(maximum_agents=4), pause=0.01, on_release=on_release,
    ))
    assert [task.status for task in tasks] == ["completed", "completed"]
    assert released == [(0, [])]
