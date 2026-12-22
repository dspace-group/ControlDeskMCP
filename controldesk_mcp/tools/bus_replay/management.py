"""MCP tools for ControlDesk bus replay.

Tools implemented (domain: bus replay):

  MAIN (always loaded):
    bus_replay_create    — Create a new bus replay on a physical bus access
    bus_replay_configure — Configure replay settings (file, mode, duration)
    bus_replay_manage    — Lifecycle operations: start, stop, get_state, list

  Additional operations:
    bus_replay_admin_manage — Admin operations: remove, clear_all, set_activated, rename


Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.bus_replay_service.
"""

from __future__ import annotations

from controldesk_mcp.models.base import DryRunPreviewResult, ImpactPreviewResult
from controldesk_mcp.models.bus_replay import (
    BusReplayAdminManageAction,
    BusReplayAdminManageInput,
    BusReplayClearAllAborted,
    BusReplayClearAllInput,
    BusReplayClearAllResult,
    BusReplayConfigureInput,
    BusReplayConfigureResult,
    BusReplayCreateInput,
    BusReplayCreateResult,
    BusReplayGetStateInput,
    BusReplayGetStateResult,
    BusReplayListInput,
    BusReplayListResult,
    BusReplayManageAction,
    BusReplayManageInput,
    BusReplayQueryAction,
    BusReplayQueryInput,
    BusReplayRemoveInput,
    BusReplayRemoveResult,
    BusReplayRenameInput,
    BusReplayRenameResult,
    BusReplaySetActivatedInput,
    BusReplaySetActivatedResult,
    BusReplayStartInput,
    BusReplayStartResult,
    BusReplayStopInput,
    BusReplayStopResult,
)
from controldesk_mcp.models.errors import ErrorEnvelope, preview_args_rejected
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import bus_replay_service
from controldesk_mcp.utils.pagination import paginate

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — bus_replay_create ──────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_replay_create",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Creates a bus replay on one physical bus access; it transmits frames from a recorded log file "
        "onto the bus. Next, set the file and mode with controldesk_bus_replay_configure, then start it "
        "with controldesk_bus_replay_manage. Names must be unique per bus access. dry_run=true checks "
        "whether the name is taken without creating."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=False, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_REPLAY, ToolGroup.REPLAY_MANAGEMENT),
)
async def bus_replay_create(
    params: BusReplayCreateInput,
) -> BusReplayCreateResult | DryRunPreviewResult | ErrorEnvelope:
    if params.dry_run:
        return await bus_replay_service.dry_run_create_replay(params)
    return await bus_replay_service.create_replay(params)


# ── Tool 2 — bus_replay_configure ───────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_replay_configure",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Sets a bus replay's source log file (ASC or BLF) and mode: Infinite, NumberOfPasses or Duration,"
        " with the mode's parameters. Call it before controldesk_bus_replay_manage with action='start'; "
        "the replay then transmits the file's frames onto the bus. Create it first with "
        "controldesk_bus_replay_create."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_REPLAY, ToolGroup.REPLAY_MANAGEMENT),
)
async def bus_replay_configure(
    params: BusReplayConfigureInput,
) -> BusReplayConfigureResult | ErrorEnvelope:
    return await bus_replay_service.configure_replay(params)


# ── Tool 3 — bus_replay_manage ──────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_replay_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Starts or stops a bus replay, which transmits frames onto the bus (requires replay_name). "
        "Actions: 'start' — activate and start transmitting; 'stop' — stop transmitting and deactivate. "
        "Not idempotent: do not start a running replay; check controldesk_bus_replay_query with "
        "action='get_state' before retrying. To remove, rename or change activation, use "
        "controldesk_bus_replay_admin_manage."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False, open_world=True),
    meta=MetaInfo(ToolDomain.BUS_REPLAY, ToolGroup.REPLAY_MANAGEMENT),
)
async def bus_replay_manage(
    params: BusReplayManageInput,
) -> BusReplayStartResult | BusReplayStopResult | ErrorEnvelope:
    if params.action == BusReplayManageAction.start:
        if params.replay_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="replay_name is required when action='start'.",
                recovery_hint="Set replay_name to the name of the replay to start.",
            )
        return await bus_replay_service.start_replay(
            BusReplayStartInput(
                replay_name=params.replay_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
                bus_platform_index=params.bus_platform_index,
                physical_bus_access_index=params.physical_bus_access_index,
            )
        )
    # stop is the only remaining action
    if params.replay_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="replay_name is required when action='stop'.",
            recovery_hint="Set replay_name to the name of the replay to stop.",
        )
    return await bus_replay_service.stop_replay(
        BusReplayStopInput(
            replay_name=params.replay_name,
            system_index=params.system_index,
            bus_type=params.bus_type,
            bus_platform_index=params.bus_platform_index,
            physical_bus_access_index=params.physical_bus_access_index,
        )
    )


# ── GROUP: REPLAY_QUERY ────────────────────────────────────────────────────────────
# ── Tool 4 — bus_replay_query ───────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_replay_query",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Reads bus replays; changes nothing. Actions: 'get_state' — Running or Stopped and whether it is "
        "activated (requires replay_name); 'list' — replays on a physical bus access, paginated. To start"
        " or stop, use controldesk_bus_replay_manage."
    ),
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(ToolDomain.BUS_REPLAY, ToolGroup.REPLAY_MANAGEMENT),
)
async def bus_replay_query(
    params: BusReplayQueryInput,
) -> BusReplayGetStateResult | BusReplayListResult | ErrorEnvelope:
    if params.action == BusReplayQueryAction.get_state:
        if params.replay_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="replay_name is required when action='get_state'.",
                recovery_hint="Set replay_name to the name of the replay to query.",
            )
        return await bus_replay_service.get_replay_state(
            BusReplayGetStateInput(
                replay_name=params.replay_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
                bus_platform_index=params.bus_platform_index,
                physical_bus_access_index=params.physical_bus_access_index,
            )
        )
    # list
    result = await bus_replay_service.list_replays(
        BusReplayListInput(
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
    return BusReplayListResult(**paginate(result.model_dump(), params.offset, params.limit, "replays"))


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 4 — bus_replay_admin_manage ───────────────────────────────────────────


@mcp.tool(
    name="controldesk_bus_replay_admin_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Removes, renames or changes the activation of bus replays. To start or stop one, use "
        "controldesk_bus_replay_manage. Actions: 'remove' (requires replay_name; stop it first); "
        "'clear_all' — remove every replay on a physical bus access (requires confirm=true; destructive;"
        " dry_run=true lists the replays and returns a preview_token instead); 'set_activated' — set or "
        "clear the Activated flag (requires replay_name, activated); 'rename' "
        "(requires replay_name, new_name)."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.BUS_REPLAY, ToolGroup.REPLAY_MANAGEMENT),
)
async def bus_replay_admin_manage(
    params: BusReplayAdminManageInput,
) -> (
    BusReplayRemoveResult
    | BusReplayClearAllResult
    | BusReplayClearAllAborted
    | ImpactPreviewResult
    | BusReplaySetActivatedResult
    | BusReplayRenameResult
    | ErrorEnvelope
):
    if params.action != BusReplayAdminManageAction.clear_all and (params.dry_run or params.preview_token is not None):
        return preview_args_rejected(params.action.value, "clear_all")
    if params.action == BusReplayAdminManageAction.remove:
        if params.replay_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="replay_name is required when action='remove'.",
                recovery_hint="Set replay_name to the name of the replay to remove.",
            )
        return await bus_replay_service.remove_replay(
            BusReplayRemoveInput(
                replay_name=params.replay_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
                bus_platform_index=params.bus_platform_index,
                physical_bus_access_index=params.physical_bus_access_index,
            )
        )
    if params.action == BusReplayAdminManageAction.clear_all:
        clear_input = BusReplayClearAllInput(
            system_index=params.system_index,
            bus_type=params.bus_type,
            bus_platform_index=params.bus_platform_index,
            physical_bus_access_index=params.physical_bus_access_index,
            confirm=params.confirm,
            preview_token=params.preview_token,
        )
        if params.dry_run:
            return await bus_replay_service.preview_clear_all_replays(clear_input)
        return await bus_replay_service.clear_all_replays(clear_input)
    if params.action == BusReplayAdminManageAction.set_activated:
        if params.replay_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="replay_name is required when action='set_activated'.",
                recovery_hint="Set replay_name to the name of the replay.",
            )
        if params.activated is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="activated is required when action='set_activated'.",
                recovery_hint="Set activated=True to activate or activated=False to deactivate.",
            )
        return await bus_replay_service.set_replay_activated(
            BusReplaySetActivatedInput(
                replay_name=params.replay_name,
                system_index=params.system_index,
                bus_type=params.bus_type,
                activated=params.activated,
                bus_platform_index=params.bus_platform_index,
                physical_bus_access_index=params.physical_bus_access_index,
            )
        )
    # rename
    if params.replay_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="replay_name is required when action='rename'.",
            recovery_hint="Set replay_name to the current name of the replay to rename.",
        )
    if params.new_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="new_name is required when action='rename'.",
            recovery_hint="Set new_name to the desired new name for the replay.",
        )
    return await bus_replay_service.rename_replay(
        BusReplayRenameInput(
            replay_name=params.replay_name,
            new_name=params.new_name,
            system_index=params.system_index,
            bus_type=params.bus_type,
            bus_platform_index=params.bus_platform_index,
            physical_bus_access_index=params.physical_bus_access_index,
        )
    )
