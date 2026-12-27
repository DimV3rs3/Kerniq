"""Parser Manager plugin tools — v2.0."""

import importlib.util
import json
import os
import sys
from pathlib import Path

try:
    from Kerniq.interfaces.tools import Tool, ToolResult
except ImportError:
    # Fallback for standalone testing
    class Tool:
        tool_id = ""
        name = ""
        description = ""
        input_schema = {}
        async def execute(self, arguments, context):
            raise NotImplementedError
    class ToolResult:
        def __init__(self, tool_call_id="", tool_id="", status="", success=False,
                     output=None, error=None, human_readable=""):
            self.tool_call_id = tool_call_id
            self.tool_id = tool_id
            self.status = status
            self.success = success
            self.output = output
            self.error = error
            self.human_readable = human_readable

# Load core classes from parser_manager.main
_plugin_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_main_path = os.path.join(_plugin_dir, "main.py")
_pm_spec = importlib.util.spec_from_file_location("parser_manager_main", _main_path)
_pm_mod = importlib.util.module_from_spec(_pm_spec)
sys.modules["parser_manager_main"] = _pm_mod
_pm_spec.loader.exec_module(_pm_mod)

ParserConfig = _pm_mod.ParserConfig
TaskStatus = _pm_mod.TaskStatus


def create_tools(plugin) -> list:
    """Create tools for the plugin."""
    return [
        RegisterParserTool(plugin),
        RemoveParserTool(plugin),
        StartTaskTool(plugin),
        CancelTaskTool(plugin),
        ListTasksTool(plugin),
        GetTaskStatusTool(plugin),
        ListParsersTool(plugin),
        ListBuiltinParsersTool(plugin),
        ScheduleTaskTool(plugin),
        GetTaskResultTool(plugin),
    ]


# --------------------------------------------------------------------------- #
#  Tool: register_parser
# --------------------------------------------------------------------------- #

class RegisterParserTool(Tool):
    """Register a new parser."""

    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "parser_register"

    @property
    def name(self) -> str:
        return "register_parser"

    @property
    def description(self) -> str:
        return ("Register a new parser for later use. "
                "Use one of the built-in parsers: web_crawler, html_parser, "
                "data_extractor, scheduled_crawler, proxy_crawler. "
                "Or register a custom parser with your own ID.")

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "parser_id": {"type": "string", "description": "Unique parser identifier"},
                "name": {"type": "string", "description": "Display name of the parser"},
                "description": {"type": "string", "description": "Description of parser functionality"},
                "params": {"type": "object", "description": "Default parameters"},
                "max_pages": {"type": "integer", "description": "Maximum pages to crawl"},
                "delay": {"type": "number", "description": "Delay between requests (seconds)"},
                "use_proxy": {"type": "boolean", "description": "Use proxy for requests"},
                "proxy_url": {"type": "string", "description": "Proxy URL (e.g., http://user:pass@host:port)"},
            },
            "required": ["parser_id", "name"]
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            manager = self._plugin._manager
            if not manager:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Plugin not initialized"
                )

            parser_id = arguments.get("parser_id")
            name = arguments.get("name", parser_id)
            description = arguments.get("description", "")
            params = arguments.get("params", {})

            config = ParserConfig(
                parser_id=parser_id,
                name=name,
                description=description,
                params=params,
                max_pages=arguments.get("max_pages", 10),
                delay_between_requests=arguments.get("delay", 1.0),
                use_proxy=arguments.get("use_proxy", False),
                proxy_url=arguments.get("proxy_url"),
            )

            manager.register_parser(config)

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="success", success=True,
                output={"parser_id": parser_id, "registered": True},
                human_readable=f"Parser '{name}' registered successfully"
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="error", success=False,
                error=str(e),
                human_readable=f"Failed to register parser: {str(e)}"
            )


# --------------------------------------------------------------------------- #
#  Tool: remove_parser
# --------------------------------------------------------------------------- #

class RemoveParserTool(Tool):
    """Remove a registered parser."""

    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "parser_remove_parser"

    @property
    def name(self) -> str:
        return "remove_parser"

    @property
    def description(self) -> str:
        return "Remove a registered parser by ID"

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "parser_id": {"type": "string", "description": "Parser ID to remove"}
            },
            "required": ["parser_id"]
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            manager = self._plugin._manager
            if not manager:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Plugin not initialized"
                )

            parser_id = arguments.get("parser_id")
            success = manager.remove_parser(parser_id)

            if success:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="success", success=True,
                    output={"removed": True, "parser_id": parser_id},
                    human_readable=f"Parser '{parser_id}' removed successfully"
                )
            else:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error=f"Parser {parser_id} not found",
                    human_readable=f"Parser '{parser_id}' not found"
                )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="error", success=False,
                error=str(e),
                human_readable=f"Failed to remove parser: {str(e)}"
            )


# --------------------------------------------------------------------------- #
#  Tool: start_parsing_task
# --------------------------------------------------------------------------- #

class StartTaskTool(Tool):
    """Start a parsing task."""

    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "parser_start_task"

    @property
    def name(self) -> str:
        return "start_parsing_task"

    @property
    def description(self) -> str:
        return ("Start a parsing task for a registered parser. "
                "Built-in parsers: web_crawler (site crawler), "
                "html_parser (single page), data_extractor (regex patterns), "
                "scheduled_crawler (change detection), "
                "proxy_crawler (crawl via proxy).")

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "parser_id": {"type": "string", "description": "Parser ID (built-in or registered)"},
                "params": {"type": "object", "description": "Launch parameters"}
            },
            "required": ["parser_id"]
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            manager = self._plugin._manager
            if not manager:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Plugin not initialized"
                )

            parser_id = arguments.get("parser_id")
            params = arguments.get("params", {})

            task = await manager.start_task(parser_id, params)

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="success", success=True,
                output=task.to_dict(),
                human_readable=f"Parsing task #{task.task_id[:8]} started for parser '{parser_id}'"
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="error", success=False,
                error=str(e),
                human_readable=f"Failed to start task: {str(e)}"
            )


# --------------------------------------------------------------------------- #
#  Tool: cancel_parsing_task
# --------------------------------------------------------------------------- #

class CancelTaskTool(Tool):
    """Cancel a parsing task."""

    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "parser_cancel_task"

    @property
    def name(self) -> str:
        return "cancel_parsing_task"

    @property
    def description(self) -> str:
        return "Cancel a running parsing task"

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Task ID"}
            },
            "required": ["task_id"]
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            manager = self._plugin._manager
            if not manager:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Plugin not initialized"
                )

            task_id = arguments.get("task_id")
            success = await manager.cancel_task(task_id)

            if success:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="success", success=True,
                    output={"cancelled": True, "task_id": task_id},
                    human_readable=f"Task #{task_id[:8]} cancelled"
                )
            else:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Task not found or already completed",
                    human_readable=f"Task #{task_id[:8]} not found or already completed"
                )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="error", success=False,
                error=str(e),
                human_readable=f"Failed to cancel task: {str(e)}"
            )


# --------------------------------------------------------------------------- #
#  Tool: list_parsing_tasks
# --------------------------------------------------------------------------- #

class ListTasksTool(Tool):
    """List parsing tasks."""

    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "parser_list_tasks"

    @property
    def name(self) -> str:
        return "list_parsing_tasks"

    @property
    def description(self) -> str:
        return "List all parsing tasks with filtering by parser_id and status"

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "parser_id": {"type": "string", "description": "Filter by parser ID"},
                "status": {"type": "string", "enum": ["pending", "running", "completed", "failed", "cancelled"],
                          "description": "Filter by status"}
            }
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            storage = self._plugin._storage
            if not storage:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Plugin not initialized"
                )

            parser_id = arguments.get("parser_id")
            status_str = arguments.get("status")
            status = TaskStatus(status_str) if status_str else None

            tasks = storage.list_tasks(parser_id=parser_id, status=status)

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="success", success=True,
                output=[task.to_dict() for task in tasks],
                human_readable=f"Found {len(tasks)} task(s)"
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="error", success=False,
                error=str(e),
                human_readable=f"Failed to list tasks: {str(e)}"
            )


# --------------------------------------------------------------------------- #
#  Tool: get_parsing_task_status
# --------------------------------------------------------------------------- #

class GetTaskStatusTool(Tool):
    """Get task status."""

    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "parser_task_status"

    @property
    def name(self) -> str:
        return "get_parsing_task_status"

    @property
    def description(self) -> str:
        return "Get status of a specific parsing task"

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Task ID"}
            },
            "required": ["task_id"]
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            storage = self._plugin._storage
            if not storage:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Plugin not initialized"
                )

            task_id = arguments.get("task_id")
            task = storage.get_task(task_id)

            if not task:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Task not found",
                    human_readable=f"Task #{task_id[:8]} not found"
                )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="success", success=True,
                output=task.to_dict(),
                human_readable=f"Status of task #{task_id[:8]}: {task.status.value}"
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="error", success=False,
                error=str(e),
                human_readable=f"Failed to get task status: {str(e)}"
            )


# --------------------------------------------------------------------------- #
#  Tool: list_registered_parsers
# --------------------------------------------------------------------------- #

class ListParsersTool(Tool):
    """List registered parsers."""

    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "parser_list_parsers"

    @property
    def name(self) -> str:
        return "list_registered_parsers"

    @property
    def description(self) -> str:
        return "List all registered parsers (custom + built-in)"

    @property
    def input_schema(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            manager = self._plugin._manager
            if not manager:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Plugin not initialized"
                )

            parsers = manager.list_parsers()

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="success", success=True,
                output=[p.to_dict() for p in parsers],
                human_readable=f"Registered {len(parsers)} parser(s)"
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="error", success=False,
                error=str(e),
                human_readable=f"Failed to list parsers: {str(e)}"
            )


# --------------------------------------------------------------------------- #
#  Tool: list_builtin_parsers (NEW)
# --------------------------------------------------------------------------- #

class ListBuiltinParsersTool(Tool):
    """List built-in parsers."""

    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "parser_list_builtin"

    @property
    def name(self) -> str:
        return "list_builtin_parsers"

    @property
    def description(self) -> str:
        return ("List all built-in parsers available in the plugin. "
                "Built-in parsers work without any external configuration.")

    @property
    def input_schema(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            manager = self._plugin._manager
            if not manager:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Plugin not initialized"
                )

            builtin = manager.get_builtin_parsers()

            descriptions = {
                "web_crawler": "Site crawler: visits pages, extracts links and content",
                "html_parser": "Single page parser: extracts title, headings, links, images",
                "data_extractor": "Regex extractor: finds patterns in text/HTML",
                "scheduled_crawler": "Change detector: monitors URLs for content changes",
                "proxy_crawler": "Proxy crawler: crawls through proxy server",
            }

            result = []
            for pid in builtin:
                result.append({
                    "parser_id": pid,
                    "description": descriptions.get(pid, ""),
                    "requires_config": False,
                })

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="success", success=True,
                output=result,
                human_readable=f"Built-in parsers: {', '.join(builtin)}"
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="error", success=False,
                error=str(e),
                human_readable=f"Failed to list built-in parsers: {str(e)}"
            )


# --------------------------------------------------------------------------- #
#  Tool: schedule_parsing_task
# --------------------------------------------------------------------------- #

class ScheduleTaskTool(Tool):
    """Schedule periodic task."""

    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "parser_schedule_task"

    @property
    def name(self) -> str:
        return "schedule_parsing_task"

    @property
    def description(self) -> str:
        return ("Configure periodic task execution schedule. "
                "Cron format: 'minute hour day month weekday'. "
                "Examples: '0 * * * *' (every hour), '0 9 * * 1' (Mon 9am)")

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "parser_id": {"type": "string", "description": "Parser ID"},
                "cron_expression": {"type": "string", "description": "Cron expression (e.g., '0 * * * *')"}
            },
            "required": ["parser_id", "cron_expression"]
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            manager = self._plugin._manager
            if not manager:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Plugin not initialized"
                )

            parser_id = arguments.get("parser_id")
            cron_expression = arguments.get("cron_expression")

            config = manager.get_parser(parser_id)
            if not config:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error=f"Parser {parser_id} not found",
                    human_readable=f"Parser '{parser_id}' not found"
                )

            config.schedule = cron_expression

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="success", success=True,
                output={"scheduled": True, "parser_id": parser_id, "cron": cron_expression},
                human_readable=f"Parser '{parser_id}' scheduled: {cron_expression}"
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="error", success=False,
                error=str(e),
                human_readable=f"Failed to schedule task: {str(e)}"
            )


# --------------------------------------------------------------------------- #
#  Tool: get_task_result (NEW)
# --------------------------------------------------------------------------- #

class GetTaskResultTool(Tool):
    """Get task result data."""

    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self) -> str:
        return "parser_get_result"

    @property
    def name(self) -> str:
        return "get_parsing_task_result"

    @property
    def description(self) -> str:
        return ("Get the full result data of a completed parsing task. "
                "Returns the parsed data saved to the result file.")

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Task ID"}
            },
            "required": ["task_id"]
        }

    async def execute(self, arguments: dict, context) -> ToolResult:
        try:
            storage = self._plugin._storage
            if not storage:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Plugin not initialized"
                )

            task_id = arguments.get("task_id")
            task = storage.get_task(task_id)

            if not task:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error="Task not found",
                    human_readable=f"Task #{task_id[:8]} not found"
                )

            if task.status != TaskStatus.COMPLETED:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", "unknown"),
                    tool_id=self.tool_id,
                    status="error", success=False,
                    error=f"Task is not completed (status: {task.status.value})",
                    human_readable=f"Task #{task_id[:8]} status: {task.status.value} (not completed)"
                )

            # Read result file
            if task.result_path:
                result_file = Path(task.result_path)
                if result_file.exists():
                    result_data = json.loads(result_file.read_text(encoding="utf-8"))
                    # Truncate large results for display
                    display_data = result_data
                    if isinstance(result_data, dict) and "results" in result_data:
                        results = result_data["results"]
                        if isinstance(results, list) and len(results) > 5:
                            display_data = {**result_data, "results": results[:5],
                                          "results_truncated": True, "total_results": len(results)}
                    return ToolResult(
                        tool_call_id=arguments.get("tool_call_id", "unknown"),
                        tool_id=self.tool_id,
                        status="success", success=True,
                        output=display_data,
                        human_readable=f"Result of task #{task_id[:8]}: {task.parser_id} completed"
                    )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="success", success=True,
                output=task.result_data,
                human_readable=f"Result of task #{task_id[:8]} (in-memory)"
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", "unknown"),
                tool_id=self.tool_id,
                status="error", success=False,
                error=str(e),
                human_readable=f"Failed to get task result: {str(e)}"
            )
