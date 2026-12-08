"""MCP tools for ControlDesk tool window (panel) management.

Tools implemented (domain: tool window management):

  MAIN (always loaded):
    tool_window_list   — Enumerate all tool windows with name, dock state, visibility
    tool_window_show   — Show (and activate) a named tool window
    tool_window_manage — Combined panel operations: close, get_state, set_dock_state

  Additional operations:
    GROUP: WINDOW_QUERY
      tool_window_query — Diagnostic queries: check_exists, get_geometry


COM entry point: app.MainWindow.Windows (IXaWindows collection)
Prerequisite: controldesk_app_start_or_attach must have been called; main window must be visible
              for panels to be rendered on screen.
Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations only.
All orchestration is delegated to controldesk_mcp.services.tool_window_service.
"""

from __future__ import annotations

from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.tool_window import (
    ToolWindowCheckExistsInput,
    ToolWindowCheckExistsResult,
    ToolWindowCloseInput,
    ToolWindowCloseResult,
    ToolWindowGetGeometryInput,
    ToolWindowGetGeometryResult,
    ToolWindowGetStateInput,
    ToolWindowGetStateResult,
    ToolWindowListInput,
    ToolWindowListResult,
    ToolWindowManageAction,
    ToolWindowManageInput,
    ToolWindowQueryAction,
    ToolWindowQueryInput,
    ToolWindowSetDockStateInput,
    ToolWindowSetDockStateResult,
    ToolWindowShowInput,
    ToolWindowShowResult,
)
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import tool_window_service
from controldesk_mcp.utils.pagination import paginate

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — tool_window_list ─────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_tool_window_list",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Lists the tool windows (panels) of ControlDesk with caption, dock state and visibility. The "
        "captions are the exact values for controldesk_tool_window_show, controldesk_tool_window_manage "
        "and controldesk_tool_window_query. Which panels exist depends on the licence and installed "
        "features. Before calling: ControlDesk is attached (controldesk_app_start_or_attach)."
    ),
    annotations=AnnotationInfo(read_only=True),
    meta=MetaInfo(ToolDomain.TOOL_WINDOW, ToolGroup.WINDOW_MANAGEMENT),
)
async def tool_window_list(params: ToolWindowListInput) -> ToolWindowListResult | ErrorEnvelope:
    result = await tool_window_service.list_windows()
    if isinstance(result, ErrorEnvelope):
        return result
    return ToolWindowListResult(**paginate(result.model_dump(), params.offset, params.limit, "windows"))


# ── Tool 2 — tool_window_show ─────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_tool_window_show",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Shows a panel and brings it to the front; a closed panel reopens where it was docked. "
        "window_name must match a caption from controldesk_tool_window_list exactly, for example "
        "'Variables', 'Messages', 'Platforms/Devices' or 'Measurement Data Pool'. Before calling: the "
        "main window is visible (controldesk_app_window_manage with action='set_visible'). If unsure the "
        "panel exists, use controldesk_tool_window_query with action='check_exists'."
    ),
    annotations=AnnotationInfo(read_only=False),
    meta=MetaInfo(ToolDomain.TOOL_WINDOW, ToolGroup.WINDOW_MANAGEMENT),
)
async def tool_window_show(params: ToolWindowShowInput) -> ToolWindowShowResult | ErrorEnvelope:
    return await tool_window_service.show_window(params)


# ── Tool 3 — tool_window_manage ───────────────────────────────────────────────


@mcp.tool(
    name="controldesk_tool_window_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Closes a panel or changes how it is docked. To show a panel, use controldesk_tool_window_show; "
        "to read its state, controldesk_tool_window_query. Actions: 'close' — hide the panel; the feature"
        " behind it is not affected, and save_layout=true (default) keeps its position for the next show "
        "(requires window_name); 'set_dock_state' — Docked, DockedAsDocument, AutoHidden, Floating or "
        "Closed (requires window_name, dock_state)."
    ),
    annotations=AnnotationInfo(read_only=False),
    meta=MetaInfo(ToolDomain.TOOL_WINDOW, ToolGroup.WINDOW_MANAGEMENT),
)
async def tool_window_manage(
    params: ToolWindowManageInput,
) -> ToolWindowCloseResult | ToolWindowSetDockStateResult | ErrorEnvelope:
    action = params.action

    if params.window_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="window_name is required for all controldesk_tool_window_manage actions.",
            recovery_hint=(
                "Set window_name to the exact caption of the panel (use controldesk_tool_window_list to "
                "discover names)."
            ),
        )

    if action == ToolWindowManageAction.close:
        return await tool_window_service.close_window(
            ToolWindowCloseInput(
                window_name=params.window_name,
                save_layout=params.save_layout,
            )
        )

    # set_dock_state
    if params.dock_state is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="dock_state is required for set_dock_state.",
            recovery_hint=("Set dock_state to one of: Docked, DockedAsDocument, AutoHidden, Floating, Closed."),
        )
    return await tool_window_service.set_window_dock_state(
        ToolWindowSetDockStateInput(
            window_name=params.window_name,
            dock_state=params.dock_state,
        )
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: WINDOW_QUERY ───────────────────────────────────────────────────────
# ── Tool 4 — tool_window_query ────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_tool_window_query",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Reads one panel's dock state, visibility or geometry, or whether it exists; changes nothing. "
        "Actions (all require window_name, case-sensitive): 'get_state' — dock state and visibility; "
        "'check_exists' — true or false, never an error; 'get_geometry' — Left, Top, Width and Height in "
        "pixels from the screen's top left, meaningful only for Floating panels. Find captions with "
        "controldesk_tool_window_list."
    ),
    annotations=AnnotationInfo(read_only=True),
    meta=MetaInfo(ToolDomain.TOOL_WINDOW, ToolGroup.WINDOW_MANAGEMENT),
)
async def tool_window_query(
    params: ToolWindowQueryInput,
) -> ToolWindowGetStateResult | ToolWindowCheckExistsResult | ToolWindowGetGeometryResult | ErrorEnvelope:
    if params.window_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="window_name is required for all controldesk_tool_window_query actions.",
            recovery_hint=(
                "Set window_name to the exact caption of the panel (use controldesk_tool_window_list to "
                "discover names)."
            ),
        )

    if params.action == ToolWindowQueryAction.get_state:
        return await tool_window_service.get_window_state(ToolWindowGetStateInput(window_name=params.window_name))

    if params.action == ToolWindowQueryAction.check_exists:
        return await tool_window_service.check_window_exists(ToolWindowCheckExistsInput(window_name=params.window_name))

    # get_geometry
    return await tool_window_service.get_window_geometry(ToolWindowGetGeometryInput(window_name=params.window_name))
