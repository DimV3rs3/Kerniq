# Changelog

## [0.1.13] — 2026-12-27

- This is the version in the manifest. The plugin loads on Kerniq 0.2.x.
- Notes below are the history that was already in this file.

## [1.0.12]

- Keep mode stays on the chat model. An empty agent model is no longer named "agent", and that name is not sent to the provider.
- Keep mode does not plan a second copy of the weights. Swap still loads another copy only when the provider can, and only for a wider layer.
- A system prompt that contains a broken tool-call tail is cut before the worker sees it.
- The main-model note says to install with python -m pip install, not to name the virtual environment, and to separate PowerShell commands with ;.

## [1.0.11]

- Every worker receives the Kerniq host line: operating system and shell. On Windows that is PowerShell, so a GitHub download is the zip URL, not tar.gz, and the shell is not told to run Unix commands.

## [1.0.10]

- A worker does not take a chat-title job. Naming the chat is done by the main model before the run, and that request is not a task.

## [1.0.9]

- The main-model prompt and the Act/Plan tool filter live in this plugin. Kerniq only asks whatever plugin is loaded for a note and a filter. This plugin is not named inside Kerniq.
- Settings text stays English because the schema sets translate to false.

## [1.0.8]

- A task marked read-only no longer blocks download, unpack, create, or edit inside the workspace. Agents use the same file tools as Kerniq without this plugin. Denied shell commands stay denied.
- An agent request no longer sends max_tokens 4096. Empty stays omitted. A saved Kerniq max is kept, and it cannot be higher than the context window the agent was loaded with.
- One task, or one chain of tasks, loads one model copy. A second copy is started only when a wider layer needs another agent, and only when the first copy is actually visible. An invisible first copy is not followed by model:2.

## [1.0.7]

- Swap unloads only the model of the current chat, then loads the agent model. A second loaded model is left alone.
- Agent count is the widest depends_on layer, and never above Maximum agents. Later layers wait. An idle agent with an empty pool unloads. The chat model loads back only after the last agent is unloaded.
- If memory is short, fewer agents start and the report says why.
- Agents use the same tool rights as Kerniq without this plugin. A denied command still does not run. Their tool cards are not drawn in the chat.
- Agent iterations is the default step budget. The model may pass max_iterations on run_agents.
- run_agents is grouped as Agents, not Other.
- A context of 0 loads the agent's own maximum window.

## [1.0.6] — 2025-07-14

### Critical Bug Fixes

#### Fix: Main model not restored after agent batch (swap mode)
**File:** `core/orchestrator.py::_restore()`

The restore function unloaded the agent model **before** loading the main model. If `load_model(main_model)` failed, both models were unavailable and the session was broken until restart.

**Fix:** Reordered operations — load main model FIRST, then unload agent model. If loading fails, an error is raised immediately with full context. The agent model remains loaded as a fallback.

```python
# BEFORE (bug)
await provider.unload_model_instances(background)  # agent unloaded first
await provider.load_model(main_model)              # may fail → both gone

# AFTER (fixed)
await provider.load_model(main_model)              # main loaded first
await provider.unload_model_instances(background)   # agent unloads after
```

#### Fix: Agent model not verified before task dispatch
**File:** `core/orchestrator.py::_verify_agent_model()` (new function)

After loading the agent model, tasks were dispatched without verifying the model was actually responsive. If LM Studio loaded but wasn't ready for inference, all tasks would timeout silently with no indication that the model itself was the problem.

**Fix:** Added `_verify_agent_model()` that performs a health check before dispatching any task:
1. `check_connection()` — lightweight ping to the provider
2. Fallback via `list_models()` — verify agent model appears in loaded instances
3. If verification fails → tasks are **aborted**, not silently lost

#### Fix: Provider.model pointer overwritten in keep mode
**File:** `tools/__init__.py::execute()`, `core/orchestrator.py::_maybe_swap()`

In strategy "keep", after `_open_provider()` returned, the code overrode `model = main_model`, which pointed all agent generation back to the main model. This caused agents to either use a different model than expected or fail because the provider's active model was reset mid-flight.

**Fix:** Removed the override in `tools/__init__.py`. The `_maybe_swap()` function now correctly sets `provider.model` for both modes:
- Keep mode: sets `provider.model = background_model` without unloading anything
- Swap mode: sets `provider.model = background_model` after `load_model()` completes

#### Fix: Agent model not unloaded when task pool is empty
**File:** `core/orchestrator.py::_restore()` (fixed as part of restore order)

In swap mode, if all tasks completed quickly or the agent batch finished early, the agent model stayed loaded indefinitely. This wasted VRAM and prevented other sessions from loading models on the same card.

**Fix:** The `_restore()` function now unloads the agent model in a separate step **after** successfully restoring the main model, with its own timeout and error handling. If unload fails, the error is logged but does not block session recovery.

### Improvements

- Added `import logging` to orchestrator for structured error reporting
- Improved notes/messages in swap/keep modes for better debugging visibility
- Model pointer (`provider.model`) now explicitly set after every model operation

## [1.0.5] — Previous Release

Initial public release with:
- Dynamic task pool distribution
- Dependency-aware scheduling (depends_on)
- VRAM/RAM capacity planning
- File locking between workers
- Retry and cancellation support
