"""Менеджер памяти: объединяет кросс-чатовую и пользовательскую память."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from .summary_generator import SummaryGenerator
from .user_memory import UserMemory


class MemoryManager:
    """Центральный менеджер памяти Kerniq."""

    def __init__(self, state_dir: Path | str, user_id: str = "default"):
        self.state_dir = Path(state_dir)
        self.user_id = user_id
        self.summary_gen = SummaryGenerator(self.state_dir)
        self.user_mem = UserMemory(self.state_dir, user_id)

    # --- Cross-chat memory ---

    def get_cross_chat_enabled(self) -> bool:
        return False  # controlled by settings

    def set_cross_chat_enabled(self, enabled: bool) -> None:
        self._set_setting("cross_chat.enabled", enabled)

    def get_full_access_level(self) -> int:
        return self._get_setting_int("cross_chat.full_access_level", 1)

    def set_full_access_level(self, level: int) -> None:
        self._set_setting_int("cross_chat.full_access_level", level)

    # --- User memory ---

    def get_user_memory_enabled(self) -> bool:
        return False  # controlled by settings

    def set_user_memory_enabled(self, enabled: bool) -> None:
        self._set_setting("user.enabled", enabled)

    # --- Settings storage ---

    def _get_setting(self, key: str, default: Any = None) -> Any:
        """Read a memory setting from state/settings.json."""
        import json
        settings_path = self.state_dir / "settings.json"
        if not settings_path.is_file():
            return default
        try:
            data = json.loads(settings_path.read_text(encoding="utf-8"))
        except Exception:
            return default
        # Navigate nested keys: "cross_chat.enabled"
        parts = key.split(".")
        current = data
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            else:
                return default
        return current if current is not None else default

    def _set_setting(self, key: str, value: Any) -> None:
        """Write a memory setting to state/settings.json."""
        import json
        settings_path = self.state_dir / "settings.json"
        data = {}
        if settings_path.is_file():
            try:
                data = json.loads(settings_path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        parts = key.split(".")
        current = data
        for part in parts[:-1]:
            if part not in current or not isinstance(current[part], dict):
                current[part] = {}
            current = current[part]
        current[parts[-1]] = value
        settings_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _get_setting_int(self, key: str, default: int = 1) -> int:
        val = self._get_setting(key, default)
        try:
            return int(val)
        except (TypeError, ValueError):
            return default

    def _set_setting_int(self, key: str, value: int) -> None:
        self._set_setting(key, value)

    # --- Convenience ---

    def get_settings(self) -> dict:
        """Get all memory settings."""
        return {
            "cross_chat": {
                "enabled": self._get_setting("cross_chat.enabled", False),
                "full_access_level": self._get_setting_int("cross_chat.full_access_level", 1),
            },
            "user": {
                "enabled": self._get_setting("user.enabled", False),
            },
        }

    def clear_cross_chat_memory(self) -> int:
        """Clear all cross-chat summaries."""
        return self.summary_gen.clear_all()

    def clear_user_memory(self) -> None:
        """Clear all user memory."""
        self.user_mem.clear_all()
