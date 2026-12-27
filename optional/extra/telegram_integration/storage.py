"""Secure storage for Telegram plugin data.

Handles:
- Encrypted bot token and secrets (OS keyring or AES-GCM fallback).
- Registered Telegram accounts with pairing tokens.
- Per-user conversation state mapping.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("plugin.telegram_integration.storage")


# --------------------------------------------------------------------------- #
#  Encryption helpers                                                        #
# --------------------------------------------------------------------------- #

class _SecretStore:
    """Bot token stored with Kerniq's encrypted settings key."""

    def __init__(self, state_dir: Path):
        self._dir = Path(state_dir)
        self._path = self._dir / "telegram_secrets.json"
        self._lock = asyncio.Lock()

    def read_token(self) -> Optional[str]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        stored = data.get("bot_token") if isinstance(data, dict) else None
        if not isinstance(stored, str) or not stored:
            return None
        from Kerniq.settings.secrets import decrypt_secret

        plain = decrypt_secret(self._dir, stored)
        return plain or None

    def write_token(self, token: str) -> None:
        from Kerniq.settings.secrets import encrypt_secret

        sealed = encrypt_secret(self._dir, token or "")
        self._dir.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"bot_token": sealed}), encoding="utf-8")
        tmp.replace(self._path)

    async def get_token(self) -> Optional[str]:
        return self.read_token()

    async def set_token(self, token: str) -> None:
        async with self._lock:
            self.write_token(token)

    async def remove_token(self) -> None:
        async with self._lock:
            try:
                if self._path.exists():
                    self._path.unlink()
            except OSError:
                pass


class TelegramThreads:
    """One short transcript per Telegram user. It is not a Kerniq chat."""

    def __init__(self, state_dir: Path):
        self._path = Path(state_dir) / "telegram_threads.json"
        self._lock = asyncio.Lock()

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _dump(self, data: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._path)

    async def history(self, user_id: int, limit: int = 20) -> list:
        async with self._lock:
            rows = self._load().get(str(user_id)) or []
        if not isinstance(rows, list):
            return []
        clean = [
            row for row in rows
            if isinstance(row, dict) and row.get("role") in {"user", "assistant"}
        ]
        return clean[-max(1, int(limit)):]

    async def append(self, user_id: int, role: str, text: str) -> None:
        async with self._lock:
            data = self._load()
            rows = data.get(str(user_id))
            if not isinstance(rows, list):
                rows = []
            rows.append({"role": role, "text": str(text or "")[:8000]})
            data[str(user_id)] = rows[-40:]
            self._dump(data)

    async def clear(self, user_id: int) -> None:
        async with self._lock:
            data = self._load()
            data.pop(str(user_id), None)
            self._dump(data)


# --------------------------------------------------------------------------- #
#  Pairing tokens                                                             #
# --------------------------------------------------------------------------- #

class _PairingTokenStore:
    """Single-use, time-limited pairing tokens. Stores only hashes."""

    def __init__(self, state_dir: Path):
        self._path = state_dir / "telegram_pairing.json"
        self._lock = asyncio.Lock()

    async def create_token(self, ttl_seconds: int = 300) -> str:
        raw = uuid.uuid4().hex
        h = hashlib.sha256(raw.encode()).hexdigest()
        token_record = {
            "hash": h,
            "created_at": time.time(),
            "ttl": ttl_seconds,
            "used": False,
        }
        async with self._lock:
            await self._save_token(token_record)
        return raw

    async def validate_and_consume(self, token: str) -> bool:
        h = hashlib.sha256(token.encode()).hexdigest()
        async with self._lock:
            tokens = await self._load_tokens()
            for rec in tokens:
                if hmac.compare_digest(rec["hash"], h):
                    now = time.time()
                    if rec.get("used") or (now - rec["created_at"]) > rec.get("ttl", 300):
                        return False
                    rec["used"] = True
                    await self._save_tokens(tokens)
                    return True
            return False

    async def revoke_token(self, token: str) -> None:
        h = hashlib.sha256(token.encode()).hexdigest()
        async with self._lock:
            tokens = [t for t in (await self._load_tokens()) if not hmac.compare_digest(t["hash"], h)]
            await self._save_tokens(tokens)

    async def _load_tokens(self) -> list:
        try:
            text = self._path.read_text(encoding="utf-8")
            data = json.loads(text)
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    async def _save_tokens(self, tokens: list) -> None:
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(tokens), encoding="utf-8")
        try:
            tmp.replace(self._path)
        except OSError:
            self._path.write_text(json.dumps(tokens), encoding="utf-8")

    async def _save_token(self, rec: dict) -> None:
        tokens = await self._load_tokens()
        tokens.append(rec)
        await self._save_tokens(tokens)


# --------------------------------------------------------------------------- #
#  Registered accounts                                                        #
# --------------------------------------------------------------------------- #

class _AccountStore:
    """Maps telegram_user_id → {kerniq_user_id, display_name, registered_at}."""

    def __init__(self, state_dir: Path):
        self._path = state_dir / "telegram_accounts.json"
        self._lock = asyncio.Lock()

    async def get_account(self, tg_user_id: int) -> Optional[dict]:
        accounts = await self._load_accounts()
        for acc in accounts:
            if str(acc["tg_user_id"]) == str(tg_user_id):
                return acc
        return None

    async def get_kerniq_user(self, tg_user_id: int) -> Optional[str]:
        acc = await self.get_account(tg_user_id)
        return acc["kerniq_user_id"] if acc else None

    async def register_account(
        self,
        tg_user_id: int,
        kerniq_user_id: str,
        display_name: str = "",
    ) -> dict:
        accounts = await self._load_accounts()
        for i, acc in enumerate(accounts):
            if str(acc["tg_user_id"]) == str(tg_user_id):
                accounts[i] = {
                    "tg_user_id": tg_user_id,
                    "kerniq_user_id": kerniq_user_id,
                    "display_name": display_name or f"User_{tg_user_id}",
                    "registered_at": acc.get("registered_at", time.time()),
                }
                await self._save_accounts(accounts)
                return accounts[i]
        new_acc = {
            "tg_user_id": tg_user_id,
            "kerniq_user_id": kerniq_user_id,
            "display_name": display_name or f"User_{tg_user_id}",
            "registered_at": time.time(),
        }
        accounts.append(new_acc)
        await self._save_accounts(accounts)
        return new_acc

    async def list_accounts(self) -> List[dict]:
        return await self._load_accounts()

    async def revoke_account(self, tg_user_id: int) -> bool:
        accounts = await self._load_accounts()
        before = len(accounts)
        accounts = [a for a in accounts if str(a["tg_user_id"]) != str(tg_user_id)]
        if len(accounts) < before:
            await self._save_accounts(accounts)
            return True
        return False

    async def delete_account(self, tg_user_id: int) -> bool:
        return await self.revoke_account(tg_user_id)

    async def _load_accounts(self) -> list:
        try:
            text = self._path.read_text(encoding="utf-8")
            data = json.loads(text)
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    async def _save_accounts(self, accounts: list) -> None:
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(accounts), encoding="utf-8")
        try:
            tmp.replace(self._path)
        except OSError:
            self._path.write_text(json.dumps(accounts), encoding="utf-8")


# --------------------------------------------------------------------------- #
#  Conversation state per Telegram account                                    #
# --------------------------------------------------------------------------- #

class _ConversationStateStore:
    """Maps tg_user_id → {kerniq_chat_id, status_message_ids, last_update}."""

    def __init__(self, state_dir: Path):
        self._path = state_dir / "telegram_conversations.json"
        self._lock = asyncio.Lock()

    async def get_state(self, tg_user_id: int) -> Optional[dict]:
        states = await self._load_states()
        for st in states:
            if str(st["tg_user_id"]) == str(tg_user_id):
                return st
        return None

    async def set_chat_id(self, tg_user_id: int, chat_id: str) -> None:
        states = await self._load_states()
        for i, st in enumerate(states):
            if str(st["tg_user_id"]) == str(tg_user_id):
                states[i]["kerniq_chat_id"] = chat_id
                states[i]["last_update"] = time.time()
                await self._save_states(states)
                return
        new_st = {
            "tg_user_id": tg_user_id,
            "kerniq_chat_id": chat_id,
            "status_message_ids": {},  # run_id → message_id mapping
            "last_update": time.time(),
        }
        states.append(new_st)
        await self._save_states(states)

    async def clear_conversation(self, tg_user_id: int) -> None:
        states = await self._load_states()
        for i, st in enumerate(states):
            if str(st["tg_user_id"]) == str(tg_user_id):
                states[i]["kerniq_chat_id"] = ""
                states[i]["status_message_ids"] = {}
                states[i]["last_update"] = time.time()
                await self._save_states(states)
                return

    async def invalidate_deleted(self, valid_chat_ids: set) -> None:
        """Clear state for any chat that no longer exists in Kerniq."""
        states = await self._load_states()
        changed = False
        for st in states:
            cid = str(st.get("kerniq_chat_id", ""))
            if cid and cid not in valid_chat_ids:
                st["kerniq_chat_id"] = ""
                st["status_message_ids"] = {}
                st["last_update"] = time.time()
                changed = True
        if changed:
            await self._save_states(states)

    async def update_status_message(self, tg_user_id: int, run_id: str, message_id: int) -> None:
        states = await self._load_states()
        for i, st in enumerate(states):
            if str(st["tg_user_id"]) == str(tg_user_id):
                states[i]["status_message_ids"][run_id] = message_id
                states[i]["last_update"] = time.time()
                await self._save_states(states)
                return

    async def get_status_message(self, tg_user_id: int, run_id: str) -> Optional[int]:
        st = await self.get_state(tg_user_id)
        if st and isinstance(st.get("status_message_ids"), dict):
            return st["status_message_ids"].get(run_id)
        return None

    async def remove_status_message(self, tg_user_id: int, run_id: str) -> None:
        states = await self._load_states()
        for i, st in enumerate(states):
            if str(st["tg_user_id"]) == str(tg_user_id):
                sids = st.get("status_message_ids", {}) or {}
                if run_id in sids:
                    del sids[run_id]
                    states[i]["status_message_ids"] = sids
                    await self._save_states(states)
                return

    async def _load_states(self) -> list:
        try:
            text = self._path.read_text(encoding="utf-8")
            data = json.loads(text)
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    async def _save_states(self, states: list) -> None:
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(states), encoding="utf-8")
        try:
            tmp.replace(self._path)
        except OSError:
            self._path.write_text(json.dumps(states), encoding="utf-8")


# --------------------------------------------------------------------------- #
#  Public API                                                                 #
# --------------------------------------------------------------------------- #

class TelegramStorage:
    """Unified storage for the Telegram plugin."""

    def __init__(self, state_dir: Path):
        self._secrets = _SecretStore(state_dir)
        self._pairing = _PairingTokenStore(state_dir)
        self._accounts = _AccountStore(state_dir)
        self._conv_state = _ConversationStateStore(state_dir)
        self._threads = TelegramThreads(state_dir)

    @property
    def threads(self) -> TelegramThreads:
        return self._threads

    @property
    def secrets(self) -> _SecretStore:
        return self._secrets

    @property
    def pairing(self) -> _PairingTokenStore:
        return self._pairing

    @property
    def accounts(self) -> _AccountStore:
        return self._accounts

    @property
    def conv_state(self) -> _ConversationStateStore:
        return self._conv_state


# --------------------------------------------------------------------------- #
#  Check if secure storage is available                                       #
# --------------------------------------------------------------------------- #

def check_secure_storage_available(state_dir: Path) -> bool:
    """Return True if the OS provides secure credential storage."""
    try:
        import keyring
        return True
    except ImportError:
        pass
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.crypt32.CryptUnprotectData  # type: ignore
            return True
        except (OSError, AttributeError):
            pass
    return False
