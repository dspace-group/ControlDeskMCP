"""MCP tool that enables ControlDesk toolsets during a session.

Listed only while the client receives tool-list changes (an open
``subscriptions/listen`` stream, protocol 2026-07-28); see
``controldesk_mcp.server.server.MCPServer``. Other clients choose toolsets with
``CONTROLDESK_TOOLSETS``.

Layer: MCP Tool. No COM calls: it changes only which tools this server lists.
"""

from __future__ import annotations

from mcp.server.mcpserver import Context

from controldesk_mcp.config.toolsets import format_toolsets
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.models.toolsets import ToolsetEnableInput, ToolsetEnableResult
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory


@mcp.tool(
    name="controldesk_toolset_enable",  # = server.TOOLSET_ENABLE_TOOL; a literal for validate_mcp_tools.py
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Adds the tools and prompts of a licensed ControlDesk module to this session. "
        "Use it when the user needs calibration ('ecu', ECU Interface Module), bus logging, monitoring or replay "
        "('bus', Bus Navigator), or ECU diagnostics ('diagnostics', ECU Diagnostics Module) and has that licence. "
        "Changes only which tools and prompts this server lists; it does not touch ControlDesk."
    ),
    # Read-only towards ControlDesk; it changes only this server's tool list.
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(ToolDomain.APPLICATION, ToolGroup.CONFIGURATION),
)
async def toolset_enable(params: ToolsetEnableInput, ctx: Context) -> ToolsetEnableResult:
    added = mcp.enable_toolsets(params.toolsets)
    if added:
        await ctx.notify_tools_changed()
        await ctx.notify_prompts_changed()
    return ToolsetEnableResult(enabled_toolsets=format_toolsets(mcp.toolsets).split(","), added_tools=added)
