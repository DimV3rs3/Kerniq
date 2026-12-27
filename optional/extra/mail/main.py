"""Mailboxes the user signs in to, and the buttons on the plugin page."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from Kerniq.interfaces.settings_schema import SettingField, SettingType, SettingsSchema
from Kerniq.plugins.base import Plugin
from Kerniq.plugins.manifest import PluginManifest


def engine():
    path = Path(__file__).resolve().parent / "engine.py"
    name = "kerniq_mail_engine"
    cached = sys.modules.get(name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("mail engine is missing")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class PluginImpl(Plugin):
    def __init__(self) -> None:
        self._manifest = PluginManifest(
            plugin_id="plugin_mail",
            name="Mail",
            version="1.0.3",
            api_version="1.0",
            manifest_version="1.0",
            entry_point="main.PluginImpl",
            description="Read, send, forward, move, and delete mail. Several mailboxes can be signed in.",
            capabilities=["tools"],
            author="Kerniq",
            license="MIT",
        )
        self._context = None

    @property
    def manifest(self) -> PluginManifest:
        return self._manifest

    def _load_default_settings(self):
        """Load default_list_limit and default_date_range_days from saved settings."""
        import os as _os

        default_limit = 20
        default_date_range_days = 7
        try:
            state_dir = None
            if self._context and hasattr(self._context, "config"):
                storage = getattr(getattr(self._context.config, "storage", None), "state_dir", None)
                if storage and _os.path.isdir(storage):
                    state_dir = storage
            else:
                from Kerniq.settings.loader import SettingsProvider
                sp = SettingsProvider()
                storage = getattr(getattr(sp.config, "storage", None), "state_dir", None)
                if storage and _os.path.isdir(storage):
                    state_dir = storage

            if state_dir:
                from Kerniq.settings.component_store import ComponentSettingsStore
                values = ComponentSettingsStore(state_dir).load("plugin", "plugin_mail")
                default_limit = int(values.get("default_list_limit") or 20)
                default_date_range_days = int(values.get("default_date_range_days") or 7)
        except Exception:
            pass
        return default_limit, default_date_range_days

    def settings_schema(self):
        mail = engine()
        try:
            saved = mail.mailbox_options()
        except Exception:
            saved = [{"value": "", "label": "No mailboxes yet."}]
        providers = [
            {"value": key, "label": spec.get("label") or key}
            for key, spec in mail.PRESETS.items()
        ]
        # Load defaults from saved settings if available
        default_limit, default_date_range_days = self._load_default_settings()

        return SettingsSchema(
            component_id="plugin_mail",
            component_type="plugin",
            title="Mail",
            fields=[
                SettingField(
                    key="provider",
                    label="Provider",
                    type=SettingType.SELECT,
                    default="gmail",
                    options=providers,
                    description="Gmail, iCloud, Yahoo, Yandex, and Mail.ru need an app password. If that password is rejected, the page that explains how to create it is opened. Other uses the servers you type.",
                    group="sign_in",
                ),
                SettingField(
                    key="email",
                    label="Address",
                    type=SettingType.STRING,
                    default="",
                    description="The mailbox address, for example ada@gmail.com.",
                    group="sign_in",
                ),
                SettingField(
                    key="username",
                    label="Username",
                    type=SettingType.STRING,
                    default="",
                    description="Leave empty when the username is the address.",
                    group="sign_in",
                ),
                SettingField(
                    key="password",
                    label="Password",
                    type=SettingType.STRING,
                    default="",
                    description="App password, or the password this server expects. It is encrypted on this computer and removed from the form after saving.",
                    group="sign_in",
                ),
                SettingField(
                    key="imap_host",
                    label="IMAP host",
                    type=SettingType.STRING,
                    default="",
                    description="Leave empty to use the provider's server.",
                    group="server",
                ),
                SettingField(
                    key="imap_port",
                    label="IMAP port",
                    type=SettingType.INT,
                    default=993,
                    minimum=1,
                    maximum=65535,
                    description="993 for SSL. 143 if you choose STARTTLS.",
                    group="server",
                ),
                SettingField(
                    key="imap_mode",
                    label="IMAP security",
                    type=SettingType.SELECT,
                    default="ssl",
                    options=[{"value": "ssl", "label": "SSL"}, {"value": "starttls", "label": "STARTTLS"}],
                    group="server",
                ),
                SettingField(
                    key="smtp_host",
                    label="SMTP host",
                    type=SettingType.STRING,
                    default="",
                    description="Leave empty to use the provider's server.",
                    group="server",
                ),
                SettingField(
                    key="smtp_port",
                    label="SMTP port",
                    type=SettingType.INT,
                    default=587,
                    minimum=1,
                    maximum=65535,
                    description="587 for STARTTLS. 465 for SSL.",
                    group="server",
                ),
                SettingField(
                    key="smtp_mode",
                    label="SMTP security",
                    type=SettingType.SELECT,
                    default="starttls",
                    options=[{"value": "starttls", "label": "STARTTLS"}, {"value": "ssl", "label": "SSL"}],
                    group="server",
                ),
                SettingField(
                    key="remove_account",
                    label="Saved mailboxes",
                    type=SettingType.SELECT,
                    default="",
                    options=saved,
                    description="Saved on this computer. The address stays visible here. Choose one and use Remove mailbox to forget it.",
                    group="saved",
                ),
                # --- Default values for tools (configurable in UI) ---
                SettingField(
                    key="default_list_limit",
                    label="Default list limit (mail_list)",
                    type=SettingType.INT,
                    default=default_limit,
                    minimum=1,
                    maximum=500,
                    description=(
                        "How many messages the mail_list tool returns by default. "
                        f"Current value: {default_limit}. The model can override this per call."
                    ),
                    group="defaults",
                ),
                SettingField(
                    key="default_date_range_days",
                    label="Default date range (mail_list / mail_search)",
                    type=SettingType.INT,
                    default=default_date_range_days,
                    minimum=1,
                    maximum=3650,  # ~10 years
                    description=(
                        "How many days back to scan when no explicit date_range is given. "
                        f"Current value: {default_date_range_days} day(s) = last week by default. "
                        "Set null/omit in tool calls for no limit."
                    ),
                    group="defaults",
                ),
            ],
        )

    def actions(self) -> list:
        return [
            {"id": "save_mailbox", "label": "Save mailbox", "description": "Sign in and keep this mailbox."},
            {"id": "test_login", "label": "Check login", "description": "Try the password without saving a new mailbox."},
            {"id": "remove_mailbox", "label": "Remove mailbox", "description": "Forget the mailbox chosen in the list."},
        ]

    async def run_action(self, action_id: str, tool_context) -> dict:
        mail = engine()
        state = None
        try:
            state = Path(self._context.config.storage.state_dir)
        except Exception:
            state = mail.state_dir()
        from Kerniq.settings.component_store import ComponentSettingsStore

        values = ComponentSettingsStore(state).load("plugin", "plugin_mail", self.settings_schema())
        posted = tool_context.get("values") if isinstance(tool_context, dict) else None
        if isinstance(posted, dict):
            for key, value in posted.items():
                if "password" in str(key).lower() and not str(value or ""):
                    continue
                values[key] = value
        if action_id == "save_mailbox":
            return mail.save_mailbox(values, state)
        if action_id == "test_login":
            return mail.test_login(values, state)
        if action_id == "remove_mailbox":
            return mail.remove_mailbox(str(values.get("remove_account") or ""), state)
        raise ValueError(f"Plugin has no action {action_id}")

    async def initialize(self, context) -> bool:
        self._context = context
        return True

    async def shutdown(self) -> None:
        return None
