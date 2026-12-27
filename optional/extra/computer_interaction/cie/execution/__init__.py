"""Execution subsystem.

All physical interaction goes through these executors. Executors never call
the model and never bypass the security boundary — the engine checks policy
before dispatching.
"""