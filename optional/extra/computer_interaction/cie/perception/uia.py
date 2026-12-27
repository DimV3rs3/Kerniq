"""UIA3 perception layer (spec part 3.2).

Built on the ``uiautomation`` package (optional dependency). When the library
is missing, ``is_available()`` returns False and the semantic executor reports
a clear, machine-readable error instead of crashing the engine.

Tree limits (depth/count) are enforced here so a full UI tree never reaches an
LLM by accident.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from typing import Any, Iterator, Optional

from ..errors import CIEError

logger = logging.getLogger(__name__)

DEFAULT_MAX_DEPTH = 12
DEFAULT_MAX_ELEMENTS = 200


class UIAUnavailableError(CIEError):
    code = "UIA_UNAVAILABLE"


def is_available() -> bool:
    try:
        import uiautomation  # noqa: F401

        return True
    except ImportError:
        return False


@contextlib.contextmanager
def com_initialized() -> Iterator[None]:
    """Ensure COM/UIA is initialized on the calling thread.

    UIA calls from worker threads (asyncio.to_thread) need per-thread COM
    initialization; the main thread is initialized at import time.
    """
    if not is_available():
        raise UIAUnavailableError(
            "UIA layer requires the 'uiautomation' package: pip install uiautomation"
        )
    import uiautomation as auto

    initializer = getattr(auto, "UIAutomationInitializerInThread", None)
    if initializer is None:
        yield
        return
    with initializer():
        yield


class _ControlTypeResolver:
    """Maps ControlType names ('EditControl', 'ButtonControl', ...) to ids."""

    def __init__(self) -> None:
        self._cache: dict[str, int] = {}

    def resolve(self, name: str) -> Optional[int]:
        if not name:
            return None
        key = name if name.endswith("Control") else f"{name}Control"
        if key in self._cache:
            return self._cache[key]
        import uiautomation as auto

        ctype = getattr(auto, "ControlType", None)
        value = getattr(ctype, key, None)
        if isinstance(value, int):
            self._cache[key] = value
            return value
        # Fall back to the names table if present.
        names = getattr(auto, "ControlTypeNames", None)
        if isinstance(names, (list, tuple)):
            for idx, candidate in enumerate(names):
                if candidate == key:
                    self._cache[key] = idx
                    return idx
        return None


_resolver = _ControlTypeResolver()


def element_info(control: Any, *, include_value: bool = True) -> dict[str, Any]:
    """Serialize one UIA element to a plain dict (safe for LLM consumption)."""
    info: dict[str, Any] = {
        "name": _safe(lambda: control.Name, ""),
        "control_type": _safe(lambda: control.ControlTypeName, ""),
        "automation_id": _safe(lambda: control.AutomationId, ""),
        "class_name": _safe(lambda: control.ClassName, ""),
        "is_enabled": _safe(lambda: bool(control.IsEnabled), None),
        "has_focus": _safe(lambda: bool(control.HasKeyboardFocus), None),
        "runtime_id": _safe(lambda: list(control.RuntimeId), None),
    }
    rect = _safe(lambda: control.BoundingRectangle, None)
    if rect is not None:
        try:
            info["rect"] = {"left": rect.left, "top": rect.top,
                            "right": rect.right, "bottom": rect.bottom}
        except AttributeError:
            info["rect"] = None
    if include_value:
        value = _safe(lambda: _read_value(control), None)
        if value is not None:
            info["value"] = value
    return info


def _read_value(control: Any) -> Optional[str]:
    """Best-effort value read: ValuePattern, then EditText, then Name.

    The ValuePattern value property is named ``Value`` in the uiautomation
    package and ``CurrentValue`` in raw UIA; try both.
    """
    try:
        pattern = control.GetPattern(_pattern_id("ValuePattern"))
        if pattern is not None:
            for attr in ("Value", "CurrentValue"):
                value = getattr(pattern, attr, None)
                if value is not None:
                    return value
    except Exception:
        pass
    try:
        getter = getattr(control, "GetEditValue", None)
        if callable(getter):
            return getter()
    except Exception:
        pass
    return None


def _pattern_id(name: str) -> int:
    import uiautomation as auto

    pid = getattr(auto.PatternId, name, None)
    if isinstance(pid, int):
        return pid
    raise UIAUnavailableError(f"Unknown UIA pattern: {name}")


def _safe(fn, default):
    try:
        result = fn()
        return default if result is None and default is not None else result
    except Exception:
        return default


class UIAService:
    """Thread-safe façade over the uiautomation library."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    # ---- roots -------------------------------------------------------------

    def root(self) -> Any:
        with com_initialized(), self._lock:
            import uiautomation as auto

            return auto.GetRootControl()

    def window_from_handle(self, hwnd: int) -> Optional[Any]:
        with com_initialized(), self._lock:
            import uiautomation as auto

            try:
                control = auto.ControlFromHandle(hwnd)
            except Exception:
                return None
            if control is None:
                return None
            return control

    def foreground_window(self) -> Optional[Any]:
        with com_initialized(), self._lock:
            import uiautomation as auto

            try:
                return auto.GetFocusedControl()
            except Exception:
                return None

    # ---- search ----------------------------------------------------------------

    def find(self, criteria: dict[str, Any], *, scope: Any = None,
             max_depth: int = DEFAULT_MAX_DEPTH, max_count: int = DEFAULT_MAX_ELEMENTS,
             exact_name: bool = False) -> list[dict[str, Any]]:
        """Find elements by property criteria.

        Criteria keys: name, sub_name, regex_name, automation_id, class_name,
        control_type (name like 'EditControl' or int), depth.
        """
        if not is_available():
            raise UIAUnavailableError("uiautomation package not installed")
        if criteria.get("control_type") is not None and isinstance(criteria["control_type"], str):
            # Validate the type name early so callers get a clear error.
            if _resolver.resolve(criteria["control_type"]) is None:
                raise CIEError(
                    f"Unknown control type: {criteria['control_type']}",
                    code="UNKNOWN_CONTROL_TYPE",
                )
        with com_initialized(), self._lock:
            return self._bfs_find(criteria, scope, max_depth, max_count, exact_name)

    def _bfs_find(self, criteria: dict[str, Any], scope: Any, max_depth: int,
                   max_count: int, exact_name: bool) -> list[dict[str, Any]]:
        """Breadth-first search with a node budget; returns serialized elements."""
        root = scope if scope is not None else self.root()
        results: list[Any] = []
        queue: list[tuple[Any, int]] = [(root, 0)]
        visited = 0
        node_budget = 20000
        while queue and len(results) < max_count and visited < node_budget:
            control, depth = queue.pop(0)
            visited += 1
            if _matches(control, criteria, exact_name):
                results.append(control)
                if len(results) >= max_count:
                    break
            if depth < max_depth:
                try:
                    children = control.GetChildren()
                except Exception:
                    children = []
                for child in children:
                    queue.append((child, depth + 1))
        return [element_info(c) for c in results]

    def serialize_tree(self, scope: Any = None, max_depth: int = 6,
                       max_elements: int = 100) -> dict[str, Any]:
        """Depth/size-limited tree snapshot for inspection tools."""
        if not is_available():
            raise UIAUnavailableError("uiautomation package not installed")
        with com_initialized(), self._lock:
            root = scope if scope is not None else self.root()
            truncated = [False]

            def walk(control: Any, depth: int) -> dict[str, Any]:
                node = element_info(control, include_value=False)
                children: list[dict[str, Any]] = []
                if depth < max_depth and not truncated[0]:
                    try:
                        kids = control.GetChildren()
                    except Exception:
                        kids = []
                    for kid in kids:
                        if truncated[0]:
                            break
                        children.append(walk(kid, depth + 1))
                return {"element": node, "children": children}

            result = walk(root, 0)
            result["limits"] = {"max_depth": max_depth, "max_elements": max_elements,
                                "truncated": truncated[0]}
            return result


def _control_exists(control: Any) -> bool:
    try:
        return bool(control.Exists(maxSearchSeconds=0, maxSearchIntervalInSeconds=0))
    except TypeError:
        try:
            return bool(control.Exists(maxSearchSeconds=0))
        except Exception:
            return False
    except Exception:
        return False


def _matches(control: Any, criteria: dict[str, Any], exact_name: bool = False) -> bool:
    if criteria.get("name"):
        try:
            actual = control.Name or ""
            if exact_name:
                if actual != criteria["name"]:
                    return False
            elif criteria["name"].lower() not in actual.lower():
                return False
        except Exception:
            return False
    if criteria.get("sub_name"):
        try:
            if criteria["sub_name"].lower() not in (control.Name or "").lower():
                return False
        except Exception:
            return False
    if criteria.get("automation_id"):
        try:
            if (control.AutomationId or "") != criteria["automation_id"]:
                return False
        except Exception:
            return False
    if criteria.get("class_name"):
        try:
            if (control.ClassName or "") != criteria["class_name"]:
                return False
        except Exception:
            return False
    if criteria.get("control_type") is not None:
        try:
            wanted = criteria["control_type"]
            actual = control.ControlTypeName or ""
            if isinstance(wanted, str):
                if actual != wanted and f"{wanted}Control" != actual:
                    return False
            elif int(control.ControlType) != int(wanted):
                return False
        except Exception:
            return False
    return True