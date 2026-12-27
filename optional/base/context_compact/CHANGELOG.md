# Changelog

## 0.4.1 — 2026-12-27

- Compaction writes a system handoff (Task, User preferences, Decisions, Current work, Observations, Files, Plan) instead of the older outline.
- The last user message stays verbatim. Only the newest live turn after it is kept, limited by keep_last (default 4).
- The summarizer does not call tools and does not create files.
- The trigger defaults to 85% of the context window and stays between 50 and 95.
