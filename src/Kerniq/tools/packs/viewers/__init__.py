"""Per-chat MCP import. Plugin tools are already in the main list."""

from __future__ import annotations
from pathlib import Path
from typing import Any, Sequence

from ...pack import ToolPack, pack_resources_dir
from ....interfaces.tools import Tool
from .tools import BackgroundJobsTool, ImportMcpTools, UpdateMcps, ViewMcps, ViewPluginTools

class Pack(ToolPack):
    @property
    def pack_id(self) -> str:
        return "viewers"

    @property
    def name(self) -> str:
        return "Tool Viewers"

    @property
    def description(self) -> str:
        return "List MCP servers and import one server's tools into the current chat."

    @property
    def category(self) -> str:
        return "viewers"

    @property
    def include_in_plan(self) -> bool:
        return True

    def resources_dir(self):
        return pack_resources_dir(__file__)

    def create_tools(self, workspace: str, **kwargs: Any) -> Sequence[Tool]:
        # Register viewer tools always
        return [
            ViewPluginTools(),
            ViewMcps(),
            ImportMcpTools(),
            UpdateMcps(),
            BackgroundJobsTool(),
        ]
