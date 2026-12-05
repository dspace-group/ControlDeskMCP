"""MCP tools for ControlDesk instrument management.

Tools implemented (domain: instrument management):

  MAIN (always loaded):
    instrument_list    — Enumerate instruments on the active layout (or list instrument types)
    instrument_query   — Read-only query: get_info for a named instrument
    instrument_manage  — Mutating instrument operations: add, remove, move,
                         configure, arrange

  Additional operations:
    GROUP: INSTRUMENT_SIGNAL
      instrument_signal_manage — Connect or disconnect variables/signals to/from instruments

COM entry point: app.LayoutManagement.ActiveLayout.Instruments (IViTopLevelInstruments)
Prerequisite: controldesk_app_start_or_attach must have been called; a layout must be active
              (call layout_list + layout_manage(action='activate') first).
Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations only.
All orchestration is delegated to controldesk_mcp.services.instrument_service.
"""

from __future__ import annotations

from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.instrument import (
    InstrumentAddResult,
    InstrumentArrangeResult,
    InstrumentConfigureResult,
    InstrumentConnectSignalResult,
    InstrumentDisconnectSignalResult,
    InstrumentGetInfoResult,
    InstrumentListInput,
    InstrumentListResult,
    InstrumentManageAction,
    InstrumentManageInput,
    InstrumentMoveResult,
    InstrumentQueryInput,
    InstrumentRemoveResult,
    InstrumentSignalManageAction,
    InstrumentSignalManageInput,
    InstrumentTypeListResult,
)
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import instrument_service
from controldesk_mcp.utils.pagination import paginate

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — instrument_list ──────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_instrument_list",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Lists the instruments on the active layout, or with list_types=true the instrument types that "
        "can be added. Instruments: name, type, position, size and main_variable; a null main_variable "
        "alone does not mean unconnected, main_variable_unavailable_reason says when it could not be "
        "read. Types: type string, category and signal connection mode, for controldesk_instrument_manage"
        " with action='add'. The names are the exact values for controldesk_instrument_manage and "
        "controldesk_instrument_signal_manage. Before calling: a layout is active "
        "(controldesk_layout_manage with action='activate')."
    ),
    annotations=AnnotationInfo(read_only=True),
    meta=MetaInfo(ToolDomain.INSTRUMENT, ToolGroup.INSTRUMENT_MANAGEMENT),
)
async def instrument_list(
    params: InstrumentListInput,
) -> InstrumentListResult | InstrumentTypeListResult | ErrorEnvelope:
    if params.list_types:
        return await instrument_service.instrument_list_types()

    result = await instrument_service.instrument_list()
    if isinstance(result, ErrorEnvelope):
        return result
    return InstrumentListResult(**paginate(result.model_dump(), params.offset, params.limit, "instruments"))


# ── Tool 2 — instrument_query ─────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_instrument_query",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Reads one instrument's details, including its signal connections (requires instrument_name); "
        "changes nothing. Unresolved variable paths are marked '<unresolved>' with a reason; an "
        "unreadable connection list is an error, not a partial list. XY Plotter connections are not "
        "supported. Find names with controldesk_instrument_list."
    ),
    annotations=AnnotationInfo(read_only=True),
    meta=MetaInfo(ToolDomain.INSTRUMENT, ToolGroup.INSTRUMENT_MANAGEMENT),
)
async def instrument_query(
    params: InstrumentQueryInput,
) -> InstrumentGetInfoResult | ErrorEnvelope:
    if params.instrument_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="instrument_name is required for action='get_info'.",
            recovery_hint=(
                "Set instrument_name to the exact instrument name (use controldesk_instrument_list to discover names)."
            ),
        )
    return await instrument_service.instrument_get_info(params.instrument_name)


# ── Tool 3 — instrument_manage ────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_instrument_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Adds, removes, moves, styles or arranges instruments on the active layout. To connect signals "
        "use controldesk_instrument_signal_manage; to read details, controldesk_instrument_query. "
        "Actions: 'add' (requires instrument_type, instrument_name; x, y, width, height optional; valid "
        "types from controldesk_instrument_list with list_types=true); 'remove' (requires "
        "instrument_name); 'move' — position or size (requires instrument_name); 'configure' — caption, "
        "colours, border (requires instrument_name); 'arrange' — align, distribute, group or ungroup "
        "(requires instrument_names, arrange_action). Not idempotent: check controldesk_instrument_list "
        "before repeating 'add'. Before calling: a layout is active (controldesk_layout_manage with "
        "action='activate')."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.INSTRUMENT, ToolGroup.INSTRUMENT_MANAGEMENT),
)
async def instrument_manage(
    params: InstrumentManageInput,
) -> (
    InstrumentAddResult
    | InstrumentRemoveResult
    | InstrumentMoveResult
    | InstrumentConfigureResult
    | InstrumentArrangeResult
    | ErrorEnvelope
):
    action = params.action

    if action == InstrumentManageAction.add:
        if params.instrument_type is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="instrument_type is required for action='add'.",
                recovery_hint=(
                    "Set instrument_type to a valid type string. "
                    "Call controldesk_instrument_list with list_types=True to see all available types."
                ),
            )
        if params.instrument_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="instrument_name is required for action='add'.",
                recovery_hint="Set instrument_name to a unique name for the new instrument.",
            )
        return await instrument_service.instrument_add(
            instrument_type=params.instrument_type,
            instrument_name=params.instrument_name,
            x=params.x if params.x is not None else 10,
            y=params.y if params.y is not None else 10,
            width=params.width if params.width is not None else 200,
            height=params.height if params.height is not None else 150,
        )

    if (
        action
        in (
            InstrumentManageAction.remove,
            InstrumentManageAction.move,
            InstrumentManageAction.configure,
        )
        and params.instrument_name is None
    ):
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message=f"instrument_name is required for action='{action.value}'.",
            recovery_hint=(
                "Set instrument_name to the exact instrument name (use controldesk_instrument_list to discover names)."
            ),
        )

    if action == InstrumentManageAction.remove:
        return await instrument_service.instrument_remove(params.instrument_name)

    if action == InstrumentManageAction.move:
        return await instrument_service.instrument_move(
            instrument_name=params.instrument_name,
            x=params.x,
            y=params.y,
            width=params.width,
            height=params.height,
        )

    if action == InstrumentManageAction.configure:
        return await instrument_service.instrument_configure(
            instrument_name=params.instrument_name,
            caption=params.caption,
            back_color=params.back_color,
            fore_color=params.fore_color,
            show_border=params.show_border,
        )

    # arrange
    if params.instrument_names is None or len(params.instrument_names) == 0:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="instrument_names is required and must not be empty for action='arrange'.",
            recovery_hint=(
                "Set instrument_names to a list of instrument names to arrange together. "
                "Use controldesk_instrument_list to discover available names."
            ),
        )
    if params.arrange_action is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="arrange_action is required for action='arrange'.",
            recovery_hint=(
                "Set arrange_action to one of: align_top, align_bottom, align_left, align_right, "
                "center_horizontally, center_vertically, "
                "space_evenly_horizontal, space_evenly_vertical, group, ungroup."
            ),
        )
    return await instrument_service.instrument_arrange(
        instrument_names=params.instrument_names,
        arrange_action=params.arrange_action.value,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: INSTRUMENT_SIGNAL ──────────────────────────────────────────────────
# ── Tool 4 — instrument_signal_manage ────────────────────────────────────────


@mcp.tool(
    name="controldesk_instrument_signal_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Connects a variable to an instrument on the active layout, or disconnects signals from it. Find "
        "instrument names with controldesk_instrument_list and variable paths with "
        "controldesk_variable_find or controldesk_variable_list. Actions: 'connect' (requires "
        "instrument_name, variable_path; signal_color '#RRGGBB' optional) — the connection mode follows "
        "the instrument type; on a Time or Index Plotter, omit axis_index to add a Y axis or give an "
        "existing zero-based axis. 'disconnect' (requires instrument_name) — omit variable_path to clear "
        "every connection; a targeted disconnect removes only an exact path match on axis_index (default "
        "0) and reports disconnected=false if none. XY Plotters are not supported. If an error follows an"
        " attempted change, check the connections with controldesk_instrument_query before retrying."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.INSTRUMENT, ToolGroup.INSTRUMENT_SIGNAL),
)
async def instrument_signal_manage(
    params: InstrumentSignalManageInput,
) -> InstrumentConnectSignalResult | InstrumentDisconnectSignalResult | ErrorEnvelope:
    if params.action == InstrumentSignalManageAction.connect:
        if params.variable_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="variable_path is required for action='connect'.",
                recovery_hint=(
                    "Set variable_path to the fully qualified variable path. "
                    "Use controldesk_variable_find or controldesk_variable_list to find available paths."
                ),
            )
        return await instrument_service.instrument_connect_signal(
            instrument_name=params.instrument_name,
            variable_path=params.variable_path,
            signal_color=params.signal_color,
            axis_index=params.axis_index,
        )

    # disconnect
    return await instrument_service.instrument_disconnect_signal(
        instrument_name=params.instrument_name,
        variable_path=params.variable_path,
        axis_index=params.axis_index if params.axis_index is not None else 0,
    )
