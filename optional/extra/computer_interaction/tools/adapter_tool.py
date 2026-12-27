"""computer.adapter — application adapter surface (stage 11)."""

from __future__ import annotations

from typing import Any, Dict

from Kerniq.interfaces.tools import ToolResult

from .base import CIEToolBase


class AdapterTool(CIEToolBase):
    @property
    def tool_id(self) -> str:
        return "computer.adapter"

    @property
    def name(self) -> str:
        return "computer.adapter"

    @property
    def risk_level(self) -> str:
        # Floor only: invoke runs through the engine pipeline, where each
        # adapter.<name>.<method> action type is classified individually.
        return "medium"

    def plan_membership_default(self) -> bool:
        return False

    @property
    def description(self) -> str:
        return (
            "Application adapters. op=list: registered adapters, availability and "
            "method surface. op=invoke {adapter, method, params}: call an adapter "
            "method through the engine security pipeline (action type "
            "adapter.<name>.<method>, classified by the adapter's declared risk). "
            "Built-ins: notepad (open_file/launch/set_text/get_text/save/close), "
            "blender (version/run_script/run_expr, requires Blender)."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["list", "invoke"]},
                "adapter": {"type": "string"},
                "method": {"type": "string"},
                "params": {"type": "object"},
            },
            "required": ["op"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = self._call_id(arguments)
        try:
            engine = self.engine
            op = str(arguments.get("op", ""))
            if op == "list":
                adapters = engine.adapter_list()
                return self._result(
                    call_id, True, output=adapters,
                    human_readable=f"{len(adapters)} adapter(s); "
                                  f"available: {[a['name'] for a in adapters if a['available']]}",
                )
            if op == "invoke":
                adapter_name = str(arguments.get("adapter") or "")
                method = str(arguments.get("method") or "")
                params = dict(arguments.get("params") or {})
                if not adapter_name or not method:
                    return self._result(
                        call_id, False,
                        error="VALIDATION: invoke requires 'adapter' and 'method'",
                        status="invalid_args",
                    )
                from cie.contracts import ActionSpec

                action = ActionSpec(
                    action_type=f"adapter.{adapter_name}.{method}",
                    params=params,
                    timeout=engine.config.default_action_timeout,
                )
                result = await engine.execute(action, "")
                return self._result(
                    call_id, result.success,
                    output=result.to_dict(),
                    human_readable=f"adapter.{adapter_name}.{method}: {result.status}",
                    status="completed" if result.success else "error",
                )
            return self._result(call_id, False, error=f"VALIDATION: unknown op {op!r}",
                                status="invalid_args")
        except Exception as exc:
            return self._error(call_id, exc)