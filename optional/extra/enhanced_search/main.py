"""Entry-point for the Enhanced Search plugin."""

from __future__ import annotations

import logging
import tomllib
from pathlib import Path
from typing import Any, Dict

from Kerniq.plugins.base import Plugin, PluginContext
from Kerniq.plugins.manifest import PluginManifest
from Kerniq.interfaces.settings_schema import SettingsSchema, SettingField, SettingType

logger = logging.getLogger(__name__)


def _load_manifest() -> PluginManifest:
    raw = tomllib.loads((Path(__file__).resolve().parent / "manifest.toml").read_text(encoding="utf-8"))
    raw.pop("tools", None)
    return PluginManifest(**raw)


class PluginImpl(Plugin):
    """Search that falls back to a visible browser window."""

    def __init__(self) -> None:
        self._context = None
        self._settings: Dict[str, Any] = {}
        self._manifest = _load_manifest()

    @property
    def manifest(self) -> PluginManifest:
        return self._manifest

    async def initialize(self, context: PluginContext) -> bool:
        self._context = context
        self._settings = dict(self.settings_schema().defaults())
        try:
            state_dir = getattr(getattr(context.config, "storage", None), "state_dir", None)
            if state_dir:
                from Kerniq.settings.component_store import ComponentSettingsStore

                saved = ComponentSettingsStore(state_dir).load("plugin", "enhanced_search", self.settings_schema())
                if saved:
                    self._settings.update(saved)
        except Exception:
            logger.info("enhanced search settings were not loaded")
        logger.info("EnhancedSearch plugin initialized")
        return True

    async def shutdown(self) -> None:
        logger.info("EnhancedSearch plugin shut down")

    def settings_schema(self) -> SettingsSchema:
        return SettingsSchema(
            component_id="enhanced_search",
            component_type="plugin",
            title="Enhanced Search",
            fields=[
                SettingField(
                    key="enable_searxng",
                    label="Enable SearXNG",
                    type=SettingType.BOOL,
                    default=True,
                ),
                SettingField(
                    key="enable_brave",
                    label="Enable Brave Search",
                    type=SettingType.BOOL,
                    default=True,
                ),
                SettingField(
                    key="enable_yandex",
                    label="Enable Yandex",
                    type=SettingType.BOOL,
                    default=True,
                ),
                SettingField(
                    key="default_max_results",
                    label="Default results count",
                    type=SettingType.INT,
                    default=10,
                    minimum=3,
                    maximum=50,
                ),
                SettingField(
                    key="request_timeout",
                    label="Request timeout (seconds)",
                    type=SettingType.FLOAT,
                    default=25.0,
                    minimum=1,
                    maximum=120,
                ),
                SettingField(
                    key="use_browser_window",
                    label="Open a visible browser window",
                    type=SettingType.BOOL,
                    default=True,
                    description="Wait, then read the page in a normal window. Headless mode is not used.",
                ),
                SettingField(
                    key="browser_delay",
                    label="Pause before reading (seconds)",
                    type=SettingType.FLOAT,
                    default=2.0,
                    minimum=0.4,
                    maximum=30,
                    description="Pause before the window opens and again before the page is read.",
                ),
                SettingField(
                    key="challenge_wait",
                    label="How long a browser check may stay on screen (seconds)",
                    type=SettingType.FLOAT,
                    default=40.0,
                    minimum=5,
                    maximum=180,
                    description="The window stays open so a person can pass the check. It closes when this wait ends.",
                ),
                SettingField(
                    key="rotate_user_agent",
                    label="Rotate User-Agent",
                    type=SettingType.BOOL,
                    default=True,
                    description="Each request uses a different User-Agent. This does not pass a browser check.",
                ),
                SettingField(
                    key="custom_user_agent",
                    label="Custom User-Agent (empty = auto)",
                    type=SettingType.STRING,
                    default="",
                ),
            ],
        )

    def apply_settings(self, values: Dict[str, Any]) -> None:
        if not values:
            return
        self._settings.update(values)
        logger.info("EnhancedSearch settings applied: %s", list(values.keys()))
