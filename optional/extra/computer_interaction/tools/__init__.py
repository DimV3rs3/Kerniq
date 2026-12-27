"""CIE MCP tools factory (loaded by Kerniq's plugin manager)."""

from __future__ import annotations

from typing import List


def create_tools(plugin) -> List:
    from .get_state import GetAppsTool, GetAuditLogTool, GetDisplaysTool, GetStateTool
    from .capture import CaptureTool
    from .act import ActTool
    from .wait import WaitTool
    from .session_tools import SessionTool
    from .stop import ApproveTool, StopTool
    from .find_inspect import FindTool, InspectTool
    from .task_tool import TaskTool
    from .capabilities import GetCapabilitiesTool
    from .agent_tool import AgentTool
    from .ocr_vision import OcrTool, VisionTool
    from .video_tool import VideoTool
    from .adapter_tool import AdapterTool
    from .ui_events_tool import UiEventsTool
    from .usage import GetResourceUsageTool

    return [
        GetCapabilitiesTool(plugin),
        GetResourceUsageTool(plugin),
        AdapterTool(plugin),
        UiEventsTool(plugin),
        AgentTool(plugin),
        OcrTool(plugin),
        VisionTool(plugin),
        VideoTool(plugin),
        GetStateTool(plugin),
        GetAppsTool(plugin),
        GetDisplaysTool(plugin),
        GetAuditLogTool(plugin),
        CaptureTool(plugin),
        ActTool(plugin),
        WaitTool(plugin),
        SessionTool(plugin),
        StopTool(plugin),
        ApproveTool(plugin),
        FindTool(plugin),
        InspectTool(plugin),
        TaskTool(plugin),
    ]