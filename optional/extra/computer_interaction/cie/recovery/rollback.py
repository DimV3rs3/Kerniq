"""Rollback journal for file operations (stage 13).

Before a CIE file mutation (write/delete) the previous state is copied into
the journal, so a failed or unwanted change can be undone. The journal is
content-addressed (sha256 of the original bytes) and append-only on disk
(``journal.jsonl``); entries are never rewritten in place.

Design rules:
- Backups are best-effort: a journal failure must not block the primary
  operation, but the operation result reports ``backed_up=False`` honestly.
- Restore copies the journal backup back over the target; it never deletes
  the journal entry (audit trail).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass(frozen=True)
class JournalEntry:
    entry_id: int
    ts: float
    op: str            # "write" | "delete"
    target: str        # original file path
    backup: str        # journal file path holding the original content
    sha256: str
    existed: bool       # did the target exist before the operation?

    def to_dict(self) -> dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "ts": self.ts,
            "op": self.op,
            "target": self.target,
            "backup": self.backup,
            "sha256": self.sha256,
            "existed": self.existed,
        }


class RollbackJournal:
    def __init__(self, journal_dir: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._entries: list[JournalEntry] = []
        self._dir: Optional[Path] = None
        self._jsonl: Optional[Path] = None
        if journal_dir is not None:
            try:
                Path(journal_dir).mkdir(parents=True, exist_ok=True)
                self._dir = Path(journal_dir)
                self._jsonl = self._dir / "journal.jsonl"
            except OSError:
                self._dir = None
                self._jsonl = None

    @property
    def enabled(self) -> bool:
        return self._dir is not None

    @property
    def dir(self) -> Optional[Path]:
        return self._dir

    # ---- journaling ------------------------------------------------------------------------------

    def backup_before_write(self, target: Path) -> Optional[str]:
        """Back up an existing file before it is overwritten. Returns the
        journal path, or None when the file did not exist / journaling is off."""
        target = Path(target)
        if self._dir is None or not target.exists():
            return None
        return self._backup(target, op="write")

    def backup_before_delete(self, target: Path) -> Optional[str]:
        """Back up a file before it is deleted."""
        target = Path(target)
        if self._dir is None or not target.exists():
            return None
        return self._backup(target, op="delete")

    def _backup(self, target: Path, *, op: str) -> Optional[str]:
        with self._lock:
            try:
                content = target.read_bytes()
            except OSError:
                return None
            digest = hashlib.sha256(content).hexdigest()
            entry_id = len(self._entries)
            backup_path = self._dir / f"{entry_id:06d}_{digest[:12]}{target.suffix}"
            try:
                shutil.copy2(target, backup_path)
            except OSError:
                return None
            entry = JournalEntry(
                entry_id=entry_id, ts=time.time(), op=op,
                target=str(target.resolve()), backup=str(backup_path),
                sha256=digest, existed=True,
            )
            self._entries.append(entry)
            if self._jsonl is not None:
                try:
                    with open(self._jsonl, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps(entry.to_dict(), ensure_ascii=False) + "\n")
                except OSError:
                    pass
            return str(backup_path)

    # ---- restore -----------------------------------------------------------------------------

    def restore(self, entry_id: int, target: Optional[Path] = None) -> bool:
        """Restore a journaled backup over its target (or an explicit path)."""
        with self._lock:
            if entry_id < 0 or entry_id >= len(self._entries):
                return False
            entry = self._entries[entry_id]
            backup = Path(entry.backup)
            if not backup.exists():
                return False
            dest = Path(target) if target is not None else Path(entry.target)
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(backup, dest)
                return True
            except OSError:
                return False

    def restore_latest_for(self, target: Path) -> bool:
        """Restore the most recent backup for a path.

        The target is always resolved before comparison: journal entries store
        resolved paths, and the file may not exist at restore time.
        """
        target_str = str(Path(target).resolve())
        with self._lock:
            for entry in reversed(self._entries):
                if entry.target == target_str:
                    entry_id = entry.entry_id
                    break
            else:
                return False
        return self.restore(entry_id, target)

    # ---- inspection ---------------------------------------------------------------------------------

    def entries(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            return [e.to_dict() for e in self._entries[-limit:]]

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)