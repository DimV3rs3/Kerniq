"""Генератор кратких сводок для кросс-чатовой памяти."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Optional


class SummaryGenerator:
    """Генерирует и управляет сводками чатов."""

    MAX_WORDS = 500

    def __init__(self, state_dir: Path | str):
        self.root = Path(state_dir) / "memory" / "summaries"
        self.index_path = Path(state_dir) / "memory" / "chat_summaries.json"
        self.root.mkdir(parents=True, exist_ok=True)
        self._load_index()

    def _load_index(self) -> None:
        if self.index_path.is_file():
            try:
                self._index: dict[str, dict] = json.loads(
                    self.index_path.read_text(encoding="utf-8")
                )
            except Exception:
                self._index = {}
        else:
            self._index = {}

    def _save_index(self) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(
            json.dumps(self._index, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_summary(self, chat_id: str) -> Optional[dict]:
        """Получить сводку чата по ID."""
        return self._index.get(chat_id)

    def list_summaries(self) -> list[dict]:
        """Список всех сводок, отсортированный по last_used_at."""
        items = list(self._index.values())
        items.sort(key=lambda x: x.get("last_used_at", 0), reverse=True)
        return items

    def search_summaries(self, query: str) -> list[dict]:
        """Поиск по сводкам (по chat_id, summary_text, title)."""
        query_lower = query.lower()
        results = []
        for item in self._index.values():
            if (
                query_lower in item.get("chat_id", "").lower()
                or query_lower in item.get("summary_text", "").lower()
                or query_lower in item.get("title", "").lower()
            ):
                results.append(item)
        results.sort(key=lambda x: x.get("last_used_at", 0), reverse=True)
        return results

    def save_summary(
        self,
        chat_id: str,
        summary_text: str,
        title: str = "",
        status: str = "выполнено",
        tokens_count: int = 0,
        last_used_at: Optional[float] = None,
    ) -> dict:
        """Сохранить сводку чата."""
        now = time.time()
        summary = {
            "chat_id": chat_id,
            "summary_text": summary_text[:self.MAX_WORDS * 6],  # ~500 слов в UTF-8
            "title": title,
            "status": status,
            "tokens_count": tokens_count,
            "created_at": now,
            "last_used_at": last_used_at or now,
        }
        self._index[chat_id] = summary
        # Сохранить полную сводку в отдельный файл
        summary_file = self.root / f"{chat_id}.json"
        summary_file.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self._save_index()
        return summary

    def delete_summary(self, chat_id: str) -> bool:
        """Удалить сводку чата."""
        if chat_id in self._index:
            del self._index[chat_id]
            summary_file = self.root / f"{chat_id}.json"
            try:
                summary_file.unlink(missing_ok=True)
            except OSError:
                pass
            self._save_index()
            return True
        return False

    def clear_all(self) -> int:
        """Очистить все сводки."""
        count = len(self._index)
        for chat_id in list(self._index.keys()):
            summary_file = self.root / f"{chat_id}.json"
            try:
                summary_file.unlink(missing_ok=True)
            except OSError:
                pass
        self._index = {}
        self._save_index()
        return count

    def update_last_used(self, chat_id: str) -> None:
        """Обновить timestamp последнего использования."""
        if chat_id in self._index:
            self._index[chat_id]["last_used_at"] = time.time()
            self._save_index()
