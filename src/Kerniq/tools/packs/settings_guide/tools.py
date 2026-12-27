"""Where a setting is, and the link that opens it. In the main tool list."""

from __future__ import annotations

from typing import Any, Dict

from ....interfaces.settings_schema import SettingField, SettingType, SettingsSchema
from ....interfaces.tools import Tool, ToolResult


class FindSettingsTool(Tool):
    def __init__(self) -> None:
        self._include_in_plan = True
        self.cfg_auto_accept = True

    @property
    def tool_id(self) -> str:
        return "find_settings"

    @property
    def name(self) -> str:
        return "find_settings"

    @property
    def description(self) -> str:
        return (
            "Find a Kerniq setting. This tool is in the main tool list. "
            "Pass query with words from what they asked (temperature, workspace, language, plugin). "
            "The result lists [[setting:tab:id|Label]] tokens. "
            "Copy the useful tokens into the reply unchanged. "
            "The chat opens that settings tab and highlights the control. "
            "Do not invent tabs or ids."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Words from the user's question. Empty lists the closest page of settings.",
                },
            },
        }

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def category(self) -> str:
        return "other"

    @property
    def display_phrase(self) -> str:
        return "settings"

    def settings_schema(self):
        return SettingsSchema(
            component_id=self.tool_id,
            component_type="tool",
            title=self.name,
            fields=[
                SettingField(
                    key="enabled",
                    label="Enabled",
                    type=SettingType.BOOL,
                    default=True,
                    description="The model can look up settings from the main tool list.",
                ),
            ],
        )

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        from Kerniq.settings.catalog import search_settings

        query = ""
        if isinstance(arguments, dict):
            query = str(arguments.get("query") or "")
        found = search_settings(query)
        return ToolResult(
            tool_call_id=getattr(context, "last_tool_call_id", "unknown"),
            tool_id=self.tool_id,
            status="success",
            success=True,
            output=found["matches"],
            human_readable=found["text"],
        )
