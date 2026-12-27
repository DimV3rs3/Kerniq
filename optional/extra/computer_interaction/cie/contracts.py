"""Structured data contracts for CIE.

All cross-component data flows through these types. They are plain dataclasses
with validation helpers — no business logic lives here.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


def _now() -> float:
    return time.time()


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class RiskLevel(str, Enum):
    READ_ONLY = "read_only"
    LOW = "low_risk"
    MEDIUM = "medium_risk"
    HIGH = "high_risk"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return _RISK_RANK[self]


_RISK_RANK = {
    RiskLevel.READ_ONLY: 0,
    RiskLevel.LOW: 1,
    RiskLevel.MEDIUM: 2,
    RiskLevel.HIGH: 3,
    RiskLevel.CRITICAL: 4,
}


class SessionState(str, Enum):
    CREATED = "created"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class TaskState(str, Enum):
    """Orchestrator task finite state machine (spec part 2.4)."""

    CREATED = "created"
    VALIDATING = "validating"
    PLANNING = "planning"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    PAUSED = "paused"
    RECOVERING = "recovering"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class AutonomyMode(str, Enum):
    OBSERVER = "observer"
    ASSISTED = "assisted"
    AUTONOMOUS = "autonomous"


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.width // 2, self.top + self.height // 2)

    def to_dict(self) -> dict[str, int]:
        return {
            "left": self.left,
            "top": self.top,
            "right": self.right,
            "bottom": self.bottom,
            "width": self.width,
            "height": self.height,
        }


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    pid: int
    title: str
    class_name: str
    rect: Rect
    is_visible: bool = True
    is_minimized: bool = False
    is_foreground: bool = False
    #: DWM cloaked (hidden UWP window). Queried via DWMWA_CLOAKED only when
    #: list_windows(include_cloaked=True); False otherwise (unknown != cloaked).
    is_cloaked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "hwnd": self.hwnd,
            "pid": self.pid,
            "title": self.title,
            "class_name": self.class_name,
            "is_visible": self.is_visible,
            "is_minimized": self.is_minimized,
            "is_foreground": self.is_foreground,
            "is_cloaked": self.is_cloaked,
            **self.rect.to_dict(),
        }


@dataclass(frozen=True)
class DisplayInfo:
    index: int
    is_primary: bool
    rect: Rect
    scale_hint: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "is_primary": self.is_primary,
            **self.rect.to_dict(),
        }


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    name: str

    def to_dict(self) -> dict[str, Any]:
        return {"pid": self.pid, "name": self.name}


@dataclass
class ActionSpec:
    """One unit of work submitted through ``computer.act``.

    Mirrors the Action Contract from the spec (part 7.2). ``action_id`` is
    assigned by the engine when absent so callers can batch without ids.
    """

    action_type: str
    params: dict[str, Any] = field(default_factory=dict)
    action_id: str = ""
    session_id: str = ""
    target: str = ""
    preconditions: list[str] = field(default_factory=list)
    expected_effects: list[str] = field(default_factory=list)
    timeout: float = 30.0
    risk: Optional[RiskLevel] = None  # engine classifies when None

    def __post_init__(self) -> None:
        if not self.action_id:
            self.action_id = new_id("act")


@dataclass
class ActionResult:
    action_id: str
    action_type: str
    success: bool
    status: str = "completed"  # completed | denied | failed | timeout | cancelled
    output: Any = None
    error: Optional[str] = None
    risk: str = RiskLevel.READ_ONLY.value
    duration_seconds: float = 0.0
    verified: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "action_id": self.action_id,
            "action_type": self.action_type,
            "success": self.success,
            "status": self.status,
            "output": self.output,
            "error": self.error,
            "risk": self.risk,
            "duration_seconds": round(self.duration_seconds, 4),
            "verified": self.verified,
        }


@dataclass
class CIESession:
    session_id: str
    creator: str
    goal: str = ""
    state: SessionState = SessionState.CREATED
    created_at: float = field(default_factory=_now)
    last_activity: float = field(default_factory=_now)
    metadata: dict[str, Any] = field(default_factory=dict)
    action_history: list[ActionResult] = field(default_factory=list)

    def touch(self) -> None:
        self.last_activity = _now()


@dataclass
class ScreenshotMeta:
    screenshot_id: str
    path: str
    width: int
    height: int
    display_index: int
    revision: int
    created_at: float = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "screenshot_id": self.screenshot_id,
            "path": self.path,
            "width": self.width,
            "height": self.height,
            "display_index": self.display_index,
            "revision": self.revision,
            "created_at": self.created_at,
        }