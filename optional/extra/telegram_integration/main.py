"""Telegram Integration Plugin for Kerniq.

This plugin provides Telegram as an alternative user interface for Kerniq.
It does NOT create a second agent, orchestrator, or conversation engine.
All execution goes through Kerniq's existing pipeline.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from Kerniq.plugins.base import Plugin, PluginContext
from Kerniq.plugins.live import note_live, drop_live
from Kerniq.plugins.manifest import PluginManifest
from Kerniq.interfaces.settings_schema import SettingsSchema, SettingField, SettingType

logger = logging.getLogger("plugin.telegram_integration")


# --------------------------------------------------------------------------- #
#  Try to import aiogram (optional at plugin load time)                      #
# --------------------------------------------------------------------------- #

AIOPKG_AVAILABLE = False
try:
    import aiogram  # noqa: F401
    AIOPKG_AVAILABLE = True
except ImportError:
    pass


# --------------------------------------------------------------------------- #
#  Import submodule components (use importlib to avoid relative import issue) #
# --------------------------------------------------------------------------- #

def _import_submodule(name: str):
    """Load a plugin submodule by name via importlib."""
    plug_dir = os.path.dirname(__file__)
    path = os.path.join(plug_dir, name + ".py")
    
    if not os.path.exists(path):
        raise ImportError(f"Submodule {name} not found at {path}")
    
    module_name = f"kerniq_plugin_plugin_telegram_integration.{name}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot create spec for {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


_storage_mod = _import_submodule("storage")
TelegramStorage = _storage_mod.TelegramStorage
check_secure_storage_available = _storage_mod.check_secure_storage_available

_bot_mod = _import_submodule("bot")
TelegramBotManager = _bot_mod.TelegramBotManager
_DEFAULT_API_URL = _bot_mod._DEFAULT_API_URL
_STANDARD_FILE_SIZE_LIMIT = _bot_mod._STANDARD_FILE_SIZE_LIMIT
_MAX_OUTGOING_FILES = _bot_mod._MAX_OUTGOING_FILES
_format_status_text = _bot_mod._format_status_text

_delivery_mod = _import_submodule("delivery")
_create_archive_for_delivery = _delivery_mod.ArchiveCreator
_download_file_to_attachments = _delivery_mod.RelevanceDetector


# --------------------------------------------------------------------------- #
#  Kerniq helper imports (lazy to avoid circular deps and path issues)       #
# --------------------------------------------------------------------------- #

def _get_chat_log(state_dir):
    """Lazy import of the Kerniq ChatLog."""
    try:
        from kerniq.persistence.chat_log import ChatLog as CoreChatLog
    except ImportError:
        from Kerniq.persistence.chat_log import ChatLog as CoreChatLog  # noqa
    return CoreChatLog(state_dir)


def _get_session_manager(storage_path, state_dir):
    """Lazy import of the Kerniq SessionManager."""
    try:
        from kerniq.storage.json_store import JsonStorage
        from kerniq.persistence.manager import SessionManager  # noqa
    except ImportError:
        from Kerniq.storage.json_store import JsonStorage
        from Kerniq.persistence.manager import SessionManager  # noqa
    store = JsonStorage(str((state_dir / "sessions").resolve()))
    return SessionManager(store)


def _get_settings_provider():
    """Lazy import of SettingsProvider."""
    try:
        from kerniq.settings.loader import SettingsProvider
    except ImportError:
        from Kerniq.settings.loader import SettingsProvider  # noqa
    return SettingsProvider()


def _get_ui_store(state_dir):
    """Lazy import of UiSettingsStore."""
    try:
        from kerniq.settings.ui_store import UiSettingsStore
    except ImportError:
        from Kerniq.settings.ui_store import UiSettingsStore  # noqa
    return UiSettingsStore(state_dir)


def _get_user_home(state_dir, user_id, core_settings):
    """Lazy import of user_home."""
    try:
        from kerniq.server.homes import user_home
    except ImportError:
        from Kerniq.server.homes import user_home  # noqa
    return user_home(state_dir, user_id, core_settings)


def _get_desktop_roots(ws_path):
    """Lazy import of desktop_roots."""
    try:
        from kerniq.security.roots import desktop_roots
    except ImportError:
        from Kerniq.security.roots import desktop_roots  # noqa
    return desktop_roots(ws_path)


def _get_anchored_dir(state_dir):
    """Lazy import of anchored_dir."""
    try:
        from kerniq.devtools.paths import anchored_dir
    except ImportError:
        from Kerniq.devtools.paths import anchored_dir  # noqa
    return anchored_dir(state_dir)


def _get_plugin_manager():
    """Lazy import of PluginManager."""
    try:
        from kerniq.plugins.manager import PluginManager
    except ImportError:
        from Kerniq.plugins.manager import PluginManager  # noqa
    return PluginManager


# --------------------------------------------------------------------------- #
#  Plugin settings                                                            #
# --------------------------------------------------------------------------- #

_SETTINGS_KEYS = {
    "bot_token",
    "api_url",
    "max_file_size",
    "auto_archive_delivered_files",
    "enable_webui_sync",
}


def _settings_schema() -> SettingsSchema:
    return SettingsSchema(
        component_id="telegram_integration",
        component_type="plugin",
        title="Telegram Integration",
        fields=[
            SettingField(
                key="bot_token",
                label="Bot token",
                type=SettingType.STRING,
                default="",
                description="Telegram bot token. Kerniq stores it encrypted.",
            ),
            SettingField(
                key="api_url",
                label="Telegram Bot API URL",
                type=SettingType.STRING,
                default=_DEFAULT_API_URL,
                description="Use https://api.telegram.org for cloud, or a local Bot API Server.",
            ),
            SettingField(
                key="max_file_size",
                label="Max File Size (MB)",
                type=SettingType.INT,
                default=50,
                minimum=1,
                maximum=2048,
                description="Maximum file size for Telegram delivery. 50 MB for cloud API, up to ~2000 MB for local Bot API Server.",
            ),
            SettingField(
                key="auto_archive_delivered_files",
                label="Auto-archive delivered files",
                type=SettingType.BOOL,
                default=True,
                description="Automatically archive relevant output files and deliver them to Telegram.",
            ),
            SettingField(
                key="enable_webui_sync",
                label="Show Telegram status in settings",
                type=SettingType.BOOL,
                default=False,
                description="Telegram keeps its own short thread. It does not create a Kerniq chat.",
            ),
        ],
    )


# --------------------------------------------------------------------------- #
#  Main Plugin Implementation                                                 #
# --------------------------------------------------------------------------- _

class PluginImpl(Plugin):
    """Kerniq plugin: Telegram bot interface."""

    def __init__(self) -> None:
        self._manifest = PluginManifest(
            plugin_id="telegram_integration",
            name="Telegram Integration",
            version="0.2.1",
            api_version="1.0",
            entry_point="main.PluginImpl",
            description="Telegram bot interface for Kerniq. The Telegram thread is separate from Kerniq chats.",
            capabilities=["ui"],
        )
        
        # Plugin state
        self._context: Optional[PluginContext] = None
        self._storage: Optional[TelegramStorage] = None
        self._bot_manager: Optional[TelegramBotManager] = None
        self._tasks: Dict[int, asyncio.Task] = {}
        self._cancel: Set[int] = set()
        self._send_lock = asyncio.Lock()
        self._last_send = 0.0
        self._pending_token = ""
        
        # Settings cache
        self._cfg_api_url: str = _DEFAULT_API_URL
        self._cfg_max_file_size: int = _STANDARD_FILE_SIZE_LIMIT
        self._cfg_auto_archive: bool = True
        self._cfg_webui_sync: bool = False

    @property
    def manifest(self) -> PluginManifest:
        return self._manifest

    def settings_schema(self) -> Optional[SettingsSchema]:
        return _settings_schema()

    def apply_settings(self, values: Dict[str, Any]) -> None:
        if not values:
            return
        self._cfg_api_url = str(values.get("api_url") or self._cfg_api_url or _DEFAULT_API_URL)
        try:
            self._cfg_max_file_size = int(values.get("max_file_size", 50)) * 1_000_000
        except (TypeError, ValueError):
            self._cfg_max_file_size = _STANDARD_FILE_SIZE_LIMIT
        self._cfg_auto_archive = bool(values.get("auto_archive_delivered_files", True))
        self._cfg_webui_sync = bool(values.get("enable_webui_sync", False))
        token = values.get("bot_token")
        if isinstance(token, str) and token.strip():
            self._pending_token = token.strip()
            if self._storage is not None:
                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(self._storage.secrets.set_token(self._pending_token))
                except RuntimeError:
                    self._storage.secrets.write_token(self._pending_token)

    def system_note(self, mode: str) -> str:
        """Short reminder that this thread is not a Kerniq chat."""
        return (
            "You are talking to the user in Telegram, not in the Kerniq chat list. "
            "This Telegram thread is separate and can be cleared without touching other chats. "
            "Reply in plain text and keep the answer short."
        )

    def filter_model_tools(self, specs, mode: str, tools=None):
        """Do NOT expose Telegram commands or file delivery as model-visible tools."""
        # Keep all tools as-is — we do not add any Telegram-specific tools.
        return list(specs) if specs else []

    async def initialize(self, context: PluginContext) -> bool:
        """Initialize the Telegram plugin."""
        self._context = context
        
        try:
            state_dir = getattr(getattr(context.config, "storage", None), "state_dir", None)
            if not state_dir:
                # The context may carry no config (tests, embedded use):
                # resolve the state dir from the provider instead of failing.
                try:
                    from Kerniq.settings.loader import SettingsProvider

                    state_dir = SettingsProvider().config.storage.state_dir
                except Exception:
                    state_dir = None
            if not state_dir:
                logger.warning("Telegram plugin: no state_dir available; using ./state")
                state_dir = Path("state")
            
            state_path = Path(state_dir)
            self._storage = TelegramStorage(state_path)
            if self._pending_token:
                await self._storage.secrets.set_token(self._pending_token)
                self._pending_token = ""
            token = await self._storage.secrets.get_token()
            if not token:
                try:
                    from Kerniq.settings.component_store import ComponentSettingsStore

                    loaded = ComponentSettingsStore(state_path).load(
                        "plugin", "telegram_integration", self.settings_schema()
                    )
                    found = str((loaded or {}).get("bot_token") or "").strip()
                    if found:
                        await self._storage.secrets.set_token(found)
                        token = found
                except Exception:
                    logger.info("Telegram token was not in plugin settings.")
            if not AIOPKG_AVAILABLE:
                logger.warning("aiogram is not installed. The Telegram plugin stays loaded, but the bot is off.")
                note_live(self.manifest.plugin_id, self)
                return True
            if not token:
                logger.info("Telegram plugin initialized without a bot token.")
                note_live(self.manifest.plugin_id, self)
                return True
            
            # Initialize bot manager
            max_size = self._cfg_max_file_size if self._cfg_max_file_size > 0 else _STANDARD_FILE_SIZE_LIMIT
            self._bot_manager = TelegramBotManager(
                token=token,
                api_url=self._cfg_api_url or _DEFAULT_API_URL,
                max_file_size=max_size,
            )
            
            # Set up message handler
            await self._setup_message_handler()
            
            # Start polling
            try:
                await self._bot_manager.start_polling()
                logger.info("Telegram bot started successfully")
            except Exception as exc:
                logger.error("Failed to start Telegram bot: %s", exc)
                note_live(self.manifest.plugin_id, self)
                return True
            
            note_live(self.manifest.plugin_id, self)
            return True
            
        except Exception as exc:
            logger.error("Telegram plugin initialization failed: %s", exc, exc_info=True)
            return False

    async def _setup_message_handler(self):
        """Set up the message handler callback."""
        if not self._bot_manager or not self._storage:
            return
        
        bot_mgr = self._bot_manager
        
        async def on_message(bot, update, storage, tg_user_id, attachments_dir):
            try:
                await self._handle_telegram_update(bot, update)
            except Exception as exc:
                logger.error("Error handling Telegram update: %s", exc, exc_info=True)
        
        bot_mgr.on_message_callback = on_message


    def _state_path(self) -> Path:
        state_dir = None
        if self._context is not None:
            state_dir = getattr(getattr(self._context.config, "storage", None), "state_dir", None)
        if not state_dir:
            try:
                from Kerniq.settings.loader import SettingsProvider

                state_dir = SettingsProvider().config.storage.state_dir
            except Exception:
                state_dir = Path("state")
        return Path(state_dir)

    async def _send(self, bot, chat_id, text: str, edit=None):
        """One plain-text Telegram call, paced so the API is not flooded."""
        plain = (text or "").strip() or "(empty reply)"
        if len(plain) > 4000:
            plain = plain[:3990] + "…"
        async with self._send_lock:
            wait = 1.1 - (time.monotonic() - self._last_send)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                if edit:
                    await bot.edit_message_text(text=plain, chat_id=chat_id, message_id=edit)
                    self._last_send = time.monotonic()
                    return edit
            except Exception:
                logger.info("Telegram status message was not edited. Sending a new one.")
            message = await bot.send_message(chat_id, plain)
            self._last_send = time.monotonic()
            return getattr(message, "message_id", None)

    async def _handle_telegram_update(self, bot, update):
        """Process one Telegram message in the Telegram thread, not a Kerniq chat."""
        from aiogram.types import Message

        if not isinstance(update, Message) or update.from_user is None:
            return
        chat_id = update.chat.id
        tg_user_id = update.from_user.id
        text = (update.text or update.caption or "").strip()
        account = await self._storage.accounts.get_account(tg_user_id)
        if text.startswith("/start"):
            if account:
                await self._send(bot, chat_id, "This Telegram chat is separate from Kerniq chats. /delete clears only this thread. /stop cancels the current reply.")
            else:
                await self._send(bot, chat_id, "Pair this chat first.\n1. Open Kerniq settings, Telegram.\n2. Generate a pairing token.\n3. Send /pair and the token.")
            return
        if text.startswith("/pair"):
            token_text = text[5:].strip()
            valid = await self._storage.pairing.validate_and_consume(token_text) if token_text else False
            if valid:
                await self._storage.accounts.register_account(
                    tg_user_id=tg_user_id,
                    kerniq_user_id="local",
                    display_name=update.from_user.full_name or "",
                )
                await self._send(bot, chat_id, "Paired. Messages stay in this Telegram thread.")
            else:
                await self._send(bot, chat_id, "That pairing token is missing, used, or expired.")
            return
        if not account:
            await self._send(bot, chat_id, "Pair this chat first with /pair and a token from Kerniq settings.")
            return
        if text.startswith("/"):
            await self._handle_command(bot, chat_id, tg_user_id, text)
            return
        if not text:
            await self._send(bot, chat_id, "Send a text message. This thread does not use the Kerniq chat list.")
            return
        await self._forward_to_kerniq(bot, chat_id, tg_user_id, text)

    async def _handle_command(self, bot, chat_id, tg_user_id, command_text):
        cmd = (command_text.split(None, 1)[0] if command_text else "").lower()
        if cmd == "/delete":
            await self._cmd_delete(bot, chat_id, tg_user_id)
        elif cmd == "/stop":
            await self._cmd_stop(bot, chat_id, tg_user_id)
        elif cmd == "/status":
            await self._cmd_status(bot, chat_id)
        elif cmd == "/config":
            await self._cmd_config(bot, chat_id)
        else:
            await self._send(bot, chat_id, "Unknown command. Use /delete, /stop, /status or /config.")

    async def _cmd_delete(self, bot, chat_id, tg_user_id):
        task = self._tasks.get(tg_user_id)
        if task is not None and not task.done():
            await self._send(bot, chat_id, "A reply is still running. Use /stop first.")
            return
        await self._storage.threads.clear(tg_user_id)
        await self._send(bot, chat_id, "This Telegram thread was cleared. Kerniq chats were not touched.")

    async def _cmd_stop(self, bot, chat_id, tg_user_id):
        task = self._tasks.get(tg_user_id)
        if task is None or task.done():
            await self._send(bot, chat_id, "Nothing is running.")
            return
        self._cancel.add(tg_user_id)
        task.cancel()
        self._tasks.pop(tg_user_id, None)
        await self._send(bot, chat_id, "Stopped. The reply will not be sent.")

    async def _cmd_status(self, bot, chat_id):
        running = any(task is not None and not task.done() for task in self._tasks.values())
        lines = ["Kerniq is available.", "A Telegram reply is running." if running else "No Telegram reply is running."]
        try:
            from Kerniq.settings.ui_store import UiSettingsStore

            ui = UiSettingsStore(self._state_path()).load()
            lines.append("Provider: " + str(getattr(ui.api, "provider", "") or "not set"))
            lines.append("Model: " + str(getattr(ui.api, "model", "") or "not set"))
        except Exception as exc:
            logger.warning("Could not read settings for /status: %s", exc)
        await self._send(bot, chat_id, "\n".join(lines))

    async def _cmd_config(self, bot, chat_id):
        lines = ["Telegram uses its own short thread. It is not a Kerniq chat."]
        try:
            from Kerniq.settings.ui_store import UiSettingsStore

            ui = UiSettingsStore(self._state_path()).load()
            lines.append("Provider: " + str(getattr(ui.api, "provider", "") or "not set"))
            lines.append("Model: " + str(getattr(ui.api, "model", "") or "not set"))
            lines.append("API URL: " + (self._cfg_api_url or _DEFAULT_API_URL))
        except Exception as exc:
            logger.warning("Could not read settings for /config: %s", exc)
        await self._send(bot, chat_id, "\n".join(lines))

    async def _forward_to_kerniq(self, bot, chat_id, tg_user_id, text):
        current = self._tasks.get(tg_user_id)
        if current is not None and not current.done():
            await self._send(bot, chat_id, "A reply is already running. Use /stop to cancel it.")
            return
        prior = await self._storage.threads.history(tg_user_id)
        await self._storage.threads.append(tg_user_id, "user", text)
        self._cancel.discard(tg_user_id)

        async def _turn():
            status_id = None
            try:
                status_id = await self._send(bot, chat_id, "Kerniq is working…")
                answer = await self._run_model(text, prior)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.error("Telegram turn failed: %s", exc, exc_info=True)
                answer = "The model could not answer: " + str(exc)
            if tg_user_id in self._cancel:
                self._cancel.discard(tg_user_id)
                return
            await self._storage.threads.append(tg_user_id, "assistant", answer)
            try:
                await self._send(bot, chat_id, answer, edit=status_id)
            except Exception as exc:
                logger.error("Telegram reply was not sent: %s", exc)
            finally:
                self._tasks.pop(tg_user_id, None)

        self._tasks[tg_user_id] = asyncio.create_task(_turn())

    async def _run_model(self, text: str, history: list) -> str:
        from Kerniq.assembly import build_tool_registry
        from Kerniq.core.agent import Agent
        from Kerniq.core.runtime_flow import apply_runtime, system_prompt_from_settings
        from Kerniq.devtools.paths import anchored_dir
        from Kerniq.interfaces.models import Message, MessageRole
        from Kerniq.models.factory import build_provider
        from Kerniq.settings.loader import SettingsProvider
        from Kerniq.settings.ui_store import UiSettingsStore

        state_dir = self._state_path()
        config = SettingsProvider().config
        ui = UiSettingsStore(state_dir).load()
        raw = Path(str(getattr(ui.agent, "workspace", "") or "./workspace"))
        workspace = raw.expanduser().resolve() if raw.is_absolute() else anchored_dir(raw)
        workspace.mkdir(parents=True, exist_ok=True)
        ceiling = getattr(ui.chat, "auto_approve_up_to", None) or "low"
        freedom = bool(getattr(ui.agent, "host_freedom", False)) and not bool(
            getattr(getattr(config, "server", None), "enabled", False)
        )
        registry, _policy = build_tool_registry(
            workspace,
            config=config,
            state_dir=state_dir,
            auto_approve_up_to=ceiling,
            host_freedom=freedom,
        )
        provider = build_provider(
            str(getattr(ui.api, "provider", "") or "lm_studio"),
            api=ui.api,
            config=config,
        )
        agent = Agent(provider, registry)
        apply_runtime(agent.orchestrator, ui)
        names = [tool.name for tool in registry.list_tools()]
        base = system_prompt_from_settings(ui, names) or ""
        prompt = (base + "\n\n" + self.system_note("act")).strip()
        messages = []
        for turn in history:
            role = MessageRole.USER if turn.get("role") == "user" else MessageRole.ASSISTANT
            messages.append(Message(role=role, content=str(turn.get("text") or "")))
        answer = await agent.run(
            text,
            workspace=str(workspace),
            system_prompt=prompt or None,
            history=messages,
            agent_mode="act",
            plan_gate=False,
        )
        return str(answer or "").strip()


    async def shutdown(self) -> None:
        """Shutdown the Telegram plugin."""
        if self._bot_manager:
            try:
                await self._bot_manager.stop_polling()
            except Exception as exc:
                logger.error("Error during bot shutdown: %s", exc)
        
        drop_live(self.manifest.plugin_id)
        logger.info("Telegram plugin shut down")

    def extension_slots(self) -> list:
        return ["settings"]

    def contributions(self) -> list:
        return [{
            "host": "plugin_web_ui",
            "slot": "settings",
            "id": "telegram_settings",
            "label": "Telegram Integration",
            "icon": "message",
        }]
