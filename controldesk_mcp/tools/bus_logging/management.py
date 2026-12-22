"""MCP tools for ControlDesk bus logging.

Tools implemented (domain: bus logging):

  MAIN (always loaded):
    bus_logger_create        — Create a new bus logger on a physical bus access
    bus_logger_configure     — Configure logger settings (file, duration, format, rolling)
    bus_logger_manage        — Lifecycle operations: start, stop, get_state, list

  Additional operations:
    GROUP: LOGGER_ADMIN
      bus_logger_admin_manage — Admin operations: remove, clear_all, set_activated, rename
    GROUP: FILTER_MANAGEMENT
      bus_filter_create      — Create a new message filter
      bus_filter_configure   — Configure filter rules
      bus_filter_manage      — Lifecycle operations: start, stop, list, remove


Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.bus_logging_service.
"""

from __future__ import annotations

from controldesk_mcp.models.base import DryRunPreviewResult, ImpactPreviewResult
from controldesk_mcp.models.bus_logging import (
    BusFilterConfigureInput,
    BusFilterConfigureResult,
    BusFilterCreateInput,
    BusFilterCreateResult,
    BusFilterListInput,
    BusFilterListResult,
    BusFilterManageAction,
    BusFilterManageInput,
    BusFilterRemoveInput,
    BusFilterRemoveResult,
    BusFilterStartInput,
    BusFilterStartResult,
    BusFilterStopInput,
    BusFilterStopResult,
    BusLoggerAdminManageAction,
    BusLoggerAdminManageInput,
    BusLoggerClearAllAborted,
    BusLoggerClearAllInput,
    BusLoggerClearAllResult,
    BusLoggerConfigureInput,
    BusLoggerConfigureResult,
    BusLoggerCreateInput,
    BusLoggerCreateResult,
    BusLoggerGetStateInput,
    BusLoggerGetStateResult,
    BusLoggerListInput,
    BusLoggerListResult,
    BusLoggerManageAction,
    BusLoggerManageInput,
    BusLoggerQueryAction,
    BusLoggerQueryInput,
    BusLoggerRemoveInput,
    BusLoggerRemoveResult,
    BusLoggerRenameInput,
    BusLoggerRenameResult,
    BusLoggerSetActivatedInput,
    BusLoggerSetActivatedResult,
    BusLoggerStartInput,
    BusLoggerStartResult,
    BusLoggerStopInput,
    BusLoggerStopResult,
)
from controldesk_mcp.models.errors import ErrorEnvelope, preview_args_rejected
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import bus_logging_service
from controldesk_mcp.utils.pagination import paginate

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — bus_logger_create ──────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_logger_create",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Creates a bus logger on one physical bus access; it records every frame on that channel (CAN, "
        "LIN, FlexRay or Ethernet) to a file. Next, set its file and options with "
        "controldesk_bus_logger_configure, then start it with controldesk_bus_logger_manage. Names must "
        "be unique per bus access. dry_run=true checks whether the name is taken without creating."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=False, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_LOGGING, ToolGroup.LOGGER_MANAGEMENT),
)
async def bus_logger_create(
    params: BusLoggerCreateInput,
) -> BusLoggerCreateResult | DryRunPreviewResult | ErrorEnvelope:
    if params.dry_run:
        return await bus_logging_service.dry_run_create_logger(params)
    return await bus_logging_service.create_logger(params)


# ── Tool 2 — bus_logger_configure ───────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_logger_configure",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Sets a bus logger's output: file path and overwrite, ASC or BLF format, duration, time axis, bus"
        " statistics, ring logging and file rolling by time or size. Call it before "
        "controldesk_bus_logger_manage with action='start'. Create the logger first with "
        "controldesk_bus_logger_create."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_LOGGING, ToolGroup.LOGGER_MANAGEMENT),
)
async def bus_logger_configure(
    params: BusLoggerConfigureInput,
) -> BusLoggerConfigureResult | ErrorEnvelope:
    return await bus_logging_service.configure_logger(params)


# ── Tool 3 — bus_logger_manage ──────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_logger_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Starts or stops a bus logger (requires logger_name). Actions: 'start' — activate and start "
        "logging; 'stop' — stop, deactivate and flush buffered frames to disk. Not idempotent: do not "
        "start a running logger; check controldesk_bus_logger_query with action='get_state' before "
        "retrying. To remove, rename or change activation, use controldesk_bus_logger_admin_manage."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_LOGGING, ToolGroup.LOGGER_MANAGEMENT),
)
async def bus_logger_manage(
    params: BusLoggerManageInput,
) -> BusLoggerStartResult | BusLoggerStopResult | ErrorEnvelope:
    if params.action == BusLoggerManageAction.start:
        if params.logger_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="logger_name is required when action='start'.",
                recovery_hint="Set logger_name to the name of the logger to start.",
            )
        return await bus_logging_service.start_logger(
            BusLoggerStartInput(
                logger_name=params.logger_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
            )
        )
    if params.action == BusLoggerManageAction.stop:
        if params.logger_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="logger_name is required when action='stop'.",
                recovery_hint="Set logger_name to the name of the logger to stop.",
            )
        return await bus_logging_service.stop_logger(
            BusLoggerStopInput(
                logger_name=params.logger_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
            )
        )
    return ErrorEnvelope(
        error_code="INVALID_ACTION",
        category="INPUT_VALIDATION",
        message=f"Unknown action '{params.action}' for controldesk_bus_logger_manage.",
        recovery_hint="Use 'start' or 'stop'.",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: LOGGER_QUERY ────────────────────────────────────────────────────────────
# ── Tool 4 — bus_logger_query ───────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_logger_query",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Reads bus loggers; changes nothing. Actions: 'get_state' — Running or Stopped, whether it is "
        "activated, the log file path and write settings (requires logger_name); 'list' — loggers on a "
        "physical bus access with the same settings, paginated. Settings are named like the "
        "controldesk_bus_logger_configure inputs: overwrite_existing (false appends if the log file "
        "format supports it), max_duration_seconds, continuous_ring_mode, enable_bus_statistics, "
        "time_axis_mode, file_rolling_enabled; a setting the logger does not expose is null with a "
        "warning. To start or stop, use controldesk_bus_logger_manage."
    ),
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(ToolDomain.BUS_LOGGING, ToolGroup.LOGGER_MANAGEMENT),
)
async def bus_logger_query(
    params: BusLoggerQueryInput,
) -> BusLoggerGetStateResult | BusLoggerListResult | ErrorEnvelope:
    if params.action == BusLoggerQueryAction.get_state:
        if params.logger_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="logger_name is required when action='get_state'.",
                recovery_hint="Set logger_name to the name of the logger to query.",
            )
        return await bus_logging_service.get_logger_state(
            BusLoggerGetStateInput(
                logger_name=params.logger_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
            )
        )
    # list
    result = await bus_logging_service.list_loggers(
        BusLoggerListInput(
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
    return BusLoggerListResult(**paginate(result.model_dump(), params.offset, params.limit, "loggers"))


# ── GROUP: LOGGER_ADMIN ────────────────────────────────────────────────────────────
# ── Tool 5 — bus_logger_admin_manage ───────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_logger_admin_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Removes, renames or changes the activation of bus loggers. To start or stop one, use "
        "controldesk_bus_logger_manage. Actions: 'remove' (requires logger_name; stop it first to keep "
        "its data); 'clear_all' — remove every logger on a physical bus access (requires confirm=true; "
        "destructive; dry_run=true lists the loggers and returns a preview_token instead); "
        "'set_activated' — set or clear the Activated flag (requires logger_name, activated); 'rename' "
        "(requires logger_name, new_name)."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_LOGGING, ToolGroup.LOGGER_MANAGEMENT),
)
async def bus_logger_admin_manage(
    params: BusLoggerAdminManageInput,
) -> (
    BusLoggerRemoveResult
    | BusLoggerClearAllResult
    | BusLoggerClearAllAborted
    | ImpactPreviewResult
    | BusLoggerSetActivatedResult
    | BusLoggerRenameResult
    | ErrorEnvelope
):
    if params.action != BusLoggerAdminManageAction.clear_all and (params.dry_run or params.preview_token is not None):
        return preview_args_rejected(params.action.value, "clear_all")
    if params.action == BusLoggerAdminManageAction.remove:
        if params.logger_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="logger_name is required when action='remove'.",
                recovery_hint="Set logger_name to the name of the logger to remove.",
            )
        return await bus_logging_service.remove_logger(
            BusLoggerRemoveInput(
                logger_name=params.logger_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
            )
        )
    if params.action == BusLoggerAdminManageAction.clear_all:
        clear_input = BusLoggerClearAllInput(
            system_index=params.system_index,
            bus_type=params.bus_type,
            bus_platform_index=params.bus_platform_index,
            physical_bus_access_index=params.physical_bus_access_index,
            confirm=params.confirm,
            preview_token=params.preview_token,
        )
        if params.dry_run:
            return await bus_logging_service.preview_clear_all_loggers(clear_input)
        return await bus_logging_service.clear_all_loggers(clear_input)
    if params.action == BusLoggerAdminManageAction.set_activated:
        if params.logger_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="logger_name is required when action='set_activated'.",
                recovery_hint="Set logger_name to the name of the logger.",
            )
        if params.activated is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="activated is required when action='set_activated'.",
                recovery_hint="Set activated=True to activate or activated=False to deactivate.",
            )
        return await bus_logging_service.set_logger_activated(
            BusLoggerSetActivatedInput(
                logger_name=params.logger_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
                activated=params.activated,
            )
        )
    # rename
    if params.logger_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="logger_name is required when action='rename'.",
            recovery_hint="Set logger_name to the current name of the logger to rename.",
        )
    if params.new_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="new_name is required when action='rename'.",
            recovery_hint="Set new_name to the desired new name for the logger.",
        )
    return await bus_logging_service.rename_logger(
        BusLoggerRenameInput(
            logger_name=params.logger_name,
            new_name=params.new_name,
            system_index=params.system_index,
            bus_type=params.bus_type,
            bus_platform_index=params.bus_platform_index,
            physical_bus_access_index=params.physical_bus_access_index,
        )
    )


# ── GROUP: FILTER_MANAGEMENT ──────────────────────────────────────────────────
# ── Tool 5 — bus_filter_create ────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_filter_create",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Creates a message filter on one physical bus access; filters pass or block frames by message ID,"
        " mask and direction. Next, set its rules with controldesk_bus_filter_configure, then start it "
        "with controldesk_bus_filter_manage. Names must be unique per bus access."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=False, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_LOGGING, ToolGroup.FILTER_MANAGEMENT),
)
async def bus_filter_create(params: BusFilterCreateInput) -> BusFilterCreateResult | ErrorEnvelope:
    return await bus_logging_service.create_filter(params)


# ── Tool 6 — bus_filter_configure ─────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_filter_configure",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Sets a bus filter's rules: direction (pass or block) and the message IDs or ID ranges, matched "
        "with an acceptance mask. Create the filter first with controldesk_bus_filter_create; start it "
        "with controldesk_bus_filter_manage."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_LOGGING, ToolGroup.FILTER_MANAGEMENT),
)
async def bus_filter_configure(
    params: BusFilterConfigureInput,
) -> BusFilterConfigureResult | ErrorEnvelope:
    return await bus_logging_service.configure_filter(params)


# ── Tool 7 — bus_filter_manage ────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_filter_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Starts, stops, lists or removes bus filters. Actions: 'start' — activate filtering (requires "
        "filter_name); 'stop' — deactivate, so traffic is unfiltered again (requires filter_name); 'list'"
        " — filters on a physical bus access, paginated; 'remove' — delete a filter (requires "
        "filter_name). Create with controldesk_bus_filter_create and set rules with "
        "controldesk_bus_filter_configure."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_LOGGING, ToolGroup.FILTER_MANAGEMENT),
)
async def bus_filter_manage(
    params: BusFilterManageInput,
) -> BusFilterStartResult | BusFilterStopResult | BusFilterListResult | BusFilterRemoveResult | ErrorEnvelope:
    if params.action == BusFilterManageAction.start:
        if params.filter_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="filter_name is required when action='start'.",
                recovery_hint="Set filter_name to the name of the filter to start.",
            )
        return await bus_logging_service.start_filter(
            BusFilterStartInput(
                filter_name=params.filter_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
            )
        )
    if params.action == BusFilterManageAction.stop:
        if params.filter_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="filter_name is required when action='stop'.",
                recovery_hint="Set filter_name to the name of the filter to stop.",
            )
        return await bus_logging_service.stop_filter(
            BusFilterStopInput(
                filter_name=params.filter_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
            )
        )
    if params.action == BusFilterManageAction.list:
        result = await bus_logging_service.list_filters(
            BusFilterListInput(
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
        return BusFilterListResult(**paginate(result.model_dump(), params.offset, params.limit, "filters"))
    # remove
    if params.filter_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="filter_name is required when action='remove'.",
            recovery_hint="Set filter_name to the name of the filter to remove.",
        )
    return await bus_logging_service.remove_filter(
        BusFilterRemoveInput(
            filter_name=params.filter_name,
            system_index=params.system_index,
            bus_type=params.bus_type,
        )
    )
