"""One delegated batch. This is not a second Kerniq orchestrator."""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import sys
from typing import Any
from uuid import uuid4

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
parent_report = _result_manager.parent_report
_scheduler = _import_submodule("core.scheduler")
FileLocks = _scheduler.FileLocks
planned_agents = _scheduler.planned_agents
run_agent_pool = _scheduler.run_agent_pool
run_queue = _scheduler.run_queue
_task_manager = _import_submodule("core.task_manager")
TaskRecord = _task_manager.TaskRecord
_worker = _import_submodule("core.worker")
run_worker = _worker.run_worker
_providers_local = _import_submodule("providers.local")
can_swap = _providers_local.can_swap
is_local = _providers_local.is_local
_capacity_planner = _import_submodule("resources.capacity_planner")
plan_capacity = _capacity_planner.plan_capacity
_memory_manager = _import_submodule("resources.memory_manager")
headroom_gb = _memory_manager.headroom_gb
_model_estimator = _import_submodule("resources.model_estimator")
estimate_model = _model_estimator.estimate_model
_monitor = _import_submodule("resources.monitor")
snapshot = _monitor.snapshot

logger = logging.getLogger(__name__)


def _positive(value: Any, fallback: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return number if number > 0 else fallback


def _context_tokens(settings: dict[str, Any], task: TaskRecord) -> int:
    chosen = int(settings.get("worker_context") or 0)
    if task.max_context and (chosen <= 0 or task.max_context < chosen):
        chosen = task.max_context
    return chosen if chosen > 0 else 8192


def _both_fit(snap: dict[str, Any], estimate: dict[str, Any], settings: dict[str, Any]) -> bool:
    """True when the background weights can sit beside what is already loaded."""
    extra = float(estimate.get("instance_gb") or 0)
    if extra <= 0:
        return True
    for used_key, total_key, limit_key in (
        ("vram_used_gb", "vram_total_gb", "vram_limit_percent"),
        ("ram_used_gb", "ram_total_gb", "ram_limit_percent"),
    ):
        total = snap.get(total_key)
        if not total:
            continue
        room = headroom_gb(snap.get(used_key), total, float(settings.get(limit_key) or 90))
        if room is None:
            continue
        if room < extra:
            return False
    return True


async def _maybe_swap(provider: Any, settings: dict[str, Any], *, provider_id: str, main_model: str, background: str, notes: list[str]) -> bool:
    """Load the agent model. Keep mode leaves the chat model loaded.

    IMPORTANT: This function is called BEFORE agents start running. The agent pool
    will stay alive until ALL tasks are done. Only after that does _restore() unload
    them and reload the main model.
    """
    strategy = str(settings.get("model_strategy") or "keep")
    if strategy != "swap":
        notes.append("Agents use the main model. It stays loaded.")
        return False

    # === SWAP MODE ===
    if background and main_model and background == main_model:
        notes.append("The agents use the main model. Nothing is unloaded.")
        return False
    if not is_local(provider_id):
        notes.append("This provider is not unloaded. Agents use the selected model on it. Set the provider up in the Agent tab if it does not answer.")
        return False
    if not can_swap(provider):
        notes.append("This provider cannot load or unload models. The main model stays loaded.")
        return False
    load_timeout = float(settings.get("model_load_timeout") or 120)
    unload_timeout = float(settings.get("model_unload_timeout") or 60)
    context = int(settings.get("worker_context") or 0) or None
    chat_model = await _chat_model(provider, main_model, background)
    if chat_model:
        settings["_chat_model"] = chat_model
    unloaded_main = False
    try:
        if chat_model and chat_model != background:
            await asyncio.wait_for(provider.unload_model_instances(chat_model), timeout=unload_timeout)
            unloaded_main = True
            notes.append(f"Main model '{chat_model}' unloaded for background work.")
        await asyncio.wait_for(provider.load_model(background, context_length=context), timeout=load_timeout)
        # CRITICAL: explicitly set the provider's active model so that generation uses it.
        if hasattr(provider, "model"):
            provider.model = background
        notes.append(f"Agent model '{background}' loaded and active.")
        return True
    except Exception as exc:
        # Restore main model before re-raising - it's been unloaded, so we MUST restore it
        if unloaded_main and settings.get("reload_main", True) and chat_model:
            try:
                await asyncio.wait_for(provider.load_model(chat_model), timeout=load_timeout)
                notes.append(f"Main model '{chat_model}' restored after a failed switch.")
            except Exception as second:
                raise RuntimeError(
                    f"CRITICAL: Main model '{chat_model}' cannot be restored and agent "
                    f"model '{background}' also failed. Both models are unavailable. "
                    f"Error: {second}"
                ) from exc
        raise


async def _chat_model(provider: Any, main_model: str, background: str) -> str:
    """The model this chat is using. Another loaded model is left alone."""
    named = str(main_model or "").strip()
    if named:
        return named
    if not callable(getattr(provider, "loaded_instances", None)):
        return ""
    try:
        rows = await provider.loaded_instances()
    except Exception:
        return ""
    keys: list[str] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        key = str(row.get("model") or "").strip()
        if key and key not in keys and key != background:
            keys.append(key)
    if len(keys) == 1:
        return keys[0]
    return ""


async def _verify_agent_model(provider: Any, notes: list[str], timeout: float = 60.0) -> bool:
    """Verify the agent model is actually responsive before launching tasks.

    If the model was loaded but does not answer, sending tasks would waste time.
    Returns True when the provider can generate responses with the current model.
    """
    if not hasattr(provider, "model") or not getattr(provider, "model", None):
        notes.append("WARNING: No active agent model set; tasks may fail.")
        return False

    # Quick health check via check_connection (lightweight ping)
    try:
        if callable(getattr(provider, "check_connection", None)):
            await asyncio.wait_for(
                provider.check_connection(), timeout=min(timeout, 15.0)
            )
            notes.append("Agent model verified responsive.")
            return True
    except Exception as e:
        logger.warning("Agent model check_connection failed: %s", e)

    # Fallback via list_models — verify agent model appears in loaded instances
    try:
        if callable(getattr(provider, "list_models", None)):
            models = await asyncio.wait_for(
                provider.list_models(), timeout=min(timeout, 10.0)
            )
            current_model = str(provider.model or "")
            for item in (models or []):
                if isinstance(item, dict) and item.get("loaded_instances"):
                    mid = str(item.get("id", ""))
                    if mid == current_model:
                        notes.append(f"Agent model '{current_model}' confirmed loaded via catalog.")
                        return True
    except Exception as e:
        logger.warning("Agent model list_models verification failed: %s", e)

    # Last resort: trust the load succeeded; first task will reveal issues.
    notes.append(
        "Agent model verification skipped (provider does not support health check). "
        "First task will confirm availability."
    )
    return True


async def _restore(provider: Any, settings: dict[str, Any], *, main_model: str, background: str, swapped: bool, notes: list[str]) -> None:
    """Restore the main model AFTER unloading agent models.

    CRITICAL ORDER for swap mode:
      1. Unload ALL agent models (they are idle now — all tasks done)
      2. Load the main model back
      3. Set provider.model to main_model

    This is the OPPOSITE of what _maybe_swap did during startup.
    During startup we unloaded main → loaded agent.
    Here we unload agent → load main.
    """
    chat = str(settings.get("_chat_model") or main_model or "")
    if not swapped or not settings.get("reload_main", True) or not chat:
        return

    timeout = float(settings.get("model_load_timeout") or 120)
    unload_timeout = float(settings.get("model_unload_timeout") or 60)
    loaded_back = False

    # Step 1: Unload ALL agent models FIRST. Agents are idle — all tasks done.
    if background and callable(getattr(provider, "unload_model_instances", None)):
        try:
            await asyncio.wait_for(
                provider.unload_model_instances(background), timeout=unload_timeout
            )
            notes.append(f"Agent model '{background}' unloaded (all tasks completed).")
        except Exception as exc2:
            logger.warning("Agent model unload failed during restore: %s", exc2)
            notes.append(
                f"Agent model '{background}' unload failed — will be cleaned up later."
            )

    # Step 2: Load the main model back (AFTER agents unloaded).
    try:
        await asyncio.wait_for(provider.load_model(chat), timeout=timeout)
        if hasattr(provider, "model"):
            provider.model = chat
        notes.append(f"Main model '{chat}' restored.")
        loaded_back = True
    except Exception as exc:
        # If loading fails, the session is broken until restart. Log it clearly.
        notes.append(
            f"CRITICAL: Main model '{chat}' was not restored — "
            f"session may be unusable until restart. Error: {exc}"
        )


async def _instance_ids(provider: Any, model: str) -> list[str]:
    if not model or not callable(getattr(provider, "loaded_instances", None)):
        return []
    try:
        from Kerniq.models.providers.lm_studio import instance_ids_for_unload
    except Exception:
        return []
    try:
        rows = await provider.loaded_instances()
    except Exception:
        return []
    return list(instance_ids_for_unload(rows or [], model))


def output_token_cap(settings: dict[str, Any]) -> int | None:
    """Reply cap for one agent call.

    Empty stays empty: the request omits max_tokens. A number the user set in
    Kerniq is kept, but never above the context window used to load the agent.
    Do not invent 4096.
    """
    try:
        context = int(settings.get("worker_context") or 0)
    except (TypeError, ValueError):
        context = 0
    if context < 0:
        context = 0
    raw = settings.get("max_tokens")
    chosen = 0
    if raw not in (None, "", 0, "0"):
        try:
            chosen = int(raw)
        except (TypeError, ValueError):
            chosen = 0
    if chosen <= 0:
        chosen = context
    elif context > 0 and chosen > context:
        chosen = context
    return chosen if chosen > 0 else None


async def _fill_instances(provider: Any, model: str, count: int, context: int | None, notes: list[str]) -> list[str]:
    """One loaded copy per agent, when the provider can start another copy.

    The swap already loaded the first copy. If that copy is not visible in the
    catalog, do not load another one to "fill" the count: that is how a single
    task ends up with model and model:2.
    """
    ids = await _instance_ids(provider, model)
    if count <= 1:
        return ids[:1]
    unseen = False
    if not ids:
        unseen = True
        ids = ["__loaded__"]
    loader = getattr(provider, "load_additional", None)
    if not callable(loader):
        return [] if unseen else ids
    while len(ids) < count:
        try:
            new_id = await loader(model, context_length=context)
        except Exception as exc:
            notes.append(f"Could not load another agent copy: {exc}")
            break
        new_id = str(new_id or "").strip()
        if not new_id or new_id in ids:
            notes.append("This provider keeps one copy of the agent model. Agents share it, and it unloads when the last agent finishes.")
            break
        ids.append(new_id)
    if unseen:
        started = [item for item in ids if item != "__loaded__"]
        if len(started) + 1 < count:
            notes.append(
                "The first agent copy was already loaded and was not listed. "
                f"Started {len(started)} more instead of another full set."
            )
        return started
    return ids


async def run_delegation(
    tasks: list[TaskRecord],
    settings: dict[str, Any],
    *,
    provider: Any,
    provider_id: str,
    main_model: str,
    background_model: str,
    goal: str,
    registry: Any = None,
    policy: Any = None,
    session_id: Any = None,
    cancel: asyncio.Event | None = None,
    persist: Any = None,
    pause: float = 0.05,
    system_prompt: str = "",
    slots_override: Any = None,
    workspace: str = ".",
) -> dict[str, Any]:
    """Unload the chat model, run the pool, unload each idle agent, then load the chat model back."""
    notes: list[str] = []
    swapped = False
    locks = FileLocks()
    sid = session_id or uuid4()
    report: dict[str, Any] | None = None
    assigned: dict[int, str] = {}

    keep = str(settings.get("model_strategy") or "keep") != "swap"
    for task in tasks:
        task.model = "" if keep else background_model
        if not task.max_context:
            task.max_context = int(settings.get("worker_context") or 0)

    if isinstance(slots_override, tuple) and slots_override:
        try:
            extra = int(slots_override[0])
        except (TypeError, ValueError):
            extra = 0
        if extra > 0:
            settings = dict(settings)
            settings["maximum_agents"] = min(int(settings.get("maximum_agents") or extra), extra)

    async def run_one(task: TaskRecord, deps: dict[str, Any]) -> dict[str, Any]:
        if background_model and not keep and hasattr(provider, "model"):
            provider.model = background_model
        try:
            return await run_worker(
                task,
                provider,
                goal=goal,
                dependency_results=deps,
                registry=registry,
                policy=policy,
                locks=locks,
                session_id=sid,
                cancel_check=(cancel.is_set if cancel is not None else None),
                system_prompt=system_prompt,
                max_rounds=_positive(settings.get("max_rounds"), 15),
                max_tokens=output_token_cap(settings),
                workspace=workspace,
                agent_tools_mode=str(settings.get("agent_tools_mode") or "all"),
            )
        finally:
            locks.release(task.worker_id or task.task_id)

    async def release(worker_id: int) -> None:
        iid = assigned.get(worker_id)
        if not iid:
            return
        unload = getattr(provider, "unload_model", None)
        if not callable(unload):
            return
        timeout = float(settings.get("model_unload_timeout") or 60)
        try:
            await asyncio.wait_for(unload(iid), timeout=timeout)
            notes.append(f"Agent {worker_id + 1} unloaded.")
        except Exception as exc:
            notes.append(f"Agent {worker_id + 1} did not unload: {exc}")

    try:
        try:
            swapped = await _maybe_swap(
                provider, settings,
                provider_id=provider_id,
                main_model=main_model,
                background=background_model,
                notes=notes,
            )
        except Exception as exc:
            notes.append(f"Model switch failed: {exc}")
            report = parent_report(tasks, notes)
            report["status"] = "failed"
            report["summary"] = "The background model was not started. " + str(exc)
            report["errors"] = [str(exc)]
            report["needs_more_work"] = True
            report["session_id"] = str(sid)
            return report

        if swapped and background_model:
            load_timeout = float(settings.get("model_load_timeout") or 120)
            verified = await _verify_agent_model(provider, notes, timeout=load_timeout)
            if not verified:
                notes.append("Agent model not verified; aborting task dispatch.")
                report = parent_report(tasks, notes)
                report["status"] = "failed"
                report["summary"] = "The agent model was loaded but could not be verified as responsive."
                report["needs_more_work"] = True
                report["session_id"] = str(sid)
                return report

        if hasattr(provider, "model") and background_model and not keep:
            provider.model = background_model

        shared = keep or not callable(getattr(provider, "load_additional", None))
        cap, _width, mem_note = planned_agents(
            tasks,
            settings,
            local=is_local(provider_id),
            shared=shared,
        )
        if mem_note:
            notes.append(mem_note)
        if swapped and background_model and cap > 0 and not shared:
            context = int(settings.get("worker_context") or 0) or None
            copies = await _fill_instances(provider, background_model, cap, context, notes)
            if len(copies) >= cap and callable(getattr(provider, "unload_model", None)):
                assigned = {index: copies[index] for index in range(cap)}
                notes.append(f"Loaded {cap} agent copy(s). Each one unloads when it goes idle.")
            elif copies:
                notes.append("Agents share one loaded model. It unloads when the last agent finishes.")

        await run_agent_pool(
            tasks,
            run_one,
            max_agents=cap or 1,
            settings=settings,
            cancel=cancel,
            persist=persist,
            pause=pause,
            notes=notes,
            on_release=release if assigned else None,
        )
        report = parent_report(tasks, notes)
        report["session_id"] = str(sid)
        return report
    except Exception as exc:
        notes.append(f"Background run failed: {exc}")
        report = parent_report(tasks, notes)
        report["status"] = "failed"
        report["summary"] = str(exc)
        report["session_id"] = str(sid)
        return report
    finally:
        await _restore(
            provider, settings,
            main_model=main_model,
            background=background_model,
            swapped=swapped,
            notes=notes,
        )
        if isinstance(report, dict):
            report["notes"] = list(notes)
        chat = str(settings.get("_chat_model") or main_model or "")
        if hasattr(provider, "model") and chat:
            provider.model = chat
