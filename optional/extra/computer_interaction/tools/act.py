"""computer.act — the main action dispatcher tool (spec part 8.3)."""

from __future__ import annotations

from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class ActTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.act"

    @property
    def name(self) -> str:
        return "computer.act"

    @property
    def risk_level(self) -> str:
        # Floor only: each action inside the batch is classified individually
        # by the policy engine (high/critical actions can still be denied).
        return "medium"

    def plan_membership_default(self) -> bool:
        return False

    @property
    def description(self) -> str:
        return (
            "Execute computer actions. actions is a list of {type, params, target?, timeout?}. "
            "Supported types: mouse_move {x,y}, mouse_click {button?,x?,y?,double?}, "
            "mouse_drag {x1,y1,x2,y2}, mouse_scroll {amount,horizontal?}, "
            "type_text {text}, key_combo {keys:[...]}, key_tap {key}, key_sequence {steps}, "
            "clipboard_read {}, clipboard_write {text}, clipboard_clear {}, "
            "focus_window {hwnd|title|title_contains|pid}, close_window {...}, "
            "minimize_window {...}, maximize_window {...}, restore_window {...}, "
            "move_window {left,top,width,height}, resize_window {width,height}, "
            "launch_app {command,args?,cwd?}, run_command {command,args?,timeout?}, "
            "terminate_process {pid,force?}, capture {display?,format?}, "
            "semantic_find {locator...}, semantic_get_text {locator...}, semantic_set_value {locator...,value}, "
            "semantic_invoke {locator...}, semantic_toggle {locator...}, semantic_expand/collapse {locator...}, "
            "semantic_select {locator...}, semantic_focus {locator...}, semantic_scroll {locator...,amount}, "
            "semantic_tree {scope?,max_depth?,max_elements?}. "
            "locator keys: name, sub_name, automation_id, class_name, control_type, exact_name; "
            "scope keys: hwnd, title, title_contains, pid. "
            "Each action is checked against security policy individually; "
            "batch partial failure is reported per action."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Optional CIE session to attribute actions to."},
                "actions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string"},
                            "params": {"type": "object"},
                            "target": {"type": "string"},
                            "timeout": {"type": "number"},
                        },
                        "required": ["type"],
                    },
                    "minItems": 1,
                },
            },
            "required": ["actions"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            # Validate arguments before touching the engine so malformed
            # batches get a VALIDATION error even when CIE is unavailable.
            actions_raw = arguments.get("actions") or []
            if not isinstance(actions_raw, list) or not actions_raw:
                return self._result(
                    call_id, False, error="VALIDATION: 'actions' must be a non-empty list", status="invalid_args"
                )
            engine = self.engine
            if len(actions_raw) > engine.config.max_actions_per_task:
                return self._result(
                    call_id, False,
                    error=f"VALIDATION: batch exceeds max_actions_per_task={engine.config.max_actions_per_task}",
                    status="invalid_args",
                )

            session_id = str(arguments.get("session_id") or "")
            if session_id:
                try:
                    engine.sessions.get(session_id)
                except Exception as exc:
                    return self._result(call_id, False, error=str(exc), status="invalid_args")

            from cie.contracts import ActionSpec

            specs = []
            for item in actions_raw:
                if not isinstance(item, dict) or "type" not in item:
                    return self._result(
                        call_id, False,
                        error=f"VALIDATION: action entry must be an object with 'type': {item!r}",
                        status="invalid_args",
                    )
                specs.append(
                    ActionSpec(
                        action_type=str(item["type"]),
                        params=dict(item.get("params") or {}),
                        session_id=session_id,
                        target=str(item.get("target") or ""),
                        timeout=float(item.get("timeout") or engine.config.default_action_timeout),
                    )
                )

            results = await engine.execute_batch(specs, session_id)
            success_count = sum(1 for r in results if r.success)
            all_ok = success_count == len(results)
            data = [r.to_dict() for r in results]
            return self._result(
                call_id, all_ok,
                output=data,
                human_readable=f"{success_count}/{len(results)} actions completed",
                status="completed" if all_ok else "error",
            )
        except Exception as exc:
            return self._error(call_id, exc)