"""CIE configuration (spec part 11).

Kept separate from Kerniq core configuration. Values flow: settings schema
(UI) -> apply_settings -> engine.update_config -> validated CIEConfig.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, List

from .errors import ConfigurationError
from .contracts import AutonomyMode


@dataclass
class CIEConfig:
    enabled: bool = True
    autonomy_mode: str = AutonomyMode.ASSISTED.value
    max_actions_per_task: int = 100
    max_parallel_tasks: int = 3
    default_action_timeout: float = 30.0
    approval_timeout: float = 300.0
    screenshot_dir: str = ""
    webui_enabled: bool = True
    webui_host: str = "127.0.0.1"
    webui_port: int = 8790
    models_base_url: str = "http://127.0.0.1:1235/v1"
    models_enabled: bool = True
    models_register: list = field(default_factory=list)  # explicit model ids; empty = auto-discover small ones
    audit_enabled: bool = True
    #: Route physical input (mouse/keyboard/clipboard) through the C# native
    #: runtime process over IPC (stage: native execution backend). Off by
    #: default; when the backend cannot start, the engine degrades gracefully
    #: to in-process ctypes executors and records the fallback in audit.
    native_execution: bool = False
    native_exe: str = ""  # empty = auto-resolve built runtime path
    native_pipe_prefix: str = "kerniq.cie.native"
    capture_mouse_events: bool = False
    require_approval_for_high_risk: bool = True
    require_approval_for_critical: bool = True
    #: Rollback journal for file mutations (stage 13). When enabled, every
    #: file_write/file_delete through the engine backs the original content up
    #: into ``rollback_dir`` first.
    rollback_enabled: bool = True
    rollback_dir: str = ""

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        modes = {m.value for m in AutonomyMode}
        if self.autonomy_mode not in modes:
            raise ConfigurationError(
                f"Unknown autonomy mode {self.autonomy_mode!r}; expected one of {sorted(modes)}"
            )
        if self.max_actions_per_task < 1:
            raise ConfigurationError("max_actions_per_task must be >= 1")
        if self.max_parallel_tasks < 1:
            raise ConfigurationError("max_parallel_tasks must be >= 1")
        if self.default_action_timeout <= 0:
            raise ConfigurationError("default_action_timeout must be > 0")
        if self.approval_timeout <= 0:
            raise ConfigurationError("approval_timeout must be > 0")

    def update(self, values: dict[str, Any]) -> None:
        for key, value in (values or {}).items():
            if not hasattr(self, key):
                continue
            try:
                current = getattr(self, key)
                if isinstance(current, bool):
                    setattr(self, key, bool(value))
                elif isinstance(current, int) and not isinstance(current, bool):
                    setattr(self, key, int(value))
                elif isinstance(current, float):
                    setattr(self, key, float(value))
                else:
                    setattr(self, key, value)
            except (TypeError, ValueError) as exc:
                raise ConfigurationError(f"Invalid value for config key '{key}': {value!r}") from exc
        self.validate()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)