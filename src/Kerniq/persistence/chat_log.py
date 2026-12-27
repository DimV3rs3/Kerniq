"""On-disk chat log. Survives a browser refresh while the agent is still running.

The UI plugin reads this. The agent core does not import the UI.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Optional

from .transcript import project_events


def _safe_id(value: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in (value or "chat"))[:80]


class ChatLog:
    def __init__(self, state_dir: Path | str):
        self.root = Path(state_dir) / "chats"
        self._lock = threading.Lock()
        self._io_lock = threading.Lock()
        self._mem: dict[str, dict] = {}
        self._last_flush = 0.0

    def _path(self, chat_id: str) -> Path:
        return self.root / f"{_safe_id(chat_id)}.json"

    def _run_path(self, run_id: str) -> Path:
        return self.root / f"run-{_safe_id(run_id)}.json"

    def begin(
        self,
        chat_id: str,
        run_id: str,
        user_text: str,
        attachments: Optional[list] = None,
    ) -> None:
        prior: list = []
        model_prior: list = []
        old = None
        with self._lock:
            old = self._mem.get(str(chat_id))
            if old is None:
                path = self._path(str(chat_id))
                if path.exists():
                    try:
                        old = json.loads(path.read_text(encoding="utf-8"))
                    except Exception:
                        old = None
        if old:
            if old.get("messages_model"):
                model_prior = list(old["messages_model"])
            else:
                model_prior = []
            if old.get("messages_full"):
                prior = list(old["messages_full"])
            elif old.get("done"):
                prior = project_events(
                    old.get("user_text") or "",
                    old.get("events") or [],
                    done=True,
                    attachments=old.get("attachments") or [],
                )
                prior = list(old.get("prior_messages") or []) + prior
            elif old.get("prior_messages"):
                prior = list(old["prior_messages"])
        else:
            model_prior = []
        kept_imports = []
        if isinstance(old, dict) and isinstance(old.get("mcp_imports"), list):
            kept_imports = [str(item) for item in old.get("mcp_imports") if str(item or "").strip()]
        now = time.time()
        rec = {
            "chat_id": str(chat_id),
            "run_id": str(run_id),
            "user_text": user_text or "",
            "attachments": list(attachments or []),
            "prior_messages": prior,
            "messages_model": model_prior,
            "messages_full": [],
            "events": [],
            "done": False,
            "error": None,
            "updated_at": now,
            "created_at": now,
            "last_used_at": now,
            "finished_at": 0.0,
            "summary": "",
            "title": "",
            "mcp_imports": kept_imports,
        }
        with self._lock:
            self._mem[str(chat_id)] = rec
            self._mem["run:" + str(run_id)] = rec
            self._write(rec)

    def save_model_messages(self, chat_id: str, rows: list) -> None:
        """Transcript the next model call must continue. Survives a restart.

        Called while an event append may already hold the lock, so this must
        not take that lock or the run never finishes.
        """
        rec = self._mem.get(str(chat_id))
        if rec is None:
            path = self._path(str(chat_id))
            if path.exists():
                try:
                    rec = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    rec = None
        if rec is None:
            rec = {
                "chat_id": str(chat_id),
                "run_id": "",
                "user_text": "",
                "attachments": [],
                "prior_messages": [],
                "messages_full": [],
                "events": [],
                "done": True,
                "error": None,
            }
        rec["messages_model"] = [dict(row) for row in rows if isinstance(row, dict)]
        rec["updated_at"] = time.time()
        self._mem[str(chat_id)] = rec
        if rec.get("run_id"):
            self._mem["run:" + str(rec["run_id"])] = rec
        self._write(rec)

    def mcp_imports(self, chat_id: str) -> list[str]:
        rec = self._record(str(chat_id))
        raw = (rec or {}).get("mcp_imports") or []
        if not isinstance(raw, list):
            return []
        out: list[str] = []
        seen = set()
        for item in raw:
            name = str(item or "").strip()
            key = name.lower()
            if name and key not in seen:
                seen.add(key)
                out.append(name)
        return out

    def set_mcp_imports(self, chat_id: str, names: list) -> None:
        key = str(chat_id or "")
        if not key:
            return
        rec = self._record(key)
        if rec is None:
            rec = {
                "chat_id": key,
                "run_id": "",
                "user_text": "",
                "attachments": [],
                "prior_messages": [],
                "messages_full": [],
                "events": [],
                "done": True,
                "error": None,
            }
        cleaned: list[str] = []
        seen = set()
        for item in names or []:
            name = str(item or "").strip()
            low = name.lower()
            if name and low not in seen:
                seen.add(low)
                cleaned.append(name)
        rec["mcp_imports"] = cleaned
        rec["updated_at"] = time.time()
        self._mem[key] = rec
        if rec.get("run_id"):
            self._mem["run:" + str(rec["run_id"])] = rec
        self._write(rec)

    def _record(self, chat_id: str) -> Optional[dict]:
        rec = self._mem.get(str(chat_id))
        if rec is not None:
            return rec
        path = self._path(str(chat_id))
        if not path.exists():
            return None
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if isinstance(rec, dict):
            self._mem[str(chat_id)] = rec
            return rec
        return None

    def forget(self, chat_id: str) -> None:
        """Drop one chat from memory and from disk. Missing files are fine."""
        key = str(chat_id or "")
        with self._lock:
            rec = self._mem.pop(key, None)
            run_id = str((rec or {}).get("run_id") or "")
            if run_id:
                self._mem.pop("run:" + run_id, None)
        for path in (self._path(key), self._run_path(str((rec or {}).get("run_id") or ""))):
            try:
                if path.is_file():
                    path.unlink()
            except OSError:
                logger = __import__("logging").getLogger(__name__)
                logger.info("chat log was not removed: %s", path, exc_info=True)

    def model_messages(self, chat_id: str) -> list:
        with self._lock:
            rec = self._mem.get(str(chat_id))
            if rec is None:
                path = self._path(str(chat_id))
                if path.exists():
                    try:
                        rec = json.loads(path.read_text(encoding="utf-8"))
                    except Exception:
                        rec = None
        if not rec:
            return []
        rows = rec.get("messages_model")
        if not isinstance(rows, list):
            return []
        return [dict(row) for row in rows if isinstance(row, dict)]

    def append(self, run_id: str, event: dict) -> None:
        with self._lock:
            rec = self._mem.get("run:" + str(run_id))
            if rec is None:
                rec = self._read_run(str(run_id))
                if rec is None:
                    return
                self._mem["run:" + str(run_id)] = rec
                self._mem[rec["chat_id"]] = rec
            rec["events"].append(dict(event))
            now = time.time()
            rec["updated_at"] = now
            rec["last_used_at"] = now
            now = time.monotonic()
            important = event.get("type") in {
                "tool",
                "assistant",
                "think_done",
                "approval",
                "file_op",
                "status",
            }
            should_flush = important or now - self._last_flush > 0.4
            if should_flush:
                self._last_flush = now
        if should_flush and rec is not None:
            self._write(rec)

    def finish(self, run_id: str, *, done: bool = True, error: Optional[str] = None) -> None:
        rec = None
        with self._lock:
            rec = self._mem.get("run:" + str(run_id))
            if rec is None:
                return
            rec["done"] = done
            rec["error"] = error
            now = time.time()
            rec["updated_at"] = now
            rec["finished_at"] = now
            rec["last_used_at"] = now
            current = project_events(
                rec.get("user_text") or "",
                rec.get("events") or [],
                done=True,
                attachments=rec.get("attachments") or [],
            )
            rec["messages_full"] = list(rec.get("prior_messages") or []) + current
        if rec is not None:
            self._write(rec)

    def events_since(self, run_id: str, cursor: int) -> dict:
        with self._lock:
            rec = self._mem.get("run:" + str(run_id)) or self._read_run(str(run_id))
        if rec is None:
            return {"error": "unknown run", "events": [], "done": True, "cursor": cursor}
        events = rec.get("events") or []
        try:
            idx = max(0, int(cursor))
        except (TypeError, ValueError):
            idx = 0
        chunk = events[idx:]
        return {
            "events": chunk,
            "done": bool(rec.get("done")),
            "error": rec.get("error"),
            "cursor": idx + len(chunk),
        }

    def snapshot(self, chat_id: str) -> dict:
        with self._lock:
            rec = self._mem.get(str(chat_id))
            if rec is None:
                path = self._path(str(chat_id))
                if path.exists():
                    try:
                        rec = json.loads(path.read_text(encoding="utf-8"))
                    except Exception:
                        rec = None
        if not rec:
            return {"chat_id": chat_id, "messages": [], "active": False, "cursor": 0}
        events = rec.get("events") or []
        if rec.get("done") and rec.get("messages_full"):
            messages = list(rec["messages_full"])
        else:
            current = project_events(
                rec.get("user_text") or "",
                events,
                done=bool(rec.get("done")),
                attachments=rec.get("attachments") or [],
            )
            messages = list(rec.get("prior_messages") or []) + current
        active = bool(rec.get("run_id")) and not rec.get("done")
        return {
            "chat_id": rec.get("chat_id") or chat_id,
            "run_id": rec.get("run_id"),
            "messages": messages,
            "active": active,
            "done": bool(rec.get("done")),
            "cursor": len(events),
            "error": rec.get("error"),
        }

    def _read_run(self, run_id: str) -> Optional[dict]:
        path = self._run_path(run_id)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _write(self, rec: dict) -> None:
        with self._io_lock:
            self.root.mkdir(parents=True, exist_ok=True)
            blob = json.dumps(rec, ensure_ascii=False)
            paths = [self._path(rec["chat_id"])]
            run_id = str(rec.get("run_id") or "")
            if run_id:
                paths.append(self._run_path(run_id))
            for path in paths:
                self._atomic_write(path, blob)

    def _atomic_write(self, path: Path, blob: str) -> None:
        """Write JSON. On Windows a locked or foreign-owned target makes
        Path.replace raise PermissionError; fall back to an in-place write."""
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(blob, encoding="utf-8")
        except OSError:
            # Could not even create the temp file. Try the target directly.
            path.write_text(blob, encoding="utf-8")
            return
        # Prefer atomic replace. Retry briefly for transient Windows locks.
        for attempt in range(3):
            try:
                tmp.replace(path)
                return
            except PermissionError:
                if attempt < 2:
                    time.sleep(0.05 * (attempt + 1))
                    continue
                break
            except OSError:
                break
        # Fallback: overwrite the target in place, then drop the temp.
        try:
            path.write_text(blob, encoding="utf-8")
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
