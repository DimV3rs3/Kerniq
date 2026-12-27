"""Action risk classification (spec part 10.2).

The classification table is the single source of truth. Callers cannot lower
a risk level at call time; the engine classifies by action type and the
policy engine enforces it.
"""

from __future__ import annotations

from ..contracts import RiskLevel

#: Default classification for every action type CIE knows about.
#: Unknown action types are treated as HIGH_RISK (fail closed).
_ACTION_RISK: dict[str, RiskLevel] = {
    # READ_ONLY — perception only
    "get_state": RiskLevel.READ_ONLY,
    "get_apps": RiskLevel.READ_ONLY,
    "get_displays": RiskLevel.READ_ONLY,
    "capture": RiskLevel.READ_ONLY,
    "inspect": RiskLevel.READ_ONLY,
    "find": RiskLevel.READ_ONLY,
    "wait": RiskLevel.READ_ONLY,
    "clipboard_read": RiskLevel.READ_ONLY,
    # LOW_RISK — reversible local actions
    "mouse_move": RiskLevel.LOW,
    "mouse_scroll": RiskLevel.LOW,
    "mouse_drag": RiskLevel.LOW,
    "scroll": RiskLevel.LOW,
    "focus_window": RiskLevel.LOW,
    "activate_window": RiskLevel.LOW,
    "launch_app": RiskLevel.LOW,
    "list_processes": RiskLevel.READ_ONLY,
    "type_text": RiskLevel.LOW,
    "key_tap": RiskLevel.LOW,
    "key_sequence": RiskLevel.LOW,
    "clipboard_clear": RiskLevel.LOW,
    # MEDIUM_RISK — mutate application state or the file system
    "key_combo": RiskLevel.LOW,
    "mouse_click": RiskLevel.LOW,
    "move_window": RiskLevel.LOW,
    "resize_window": RiskLevel.LOW,
    "clipboard_write": RiskLevel.LOW,
    "minimize_window": RiskLevel.LOW,
    "restore_window": RiskLevel.LOW,
    "maximize_window": RiskLevel.LOW,
    "run_command": RiskLevel.MEDIUM,
    "file_write": RiskLevel.MEDIUM,
    "file_restore": RiskLevel.MEDIUM,
    # HIGH_RISK — destructive or externally visible
    "close_window": RiskLevel.HIGH,
    "terminate_process": RiskLevel.HIGH,
    "file_delete": RiskLevel.HIGH,
    "install_software": RiskLevel.HIGH,
    # CRITICAL — credentials, payments, irreversible system changes
    "system_policy_change": RiskLevel.CRITICAL,
    "credentials": RiskLevel.CRITICAL,
    # Semantic (UIA) actions — stage 2
    "semantic_find": RiskLevel.READ_ONLY,
    "semantic_get_text": RiskLevel.READ_ONLY,
    "semantic_tree": RiskLevel.READ_ONLY,
    "semantic_set_value": RiskLevel.LOW,
    "semantic_invoke": RiskLevel.MEDIUM,
    "semantic_toggle": RiskLevel.LOW,
    "semantic_expand": RiskLevel.LOW,
    "semantic_collapse": RiskLevel.LOW,
    "semantic_select": RiskLevel.LOW,
    "semantic_focus": RiskLevel.LOW,
    "semantic_scroll": RiskLevel.LOW,
    # UI event monitoring (stage 12) — observation only, except start/stop
    # which change system monitoring state.
    "ui_events_drain": RiskLevel.READ_ONLY,
    "ui_events_status": RiskLevel.READ_ONLY,
    "ui_events_start": RiskLevel.LOW,
    "ui_events_stop": RiskLevel.LOW,
}


def classify(action_type: str) -> RiskLevel:
    """Return the risk level for an action type. Unknown types fail closed."""
    if action_type in _ACTION_RISK:
        return _ACTION_RISK[action_type]
    return RiskLevel.HIGH


def register(action_type: str, level: RiskLevel) -> None:
    """Extend the table from a trusted place (application adapter, engine init)."""
    _ACTION_RISK[action_type] = level