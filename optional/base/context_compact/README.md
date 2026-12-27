# Context Compact

When the transcript reaches the trigger, Kerniq asks the model for a handoff and continues from that note. The request is from the system, not from the user. The summarizer does not call tools and does not create a file.

The handoff always has these sections. An empty one says `nothing of note`:

1. Task
2. User preferences, taken only from the user's own messages
3. Decisions, split into the agent's own choices and what the user approved
4. Current work and the immediate next steps
5. Observations that are still relevant
6. Files, with paths and why they matter (names, not source bodies)
7. An unfinished plan, and whether the user approved it

What the agent then sees:

1. the system prompt, with the handoff attached as memory
2. the last user message, unchanged
3. only the newest messages after that user message (`keep_last`, default 4)

The trigger is a percent of the model window. Default is 85. The lowest setting is 50 and the highest is 95. Above 95 the window is likely to be cut off before a handoff can be written.

Settings: `enabled`, `trigger_percent`, `keep_last`, `target_mode`, `target_percent`, `target_tokens`. If the plugin is disabled, Kerniq trims the window itself.
