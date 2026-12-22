"""MCP tools for ControlDesk bus monitoring.

Tools implemented (domain: bus monitor):

  MAIN (always loaded):
    bus_monitor_create    — Create a new monitor on a physical bus access
    bus_monitor_configure — Configure monitor display/buffer settings
    bus_monitor_manage    — Lifecycle operations: start, stop, get_state, list, remove,
                            clear_all, rename

  Additional operations:
    GROUP: MONITOR_MANAGEMENT
      bus_monitor_save      — Save monitor buffer to a log file (with optional time axis)
      bus_monitor_load_data — Load a log file into the monitor buffer


Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.bus_monitor_service.
"""

from __future__ import annotations

from controldesk_mcp.models.base import DryRunPreviewResult, ImpactPreviewResult
from controldesk_mcp.models.bus_monitor import (
    BusMonitorClearAllAborted,
    BusMonitorClearAllInput,
    BusMonitorClearAllResult,
    BusMonitorConfigureInput,
    BusMonitorConfigureResult,
    BusMonitorCreateInput,
    BusMonitorCreateResult,
    BusMonitorGetStateInput,
    BusMonitorGetStateResult,
    BusMonitorListInput,
    BusMonitorListResult,
    BusMonitorLoadDataInput,
    BusMonitorLoadDataResult,
    BusMonitorManageAction,
    BusMonitorManageInput,
    BusMonitorQueryAction,
    BusMonitorQueryInput,
    BusMonitorRemoveInput,
    BusMonitorRemoveResult,
    BusMonitorRenameInput,
    BusMonitorRenameResult,
    BusMonitorSaveDataInput,
    BusMonitorSaveDataResult,
    BusMonitorSaveDataWithTimeAxisInput,
    BusMonitorSaveDataWithTimeAxisResult,
    BusMonitorSaveInput,
    BusMonitorStartInput,
    BusMonitorStartResult,
    BusMonitorStopInput,
    BusMonitorStopResult,
)
from controldesk_mcp.models.errors import ErrorEnvelope, preview_args_rejected
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import bus_monitor_service
from controldesk_mcp.utils.pagination import paginate

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — bus_monitor_create ──────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_monitor_create",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Creates a bus monitor on one physical bus access; it shows every frame on that channel (CAN, "
        "LIN, FlexRay or Ethernet) live in the BusNavigator. Next, set it up with "
        "controldesk_bus_monitor_configure, then start it with controldesk_bus_monitor_manage. Names must"
        " be unique per bus access. dry_run=true checks whether the name is taken without creating."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=False, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_MONITOR, ToolGroup.MONITOR_MANAGEMENT),
)
async def bus_monitor_create(
    params: BusMonitorCreateInput,
) -> BusMonitorCreateResult | DryRunPreviewResult | ErrorEnvelope:
    if params.dry_run:
        return await bus_monitor_service.dry_run_create_monitor(params)
    return await bus_monitor_service.create_monitor(params)


# ── Tool 2 — bus_monitor_configure ───────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_monitor_configure",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Sets how a bus monitor captures and shows frames: update rate (ms), buffer size (frames), "
        "FixedBuffer or RingBuffer, and J1939 PGN resolving (CAN only). Call it before "
        "controldesk_bus_monitor_manage with action='start'. Create the monitor first with "
        "controldesk_bus_monitor_create."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_MONITOR, ToolGroup.MONITOR_MANAGEMENT),
)
async def bus_monitor_configure(
    params: BusMonitorConfigureInput,
) -> BusMonitorConfigureResult | ErrorEnvelope:
    return await bus_monitor_service.configure_monitor(params)


# ── Tool 3 — bus_monitor_manage ──────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_monitor_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Starts, stops, removes or renames bus monitors. Actions: 'start' (requires monitor_name); 'stop'"
        " — frames stay in the buffer (requires monitor_name); 'remove' (requires monitor_name; stop it "
        "first); 'clear_all' — remove every monitor and its buffered data (requires confirm=true; "
        "destructive; dry_run=true lists the monitors and returns a preview_token instead); 'rename' "
        "(requires monitor_name, new_name). Not idempotent: do not start a running"
        " monitor; check controldesk_bus_monitor_query with action='get_state' before retrying."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_MONITOR, ToolGroup.MONITOR_MANAGEMENT),
)
async def bus_monitor_manage(
    params: BusMonitorManageInput,
) -> (
    BusMonitorStartResult
    | BusMonitorStopResult
    | BusMonitorRemoveResult
    | BusMonitorClearAllResult
    | BusMonitorClearAllAborted
    | ImpactPreviewResult
    | BusMonitorRenameResult
    | ErrorEnvelope
):
    if params.action != BusMonitorManageAction.clear_all and (params.dry_run or params.preview_token is not None):
        return preview_args_rejected(params.action.value, "clear_all")
    if params.action == BusMonitorManageAction.start:
        if params.monitor_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="monitor_name is required when action='start'.",
                recovery_hint="Set monitor_name to the name of the monitor to start.",
            )
        return await bus_monitor_service.start_monitor(
            BusMonitorStartInput(
                monitor_name=params.monitor_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
            )
        )
    if params.action == BusMonitorManageAction.stop:
        if params.monitor_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="monitor_name is required when action='stop'.",
                recovery_hint="Set monitor_name to the name of the monitor to stop.",
            )
        return await bus_monitor_service.stop_monitor(
            BusMonitorStopInput(
                monitor_name=params.monitor_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
            )
        )
    if params.action == BusMonitorManageAction.remove:
        if params.monitor_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="monitor_name is required when action='remove'.",
                recovery_hint="Set monitor_name to the name of the monitor to remove.",
            )
        return await bus_monitor_service.remove_monitor(
            BusMonitorRemoveInput(
                monitor_name=params.monitor_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
            )
        )
    if params.action == BusMonitorManageAction.clear_all:
        clear_input = BusMonitorClearAllInput(
            system_index=params.system_index,
            bus_type=params.bus_type,
            bus_platform_index=params.bus_platform_index,
            physical_bus_access_index=params.physical_bus_access_index,
            confirm=params.confirm,
            preview_token=params.preview_token,
        )
        if params.dry_run:
            return await bus_monitor_service.preview_clear_all_monitors(clear_input)
        return await bus_monitor_service.clear_all_monitors(clear_input)
    # rename
    if params.monitor_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="monitor_name is required when action='rename'.",
            recovery_hint="Set monitor_name to the current name of the monitor to rename.",
        )
    if params.new_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="new_name is required when action='rename'.",
            recovery_hint="Set new_name to the desired new name for the monitor.",
        )
    return await bus_monitor_service.rename_monitor(
        BusMonitorRenameInput(
            monitor_name=params.monitor_name,
            new_name=params.new_name,
            system_index=params.system_index,
            bus_type=params.bus_type,
            bus_platform_index=params.bus_platform_index,
            physical_bus_access_index=params.physical_bus_access_index,
        )
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: MONITOR_MANAGEMENT ─────────────────────────────────────────────────
# ── GROUP: MONITOR_QUERY ────────────────────────────────────────────────────────────
# ── Tool 4 — bus_monitor_query ───────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_monitor_query",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Reads bus monitors; changes nothing. Actions: 'get_state' — Running or Stopped (requires "
        "monitor_name); 'list' — monitors on a physical bus access, paginated. To start or stop, use "
        "controldesk_bus_monitor_manage."
    ),
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(ToolDomain.BUS_MONITOR, ToolGroup.MONITOR_MANAGEMENT),
)
async def bus_monitor_query(
    params: BusMonitorQueryInput,
) -> BusMonitorGetStateResult | BusMonitorListResult | ErrorEnvelope:
    if params.action == BusMonitorQueryAction.get_state:
        if params.monitor_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="monitor_name is required when action='get_state'.",
                recovery_hint="Set monitor_name to the name of the monitor to query.",
            )
        return await bus_monitor_service.get_monitor_state(
            BusMonitorGetStateInput(
                monitor_name=params.monitor_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
            )
        )
    # list
    result = await bus_monitor_service.list_monitors(
        BusMonitorListInput(
            system_index=params.system_index,
            bus_type=params.bus_type,
            bus_platform_index=params.bus_platform_index,
            physical_bus_access_index=params.physical_bus_access_index,
            limit=params.limit,
            offset=params.offset,
        )
    )
    if isinstance(result, ErrorEnvelope):
        return result
    return BusMonitorListResult(**paginate(result.model_dump(), params.offset, params.limit, "monitors"))


# ── Tool 5 — bus_monitor_save ────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_monitor_save",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Saves a snapshot of a bus monitor's buffer to a log file on disk; the monitor can keep running. "
        "time_axis is 'ApplicationTime' or 'SyncTime'; omit it for ControlDesk's default. To load a saved"
        " file back into a monitor, use controldesk_bus_monitor_load_data."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_MONITOR, ToolGroup.MONITOR_MANAGEMENT),
)
async def bus_monitor_save(
    params: BusMonitorSaveInput,
) -> BusMonitorSaveDataResult | BusMonitorSaveDataWithTimeAxisResult | ErrorEnvelope:
    if params.time_axis is not None:
        return await bus_monitor_service.save_monitor_data_with_time_axis(
            BusMonitorSaveDataWithTimeAxisInput(
                monitor_name=params.monitor_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
                output_file_path=params.output_file_path,
                time_axis=params.time_axis,
            )
        )
    return await bus_monitor_service.save_monitor_data(
        BusMonitorSaveDataInput(
            monitor_name=params.monitor_name,
            system_index=params.system_index,
            bus_type=params.bus_type,
            output_file_path=params.output_file_path,
        )
    )


# ── Tool 5 — bus_monitor_load_data ───────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_monitor_load_data",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Loads a saved log file into a bus monitor's buffer for offline viewing in the BusNavigator; the "
        "monitor need not be running. Formats: .asc, .csv, .mdf, .mf4 or .pcapng. It replaces what the "
        "buffer shows. log_file_section=0 for single-session files; higher values select later sessions. "
        "To save a buffer, use controldesk_bus_monitor_save."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False, open_world=True),
    meta=MetaInfo(ToolDomain.BUS_MONITOR, ToolGroup.MONITOR_MANAGEMENT),
)
async def bus_monitor_load_data(
    params: BusMonitorLoadDataInput,
) -> BusMonitorLoadDataResult | ErrorEnvelope:
    return await bus_monitor_service.load_monitor_data(params)
