# Session trace

Separate Kerniq plugin. It only watches.

The log is `state/session-trace/trace.jsonl` unless Log file is set.
`summary.txt` in the same folder is a short index.
`plugins/session_trace/LOG_PATH.txt` is the absolute path after the first chat.

After the agent run has stopped: Plugins → Session trace → Copy log into workspace.
Download `session-trace.jsonl` from the workspace root.

A line is one JSON object. Useful events:

- `trace.session` — host, settings, installed plugins
- `model.generate.start` / `model.generate.end` — model, max_tokens, messages, tool calls
- `model.load` / `model.load_additional` / `model.unload` — load and unload
- `tool.start` / `tool.end` / `tool.error` — arguments, result, caller
- `policy.decision` — allow, deny, or approval, and the command block reason
- `multi_agent.run_delegation` / `run_worker` / `_fill_instances` / `_maybe_swap` / `_restore`
- `agent.start` / `agent.end` — the chat task and how it finished

The file is appended. At 64MB it keeps errors and the end of the run only.
Turn the plugin off when the trace is no longer needed.
