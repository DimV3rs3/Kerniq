"""Telegram Bot implementation.

Handles polling, message routing, command parsing, attachment processing,
status updates, and file delivery. Uses aiogram 3.x for async Telegram API.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger("plugin.telegram_integration.bot")

try:
    from aiogram import Bot, Dispatcher, types
    from aiogram.client.session.aiohttp import AiohttpSession
    from aiogram.filters import Command, CommandStart
    from aiogram.types import FSInputFile, BufferedInputFile
    AIOPKG = True
except ImportError:
    AIOPKG = False


# --------------------------------------------------------------------------- #
#  Constants                                                                  #
# --------------------------------------------------------------------------- #

_DEFAULT_API_URL = "https://api.telegram.org"
_MAX_OUTGOING_FILES = 10
_DEFAULT_FILE_SIZE_LIMIT = 2_000_000_000  # 2 GB for local Bot API Server
_STANDARD_FILE_SIZE_LIMIT = 50 * 1024 * 1024  # 50 MB for cloud Bot API

_COMMANDS = {"/delete", "/stop", "/status", "/config"}


# --------------------------------------------------------------------------- #
#  Attachment handling                                                        #
# --------------------------------------------------------------------------- #

def _safe_name(original: str, tg_user_id: int) -> str:
    """Generate a safe filename preserving the original extension."""
    stem = Path(original).stem[:80] or f"tg_{tg_user_id}"
    suffix = Path(original).suffix.lower()
    return f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"


def _is_blocked_type(suffix: str) -> bool:
    """Check against the same blocked types as WebUI."""
    blocked = {
        "svg", "ico", "heic", "heif", "tif", "tiff",
        "mp4", "mov", "mkv", "webm", "avi", "wmv", "m4v", "mpg", "mpeg",
        "mp3", "wav", "ogg", "flac", "aac", "m4a", "wma", "opus",
        "exe", "dll", "bin", "iso", "dmg", "msi",
    }
    return suffix.lstrip(".") in blocked


def _validate_file_size(size: int, limit: int) -> Optional[str]:
    """Return error message if size exceeds limit."""
    if size > limit:
        return f"File too large ({size} bytes). Maximum is {limit} bytes."
    if size < 0:
        return "Invalid file size."
    return None


async def _download_file_to_attachments(
    bot: Bot,
    file_path: str,
    attachments_dir: Path,
    tg_user_id: int,
    original_name: str = "",
    max_bytes: int = 200_000_000,
) -> Optional[dict]:
    """Download a Telegram file into the Kerniq attachments directory."""
    try:
        file_info = await bot.get_file(file_path)
    except Exception as exc:
        logger.warning("Failed to get file info from Telegram: %s", exc)
        return None

    url = f"https://api.telegram.org/file/bot{bot.token}/{file_info.file_path}"
    
    # Download via requests-like approach using aiohttp (available through aiogram's session)
    try:
        import aiohttp
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    logger.warning("Failed to download file: HTTP %d", resp.status)
                    return None
                data = await resp.read()
    except Exception as exc:
        logger.warning("Failed to download Telegram file: %s", exc)
        return None

    if len(data) > max_bytes:
        logger.warning("File exceeds max size: %d bytes", len(data))
        return None

    suffix = Path(original_name).suffix.lower() if original_name else ""
    safe_filename = _safe_name(original_name or "file", tg_user_id)
    
    # Check blocked types by extension
    if suffix and _is_blocked_type(suffix):
        logger.warning("Blocked file type: %s", suffix)
        return None

    attachments_dir.mkdir(parents=True, exist_ok=True)
    dest = attachments_dir / safe_filename
    
    # Handle name conflicts
    i = 1
    while dest.exists():
        stem = Path(safe_filename).stem
        ext = Path(safe_filename).suffix
        dest = attachments_dir / f"{stem}_{i}{ext}"
        i += 1

    try:
        dest.write_bytes(data)
    except OSError as exc:
        logger.warning("Failed to write attachment: %s", exc)
        return None

    return {
        "path": str(dest),
        "name": original_name or safe_filename,
        "size": len(data),
    }


# --------------------------------------------------------------------------- #
#  Status messages                                                            #
# --------------------------------------------------------------------------- #

_STATUS_EMOJI = {
    "thinking": "🧠",
    "waiting_tool": "⏳",
    "executing": "🔧",
    "continuing": "🔄",
    "success": "✅",
    "error": "❌",
    "cancelled": "⛔",
}


def _format_status_text(
    status: str,
    model_name: str = "",
    plan_items: Optional[list] = None,
    tool_summary: Optional[str] = None,
) -> str:
    """Format a user-facing status message."""
    emoji = _STATUS_EMOJI.get(status, "📋")
    lines = [f"{emoji} *{status.replace('_', ' ').title()}*"]
    
    if model_name:
        lines.append(f"Model: {model_name}")
    
    if plan_items and isinstance(plan_items, list):
        open_items = [i for i in plan_items if isinstance(i, dict) 
                      and str(i.get("status", "")) not in ("done", "skipped", "failed")]
        if open_items:
            lines.append(f"*Plan ({len(open_items)} items)*:")
            for item in open_items[:5]:  # Limit display
                title = str(item.get("title", ""))
                item_status = str(item.get("status", "pending"))
                lines.append(f"  - [{item_status}] {title}")
            if len(open_items) > 5:
                lines.append(f"  ... and {len(open_items) - 5} more")
    
    if tool_summary:
        lines.append(tool_summary)
    
    # Telegram markdownv2 has a 4096 char limit; truncate gracefully
    text = "\n".join(lines)
    if len(text) > 3800:
        text = text[:3750] + "\n… [truncated]"
    return text


# --------------------------------------------------------------------------- #
#  File delivery                                                              #
# --------------------------------------------------------------------------- #

def _is_sensitive_path(rel_path: str, workspace_root: Path) -> bool:
    """Check if a file should be excluded from the archive."""
    sensitive_names = {
        ".env", ".gitignore", "secrets.json", "credentials.json",
        "api_keys.txt", ".kerniq-secrets",
    }
    p = Path(rel_path)
    name = p.name.lower()
    if name in sensitive_names:
        return True
    
    # Skip hidden directories except .kerniq-view related ones
    parts = [part for part in p.parts if part.startswith(".") and part not in (".", "..")]
    if parts and all(part.startswith(".git") or part == ".env" or "secret" in part.lower() 
                     for part in parts):
        return True
    
    # Skip large dependency directories
    skip_dirs = {"node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", 
                 "venv", ".venv", "dist", "build", ".kerniq-venv"}
    for part in p.parts:
        if part in skip_dirs:
            return True
    
    # Skip file extensions that are not useful to deliver
    blocked_ext = {".pyc", ".pyo", ".class", ".o", ".so", ".dll", ".exe", 
                   ".log", ".tmp", ".temp"}
    if p.suffix.lower() in blocked_ext:
        return True
    
    # Skip files that are too large (> 500 MB)
    try:
        full_path = workspace_root / rel_path
        if full_path.exists():
            size = full_path.stat().st_size
            if size > 500_000_000:
                return True
    except OSError:
        pass
    
    # Ensure file is inside workspace root
    try:
        resolved = (workspace_root / rel_path).resolve()
        return not resolved.is_relative_to(workspace_root.resolve())
    except (OSError, ValueError):
        return True


async def _create_archive_for_delivery(
    relevant_files: List[str],
    workspace_root: Path,
    attachments_dir: Path,
) -> Optional[Path]:
    """Create a ZIP archive of relevant files for Telegram delivery."""
    import zipfile
    
    temp_zip = attachments_dir / f"telegram_output_{uuid.uuid4().hex[:8]}.zip"
    
    included = []
    for rel_path in relevant_files:
        if _is_sensitive_path(rel_path, workspace_root):
            continue
        full_path = workspace_root / rel_path
        try:
            if not full_path.exists() or not full_path.is_file():
                continue
            if full_path.stat().st_size == 0:
                continue
        except OSError:
            continue
        
        arcname = str(full_path.relative_to(workspace_root))
        included.append((full_path, arcname))
    
    if len(included) > _MAX_OUTGOING_FILES:
        logger.info("Limiting archive to %d files", _MAX_OUTGOING_FILES)
        included = included[:_MAX_OUTGOING_FILES]
    
    if not included:
        return None
    
    try:
        with zipfile.ZipFile(temp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for full_path, arcname in included:
                zf.write(full_path, arcname)
        return temp_zip
    except Exception as exc:
        logger.error("Failed to create archive: %s", exc)
        try:
            if temp_zip.exists():
                temp_zip.unlink()
        except OSError:
            pass
        return None


# --------------------------------------------------------------------------- #
#  Bot state manager                                                          #
# --------------------------------------------------------------------------- #

class TelegramBotManager:
    """Manages the Telegram bot lifecycle, polling, and message handling."""

    def __init__(
        self,
        token: str,
        api_url: str = _DEFAULT_API_URL,
        max_file_size: int = _STANDARD_FILE_SIZE_LIMIT,
    ):
        if not AIOPKG:
            raise ImportError("aiogram is required for Telegram integration")
        
        self._token = token
        self._api_url = api_url
        self._max_file_size = max_file_size

        self.bot = Bot(token=token)
        self.session = getattr(self.bot, "session", None)
        base = (api_url or _DEFAULT_API_URL).rstrip("/")
        if base and base != _DEFAULT_API_URL.rstrip("/"):
            try:
                from aiogram.client.telegram import TelegramAPIServer

                self.session = AiohttpSession(api=TelegramAPIServer.from_base(base))
                self.bot = Bot(token=token, session=self.session)
            except Exception:
                logger.warning("Custom Telegram API URL was not applied.")
                self.bot = Bot(token=token)
                self.session = getattr(self.bot, "session", None)
        self.dp = Dispatcher()
        
        # State
        self._running = False
        self._polling_task: Optional[asyncio.Task] = None
        
        # Callbacks set by the plugin
        self.on_message_callback = None  # callable(bot, update, storage, user_id, attachments_dir)
        self.on_error_callback = None    # callable(error)
        
        # Register commands
        self._register_commands()

    def _register_commands(self):
        @self.dp.message()
        async def handle_update(message: types.Message):
            if self.on_message_callback and message.from_user:
                try:
                    await self.on_message_callback(
                        self.bot, message, None,
                        message.from_user.id, None
                    )
                except Exception as exc:
                    logger.error("Error handling update: %s", exc)
                    if self.on_error_callback:
                        try:
                            await self.on_error_callback(exc)
                        except Exception:
                            pass

    async def start_polling(self, on_update=None):
        """Start long polling in a background task."""
        if self._running:
            return
        
        self._running = True
        
        async def poll_updates():
            try:
                updater = self.dp.start_polling(
                    self.bot,
                    skip_updates=True,
                    timeout=10,
                )
                await updater
            except asyncio.CancelledError:
                logger.info("Polling task cancelled")
            except Exception as exc:
                logger.error("Polling error: %s", exc)
                if self.on_error_callback:
                    try:
                        await self.on_error_callback(exc)
                    except Exception:
                        pass

        self._polling_task = asyncio.create_task(poll_updates())
        logger.info("Telegram bot polling started")

    async def stop_polling(self):
        """Stop the polling loop."""
        if not self._running or not self._polling_task:
            return
        
        self._running = False
        try:
            await self.dp.stop_polling()
        except Exception as exc:
            logger.warning("Error stopping polling: %s", exc)
        
        if self._polling_task and not self._polling_task.done():
            self._polling_task.cancel()
            try:
                await self._polling_task
            except asyncio.CancelledError:
                pass
        
        # Clean up session
        try:
            await self.session.shutdown()
        except Exception:
            pass
        
        logger.info("Telegram bot polling stopped")

    @property
    def is_running(self) -> bool:
        return self._running
