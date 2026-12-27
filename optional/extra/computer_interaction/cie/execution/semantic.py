"""Semantic executor (spec part 4.3).

Operates on UI Automation elements through Control Patterns. Physical input is
a last resort: SetValue/Invoke/Toggle are used whenever the pattern exists.
Every operation checks Emergency Stop first.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from ..errors import CIEError
from ..perception.uia import UIAService, UIAUnavailableError, is_available, com_initialized
from ..security.emergency import EmergencyController

logger = logging.getLogger(__name__)


class SemanticError(CIEError):
    code = "SEMANTIC_ERROR"


class SemanticExecutor:
    def __init__(self, uia: UIAService, emergency: EmergencyController,
                 window_resolver=None) -> None:
        self._uia = uia
        self._emergency = emergency
        #: Optional callable(params) -> hwnd, provided by the engine for pid/title
        #: window resolution via the Win32 window manager (cheaper than UIA BFS).
        self._window_resolver = window_resolver

    # ---- scope resolution ---------------------------------------------------------

    def _resolve_scope(self, params: dict[str, Any]) -> Any:
        """Resolve an optional window scope from params (hwnd/title/pid)."""
        if params.get("hwnd"):
            control = self._uia.window_from_handle(int(params["hwnd"]))
            if control is None:
                raise SemanticError(f"Window not found by hwnd: {params['hwnd']}")
            return control
        title = params.get("title") or params.get("title_contains")
        pid = params.get("pid")
        if title or pid is not None:
            hwnd = self._resolve_window_hwnd(title=title, pid=pid)
            control = self._uia.window_from_handle(hwnd)
            if control is None:
                raise SemanticError(f"Window not found: title={title!r} pid={pid}")
            return control
        return None

    def _resolve_window_hwnd(self, *, title=None, pid=None) -> int:
        if self._window_resolver is not None:
            params: dict[str, Any] = {}
            if title is not None:
                if pid is not None:
                    params["pid"] = pid
                    params["title"] = title
                else:
                    params["title_contains"] = title
            elif pid is not None:
                params["pid"] = pid
            try:
                return self._window_resolver(params)
            except CIEError:
                raise
        if pid is not None:
            raise SemanticError("pid window resolution requires the engine window resolver",
                               code="NO_RESOLVER")
        raise SemanticError("No window scope resolver available", code="NO_RESOLVER")

    def _locate_first(self, criteria: dict[str, Any], scope: Any = None,
                      max_depth: int = 12) -> Any:
        from ..perception.uia import _matches

        with com_initialized():
            root = scope if scope is not None else self._uia.root()
            queue: list[tuple[Any, int]] = [(root, 0)]
            visited = 0
            while queue and visited < 20000:
                control, depth = queue.pop(0)
                visited += 1
                if _matches(control, criteria, bool(criteria.get("_exact_name"))):
                    return control
                if depth < max_depth:
                    try:
                        for child in control.GetChildren():
                            queue.append((child, depth + 1))
                    except Exception:
                        pass
        raise SemanticError(f"No UIA element matches {self._describe(criteria)}")

    @staticmethod
    def _describe(criteria: dict[str, Any]) -> str:
        return {k: v for k, v in criteria.items() if not k.startswith("_")} or {}

    # ---- public operations -------------------------------------------------------------

    def _check(self) -> None:
        self._emergency.check()
        if not is_available():
            raise UIAUnavailableError("UIA layer requires the 'uiautomation' package")

    def find(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        self._check()
        criteria = self._build_criteria(params)
        scope = self._resolve_scope(params)
        limit = int(params.get("limit", 50))
        depth = int(params.get("depth", 12))
        exact = bool(params.get("exact_name", False))
        return self._uia.find(criteria, scope=scope, max_depth=depth,
                               max_count=limit, exact_name=exact)

    def get_text(self, params: dict[str, Any]) -> dict[str, Any]:
        self._check()
        criteria = self._build_criteria(params)
        control = self._locate_for(params, criteria)
        from ..perception.uia import element_info

        info = element_info(control)
        return {"text": info.get("value") or info.get("name") or "", "element": info}

    def set_value(self, params: dict[str, Any]) -> dict[str, Any]:
        self._check()
        criteria = self._build_criteria(params)
        control = self._locate_for(params, criteria)
        value = str(params.get("value", ""))
        if not self._try_pattern(control, "ValuePattern", "SetValue", value):
            # Fallback: focus + physical typing (documented degradation).
            control.SetFocus()
            from ..execution.win32 import user32  # noqa: F401
            raise SemanticError(
                "ValuePattern.SetValue unavailable; use type_text action as fallback"
            )
        return {"set": True, "value_preview": value[:256]}

    def invoke(self, params: dict[str, Any]) -> dict[str, Any]:
        self._check()
        criteria = self._build_criteria(params)
        control = self._locate_for(params, criteria)
        if not self._try_pattern(control, "InvokePattern", "Invoke"):
            raise SemanticError("InvokePattern unavailable for the target element")
        return {"invoked": True}

    def toggle(self, params: dict[str, Any]) -> dict[str, Any]:
        self._check()
        criteria = self._build_criteria(params)
        control = self._locate_for(params, criteria)
        if not self._try_pattern(control, "TogglePattern", "Toggle"):
            raise SemanticError("TogglePattern unavailable for the target element")
        return {"toggled": True}

    def expand(self, params: dict[str, Any], collapse: bool = False) -> dict[str, Any]:
        self._check()
        criteria = self._build_criteria(params)
        control = self._locate_for(params, criteria)
        method = "Collapse" if collapse else "Expand"
        if not self._try_pattern(control, "ExpandCollapsePattern", method):
            raise SemanticError(f"ExpandCollapsePattern.{method} unavailable")
        return {"done": method.lower()}

    def select(self, params: dict[str, Any]) -> dict[str, Any]:
        self._check()
        criteria = self._build_criteria(params)
        control = self._locate_for(params, criteria)
        if not self._try_pattern(control, "SelectionItemPattern", "Select"):
            raise SemanticError("SelectionItemPattern.Select unavailable")
        return {"selected": True}

    def focus(self, params: dict[str, Any]) -> dict[str, Any]:
        self._check()
        criteria = self._build_criteria(params)
        control = self._locate_for(params, criteria)
        try:
            control.SetFocus()
            return {"focused": True}
        except Exception as exc:
            raise SemanticError(f"SetFocus failed: {exc}") from exc

    def scroll(self, params: dict[str, Any]) -> dict[str, Any]:
        self._check()
        criteria = self._build_criteria(params)
        control = self._locate_for(params, criteria)
        amount = int(params.get("amount", 1))
        horizontal = bool(params.get("horizontal", False))
        try:
            pattern = control.GetPattern(self._pattern_id("ScrollPattern"))
            if pattern is not None:
                if horizontal:
                    pattern.ScrollHorizontallyBy(amount)
                else:
                    pattern.ScrollVerticallyBy(amount)
                return {"scrolled": amount, "horizontal": horizontal}
        except Exception:
            pass
        # Fallback: wheel events at the element position.
        from ..execution.mouse import MouseExecutor

        raise SemanticError("ScrollPattern unavailable; use mouse_scroll action")

    # ---- internals ----------------------------------------------------------------------

    def resolve_scope(self, params: dict[str, Any]) -> Any:
        """Public scope resolution for tree inspection."""
        self._check()
        return self._resolve_scope(params)

    def _build_criteria(self, params: dict[str, Any]) -> dict[str, Any]:
        criteria: dict[str, Any] = {}
        for key in ("name", "sub_name", "regex_name", "automation_id", "class_name", "control_type"):
            if params.get(key) is not None:
                criteria[key] = params[key]
        if not criteria:
            raise SemanticError(
                "semantic action requires at least one locator: "
                "name / automation_id / class_name / control_type",
                code="INVALID_PARAMS",
            )
        if params.get("exact_name"):
            criteria["_exact_name"] = True
        return criteria

    def _locate_for(self, params: dict[str, Any], criteria: dict[str, Any]) -> Any:
        scope = self._resolve_scope(params)
        return self._locate_first(criteria, scope=scope,
                                   max_depth=int(params.get("depth", 12)))

    def _try_pattern(self, control: Any, pattern_name: str, method_name: str,
                     *args) -> bool:
        try:
            pattern = control.GetPattern(self._pattern_id(pattern_name))
        except Exception:
            return False
        if pattern is None:
            return False
        method = getattr(pattern, method_name, None)
        if method is None:
            return False
        method(*args)
        return True

    @staticmethod
    def _pattern_id(name: str) -> int:
        import uiautomation as auto

        pid = getattr(auto.PatternId, name, None)
        if not isinstance(pid, int):
            raise UIAUnavailableError(f"Unknown UIA pattern: {name}")
        return pid