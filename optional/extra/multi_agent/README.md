# Multi-agent Plugin for Kerniq v1.0.6

A separate Kerniq plugin. It is not part of the Kerniq kit. Put the `multi_agent` folder in `plugins/`.

## Quick Start

The plugin is off by default. While it is off, Kerniq behaves as before: the model is not offered `run_agents`, and no background request is sent.

1. Turn it on with **Enabled** in settings.
2. If this Kerniq process already had the plugin loaded, the command appears at once. If the process started while the plugin was off, restart once. A plugin that starts disabled is not loaded into memory.
3. The main model calls `run_agents` **once**. That call is the only model command this plugin adds. It is hidden in Plan mode.
4. The main model writes `system_prompt`. That text is the system prompt the agents see. They do **not** see the chat, so the prompt and each task must contain every fact they need.

## Task Dispatch Model (v1.0.6)

### Dynamic Agent Pool — one `run_agents` call, flexible execution

```
run_agents(
    system_prompt="You are a file worker...",
    goal="Build the documentation site",
    tasks=[
        {"task_id": "t1", "goal": "...", "instructions": "..."},
        {"task_id": "t2", "goal": "...", "instructions": "..."},
        ...
    ]
)
```

- **Number of agents** is determined by the main model's task count, capped at `maximum_agents`.  
  - If the model formulates 3 tasks → 3 agents start.
  - If the model formulates 12 tasks with `maximum_agents = 6` → 6 agents start, fill tasks from a shared pool, and **any agent that finishes early grabs the next available task**. There is no fixed assignment. One agent may complete 7 tasks while another completes just 5 — this is by design.
- Agents stay loaded and idle until the task pool is empty. When all tasks are done, they **unload** automatically (swap mode only).

### Dependency Stages (task_graph)

Tasks can declare `depends_on`. The scheduler respects these strictly:

```json
{
  "task_id": "unpack",
  "goal": "Unzip the archive",
  "instructions": "...",
  "depends_on": ["download"]
}
```

- A task with dependencies **waits** until all listed tasks complete successfully.
- If a dependency fails, all downstream tasks are marked `failed` immediately — no wasted work.
- The main model should structure tasks in logical stages: download → extract → process → package.

### Model Strategies

Two strategies control how the agent model interacts with the main model:

1. **Keep** (default):  
   - The main model stays loaded at all times.  
   - Agents use whatever model is currently active on the provider.  
   - `provider.model` is set to `background_model` before tasks dispatch so agents always target the correct model.

2. **Swap**:  
   - The main model is unloaded, the agent's model is loaded, tasks run, then the main model is **loaded first** (before unloading the agent) to guarantee it is never left without a model.
   - If loading fails during restore, the error is raised and logged — no silent loss of the main model.

## Critical Bug Fixes in v1.0.6

### Fix 1: Main Model Restore Order (`orchestrator.py::_restore`)

**Before (bug):** Agent model unloaded → then main model loaded. If loading failed, **both models were gone**.

```python
# OLD — WRONG ORDER
await provider.unload_model_instances(background)   # agent goes first
await provider.load_model(main_model)               # may fail → nothing left
```

**After (fixed):** Main model loaded **first**, then agent model unloaded. If loading fails, the error is caught but the agent model is still available as a fallback.

```python
# NEW — CORRECT ORDER
await provider.load_model(main_model)               # main model first
await provider.unload_model_instances(background)    # agent unloads after
```

### Fix 2: Model Delivery Verification (`orchestrator.py::_verify_agent_model`)

**Before (bug):** After loading the agent model, tasks were dispatched without verifying the model was actually responsive. If LM Studio loaded the model but it wasn't ready for inference, all tasks would timeout silently.

**After (fixed):** Before dispatching any task, a health check is performed:
1. `check_connection()` — lightweight ping to the provider
2. Fallback: `list_models()` — verify the agent model appears in loaded instances
3. If verification fails → tasks are **aborted**, not silently lost

### Fix 3: Provider Model Pointer (`tools/__init__.py::execute` + `orchestrator.py::_maybe_swap`)

**Before (bug):** In strategy "keep", after `_open_provider()` returned, the code overrode `model = main_model`, which pointed all agent generation back to the main model. Agents would either:
- Use a different model than expected
- Or fail because the provider's active model was reset mid-flight

**After (fixed):** The override is removed. `_maybe_swap()` correctly sets `provider.model` for both modes:
```python
# Keep mode — set without unloading anything
if background and hasattr(provider, "model"):
    if current != background:
        provider.model = background  # agents target this model

# Swap mode — after load_model completes
await provider.load_model(background)
provider.model = background  # explicit pointer update
```

### Fix 4: Agent Unload on Idle Pool (`orchestrator.py::_restore`)

**Before (bug):** In swap mode, if all tasks completed quickly, the agent model stayed loaded indefinitely.

**After (fixed):** After restoring the main model **successfully**, the agent model is unloaded in a separate step with its own timeout and error handling:
```python
await provider.load_model(main_model)  # guaranteed first
if background != main_model:
    await provider.unload_model_instances(background)  # cleanup after
```

## Every Task Goes in One Call

Tasks without `depends_on` run together, up to Maximum agents. A task with `depends_on` waits. **A separate call per task is not how parallelism works.**

## Agent Capabilities

A background agent gets the same number of steps as Kerniq's max iterations, and the same reply length when one is set. It does not stop after four tool calls. A call that failed is not run again with the same arguments. The shell uses Kerniq's auto-approve, host freedom, virtual environment, and denied-command list. Critical tools, including the shell, run only when Auto-approve is "all". `python -c`, network utilities, absolute paths, and disk-wiping commands stay denied.

## Timeouts

The call may run for:
```
model_load_timeout + (task_timeout × (retries + 1)) + model_unload_timeout
```
The ordinary 120 second tool limit does not apply. The ceiling is six hours. While the plugin is on, the Kerniq system prompt names the tool, the parallel limit, and the agent context from these settings.

## When the Plugin Is On — Main Model Becomes Read-Only

When the plugin is on, the main model keeps read-only tools plus `run_agents`. It does not edit files or run the shell. The agents do that work. An agent saying success is not proof. **The main model checks the files.**

## VRAM / RAM Limits

Two model strategies:

1. Keep the main model and fit the agents to it. Agents use the provider and model from the Agent tab. Nothing is unloaded.
2. Unload the main model and load the agents. Pick the provider and the model from the same lists as the Agent tab. They are not typed by hand. A local provider unloads the main model, loads the agents' model, and **loads the main model first** when the batch finishes so the chat can continue. If loading fails, the error is logged and the session must be restarted.

There is no cloud section and no switch that turns parallelism off. Agents run in parallel, up to the maximum and up to free memory. Timeouts are a number plus seconds, minutes, or hours. Video memory is measured for NVIDIA, AMD, and Intel. Nothing is pinned to one card size.

## Crash Recovery

Work left unfinished after a crash is marked `interrupted` and is **not** resumed. Server users do not share a queue.

## Known Limitations

This version has no model debate, cross-check, specialist roles, or vector memory. The task pool distributes work dynamically — one agent may complete more tasks than others depending on completion speed. This is intentional and efficient.
