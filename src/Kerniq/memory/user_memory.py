"""Пользовательская память: требования, привычки, предпочтения, параметры."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Optional


class UserMemory:
    """Управление пользовательской памятью."""

    MAX_ENTRIES_PER_CATEGORY = 100

    def __init__(self, state_dir: Path | str, user_id: str = "default"):
        self.root = Path(state_dir) / "memory"
        self.file_path = self.root / "user_memory.json"
        self.user_id = user_id
        self.root.mkdir(parents=True, exist_ok=True)
        self._data: dict = {}
        self._load()

    def _load(self) -> None:
        if self.file_path.is_file():
            try:
                self._data = json.loads(self.file_path.read_text(encoding="utf-8"))
                # Гарантируем структуру
                if not isinstance(self._data, dict):
                    self._data = {}
            except Exception:
                self._data = {}
        if not self._data:
            self._data = {
                "user_id": self.user_id,
                "created_at": time.time(),
                "updated_at": time.time(),
                "preferences": {},
                "requirements": [],
                "habits": [],
                "custom_parameters": [],
            }

    def _save(self) -> None:
        self._data["updated_at"] = time.time()
        self.file_path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def read_all(self) -> dict:
        """Прочитать всю пользовательскую память."""
        return dict(self._data)

    # --- Preferences ---

    def get_preferences(self) -> dict:
        return dict(self._data.get("preferences", {}))

    def set_preference(self, key: str, value: str) -> None:
        if "preferences" not in self._data:
            self._data["preferences"] = {}
        self._data["preferences"][key] = value
        self._save()

    def delete_preference(self, key: str) -> bool:
        prefs = self._data.get("preferences", {})
        if key in prefs:
            del prefs[key]
            self._save()
            return True
        return False

    # --- Requirements ---

    def get_requirements(self) -> list[dict]:
        return [r for r in self._data.get("requirements", []) if r.get("active", True)]

    def get_all_requirements(self) -> list[dict]:
        return list(self._data.get("requirements", []))

    def add_requirement(
        self,
        text: str,
        category: str = "general",
        active: bool = True,
    ) -> dict:
        req_id = str(uuid.uuid4())
        now = time.time()
        req = {
            "id": req_id,
            "text": text,
            "category": category,
            "created_at": now,
            "updated_at": now,
            "active": active,
        }
        if "requirements" not in self._data:
            self._data["requirements"] = []
        self._data["requirements"].append(req)
        self._save()
        return req

    def update_requirement(self, req_id: str, **fields) -> Optional[dict]:
        for req in self._data.get("requirements", []):
            if req.get("id") == req_id:
                for k, v in fields.items():
                    if k in ("text", "category", "active"):
                        req[k] = v
                req["updated_at"] = time.time()
                self._save()
                return req
        return None

    def delete_requirement(self, req_id: str) -> bool:
        reqs = self._data.get("requirements", [])
        for i, req in enumerate(reqs):
            if req.get("id") == req_id:
                reqs.pop(i)
                self._save()
                return True
        return False

    def toggle_requirement(self, req_id: str) -> Optional[dict]:
        for req in self._data.get("requirements", []):
            if req.get("id") == req_id:
                req["active"] = not req.get("active", True)
                req["updated_at"] = time.time()
                self._save()
                return req
        return None

    # --- Habits ---

    def get_habits(self) -> list[dict]:
        return list(self._data.get("habits", []))

    def add_habit(self, pattern: str, context: str = "") -> dict:
        habit_id = str(uuid.uuid4())
        habit = {
            "id": habit_id,
            "pattern": pattern,
            "context": context,
            "created_at": time.time(),
        }
        if "habits" not in self._data:
            self._data["habits"] = []
        self._data["habits"].append(habit)
        self._save()
        return habit

    def delete_habit(self, habit_id: str) -> bool:
        habits = self._data.get("habits", [])
        for i, h in enumerate(habits):
            if h.get("id") == habit_id:
                habits.pop(i)
                self._save()
                return True
        return False

    # --- Custom Parameters ---

    def get_custom_parameters(self) -> list[dict]:
        return list(self._data.get("custom_parameters", []))

    def add_custom_parameter(
        self,
        key: str,
        value: Any,
        description: str = "",
    ) -> dict:
        param_id = str(uuid.uuid4())
        param = {
            "id": param_id,
            "key": key,
            "value": value,
            "description": description,
            "created_at": time.time(),
        }
        if "custom_parameters" not in self._data:
            self._data["custom_parameters"] = []
        self._data["custom_parameters"].append(param)
        self._save()
        return param

    def update_custom_parameter(
        self,
        param_id: str,
        **fields,
    ) -> Optional[dict]:
        for param in self._data.get("custom_parameters", []):
            if param.get("id") == param_id:
                for k, v in fields.items():
                    if k in ("value", "description"):
                        param[k] = v
                param["created_at"] = time.time()
                self._save()
                return param
        return None

    def delete_custom_parameter(self, param_id: str) -> bool:
        params = self._data.get("custom_parameters", [])
        for i, p in enumerate(params):
            if p.get("id") == param_id:
                params.pop(i)
                self._save()
                return True
        return False

    # --- Search ---

    def search_requirements(self, query: str) -> list[dict]:
        q = query.lower()
        return [
            r for r in self._data.get("requirements", [])
            if q in r.get("text", "").lower()
            or q in r.get("category", "").lower()
        ]

    def search_habits(self, query: str) -> list[dict]:
        q = query.lower()
        return [
            h for h in self._data.get("habits", [])
            if q in h.get("pattern", "").lower()
            or q in h.get("context", "").lower()
        ]

    # --- Clear ---

    def clear_all(self) -> None:
        self._data = {
            "user_id": self.user_id,
            "created_at": time.time(),
            "updated_at": time.time(),
            "preferences": {},
            "requirements": [],
            "habits": [],
            "custom_parameters": [],
        }
        self._save()
