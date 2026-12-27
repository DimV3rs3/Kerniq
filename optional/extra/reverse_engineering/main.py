"""Reverse Engineering Toolkit plugin for Kerniq.

Provides binary identification, metadata extraction, disassembly,
decompilation, string analysis, import/export tables, section inspection,
cross-reference analysis, and call graph generation.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from Kerniq.interfaces.settings_schema import SettingField, SettingType, SettingsSchema
from Kerniq.plugins.base import Plugin
from Kerniq.plugins.manifest import PluginManifest

logger = logging.getLogger(__name__)


class PluginImpl(Plugin):
    """Main plugin entry point for the reverse engineering toolkit."""

    def __init__(self) -> None:
        self._manifest = PluginManifest(
            plugin_id="reverse_engineering",
            name="Reverse Engineering Toolkit",
            version="0.1.2",
            api_version="1.0",
            manifest_version="1.0",
            entry_point="main.PluginImpl",
            description=(
                "Comprehensive reverse engineering toolkit for analyzing executable files, "
                "binary formats, libraries, firmware, and compiled artifacts."
            ),
            capabilities=["tools"],
            author="Kerniq",
            license="MIT",
            permissions=["filesystem", "process"],
        )
        self._context = None

    @property
    def manifest(self) -> PluginManifest:
        return self._manifest

    def settings_schema(self) -> Optional[SettingsSchema]:
        """Plugin configuration schema."""
        return SettingsSchema(
            component_id="reverse_engineering",
            component_type="plugin",
            title="Reverse Engineering Toolkit",
            fields=[
                SettingField(
                    key="ghidra_path",
                    label="Ghidra installation path",
                    type=SettingType.STRING,
                    default="",
                    group="engines",
                    description=(
                        "Path to the Ghidra installation directory. Required for advanced static analysis, "
                        "decompilation, and cross-reference extraction."
                    ),
                ),
                SettingField(
                    key="radare2_path",
                    label="Radare2 / rizin path",
                    type=SettingType.STRING,
                    default="",
                    group="engines",
                    description=(
                        "Path to the radare2 or rizin executable. Used for disassembly and analysis."
                    ),
                ),
                SettingField(
                    key="yara_path",
                    label="YARA path",
                    type=SettingType.STRING,
                    default="",
                    group="engines",
                    description=(
                        "Path to the YARA executable. Used for pattern matching in binary files."
                    ),
                ),
                SettingField(
                    key="max_string_length",
                    label="Maximum string extraction length (bytes)",
                    type=SettingType.INT,
                    default=10485760,
                    minimum=1024,
                    maximum=104857600,
                    group="limits",
                    description=(
                        "Maximum number of bytes to scan for strings. Default 10 MB."
                    ),
                ),
                SettingField(
                    key="max_disassembly_instructions",
                    label="Maximum disassembly output (instructions)",
                    type=SettingType.INT,
                    default=500,
                    minimum=1,
                    maximum=10000,
                    group="limits",
                    description=(
                        "Maximum number of instructions to return in a single disassembly call."
                    ),
                ),
                SettingField(
                    key="cache_analysis_results",
                    label="Cache analysis results by SHA-256",
                    type=SettingType.BOOL,
                    default=True,
                    group="storage",
                    description=(
                        "Store analysis metadata in the workspace state directory. "
                        "Subsequent analyses of the same file will use cached data."
                    ),
                ),
            ],
        )

    def apply_settings(self, values: Dict[str, Any]) -> None:
        """Apply plugin settings from configuration."""
        if not values:
            return
        for key in ("ghidra_path", "radare2_path", "yara_path"):
            if key in values and isinstance(values[key], str):
                setattr(self, f"_{key}", values[key])

    async def initialize(self, context) -> bool:
        """Initialize the reverse engineering plugin."""
        self._context = context
        logger.info("Reverse Engineering Toolkit initialized")
        return True

    async def shutdown(self) -> None:
        """Shutdown the plugin and release resources."""
        self._context = None
        logger.info("Reverse Engineering Toolkit shut down")
