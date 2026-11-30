"""MCP tools for ControlDesk online calibration.

Tools implemented (domain: online calibration):

  MAIN (always loaded):
    calibration_start  — Start online calibration on all platforms
    calibration_stop   — Stop online calibration on all platforms
    calibration_manage — Mutating page operations: activate_reference_page,
                         activate_working_page, refresh_parameters

  Additional operations (optional catalog: calibration_discover):
    GROUP: CALIBRATION_QUERY
      calibration_query   — Read-only state query: get_state

    GROUP: PROPOSED_CALIBRATION
      proposed_calibration_manage — Proposed calibration lifecycle: start, stop, apply, cancel

    GROUP: PAGE_MANAGEMENT
      calibration_page_manage — Page copy operations: copy_working_to_reference,
                                copy_reference_to_working

  META / Discovery:
    calibration_discover — Returns an optional catalogue of calibration tools and actions

Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.calibration_service.
"""

from __future__ import annotations

from mcp.server.mcpserver import Context

from controldesk_mcp.models.base import DryRunPreviewResult
from controldesk_mcp.models.calibration import (
    CalibrationActivateReferencePageInput,
    CalibrationActivateReferencePageResult,
    CalibrationActivateWorkingPageInput,
    CalibrationActivateWorkingPageResult,
    CalibrationCopyReferencePageToWorkingInput,
    CalibrationCopyReferencePageToWorkingResult,
    CalibrationCopyWorkingPageToReferenceInput,
    CalibrationCopyWorkingPageToReferenceResult,
    CalibrationDiscoverResult,
    CalibrationGetStateInput,
    CalibrationGetStateResult,
    CalibrationManageAction,
    CalibrationManageInput,
    CalibrationPageManageAction,
    CalibrationPageManageInput,
    CalibrationQueryInput,
    CalibrationRefreshParametersInput,
    CalibrationRefreshParametersResult,
    CalibrationStartInput,
    CalibrationStartResult,
    CalibrationStopInput,
    CalibrationStopResult,
    ProposedCalibrationApplyInput,
    ProposedCalibrationApplyResult,
    ProposedCalibrationCancelInput,
    ProposedCalibrationCancelResult,
    ProposedCalibrationManageAction,
    ProposedCalibrationManageInput,
    ProposedCalibrationStartInput,
    ProposedCalibrationStartResult,
    ProposedCalibrationStopInput,
    ProposedCalibrationStopResult,
    ToolActionEntry,
)
from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import calibration_service

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — calibration_start ───────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_calibration_start",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Starts online calibration on all platforms in the active experiment simultaneously. "
        "Online calibration is the mode in which ControlDesk actively communicates with "
        "connected ECUs and enables live reading and writing of calibration parameters on "
        "the working page. "
        "Check platform connection and calibration states before starting; use "
        "calibration_query(action='get_state') for the global state. If calibration is already started "
        "globally and on every platform, the start is skipped and already_started=true is returned. "
        "Otherwise a start is attempted for all platforms even if the global state is started; "
        "do not retry automatically. "
        "A start can affect all platforms, at least one platform, or none; inspect start_result "
        "and warnings, and query platform states before retrying. "
        "Dry-run reports the global and per-platform calibration states; it does not verify "
        "platform readiness or guarantee a successful start."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.CALIBRATION, ToolGroup.ONLINE_CALIBRATION),
)
async def calibration_start(
    params: CalibrationStartInput,
) -> CalibrationStartResult | DryRunPreviewResult | ErrorEnvelope:
    if params.dry_run:
        return await calibration_service.dry_run_start_calibration(params)
    return await calibration_service.start_calibration(params)


# ── Tool 2 — calibration_stop ────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_calibration_stop",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Stops online calibration on all platforms in the active experiment. "
        "This can interrupt platform communication and may affect measurement or recording. "
        "Finish and verify recordings and measurement, and resolve pending proposed changes first. "
        "A stopped or unknown global calibration state prevents a stop call. "
        "The result confirms only the observed global state, not every platform's state. "
        "Query calibration_query(action='get_state') and platform states before retrying an unconfirmed operation. "
        "Dry-run: set dry_run=True to preview the current state without stopping; platform states may be unavailable, "
        "and the preview does not guarantee the result."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.CALIBRATION, ToolGroup.ONLINE_CALIBRATION),
)
async def calibration_stop(
    params: CalibrationStopInput,
) -> CalibrationStopResult | DryRunPreviewResult | ErrorEnvelope:
    if params.dry_run:
        return await calibration_service.dry_run_stop_calibration(params)
    return await calibration_service.stop_calibration(params)


# ── Tool 3 — calibration_manage ──────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_calibration_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Manages calibration page operations (mutating only). "
        "Set 'action' to specify what to do: "
        "'activate_reference_page' — switch all platforms to the ECU reference (flash) page "
        "(read-only baseline; calibration must be running); "
        "'activate_working_page' — switch all platforms back to the ECU working (RAM) page "
        "to re-enable parameter writes (calibration must be running); "
        "'refresh_parameters' — re-upload all ECU parameter values from the ECU to ControlDesk "
        "(calibration must be running; does not write to ECU). "
        "Use calibration_query to query calibration state. "
        "Use calibration_start/stop to control online calibration."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.CALIBRATION, ToolGroup.ONLINE_CALIBRATION),
)
async def calibration_manage(
    params: CalibrationManageInput,
) -> (
    CalibrationActivateReferencePageResult
    | CalibrationActivateWorkingPageResult
    | CalibrationRefreshParametersResult
    | ErrorEnvelope
):
    if params.action == CalibrationManageAction.activate_reference_page:
        return await calibration_service.activate_reference_page(CalibrationActivateReferencePageInput())
    if params.action == CalibrationManageAction.activate_working_page:
        return await calibration_service.activate_working_page(CalibrationActivateWorkingPageInput())
    # refresh_parameters
    return await calibration_service.refresh_parameters(CalibrationRefreshParametersInput())


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools; see calibration_discover for an optional catalog.
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: CALIBRATION_QUERY ───────────────────────────────────────────────────────
# ── Tool 4 — calibration_query ───────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_calibration_query",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Read-only queries for online calibration state (readOnlyHint=true). "
        "'get_state' — query current online calibration state (Started/Stopped) and "
        "proposed calibration state (Active/Inactive). "
        "Use calibration_discover for an optional overview; this tool is available directly."
    ),
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(ToolDomain.CALIBRATION, ToolGroup.ONLINE_CALIBRATION),
)
async def calibration_query(
    params: CalibrationQueryInput,
) -> CalibrationGetStateResult | ErrorEnvelope:
    return await calibration_service.get_calibration_state(CalibrationGetStateInput())


# ── GROUP: PROPOSED_CALIBRATION ─────────────────────────────────────────────────────
# ── Tool 5 — proposed_calibration_manage ─────────────────────────────────────────────


@mcp.tool(
    name="controldesk_proposed_calibration_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Manages proposed calibration session lifecycle. "
        "Set 'action' to specify what to do: "
        "'start' — defer parameter downloads (online calibration must be running and "
        "the working page should be active); starting an already active session is a no-op; "
        "'apply' — write pending changes to the associated platforms; "
        "'cancel' — discard pending changes, not changes already applied; "
        "apply and cancel do not themselves stop proposed calibration. "
        "'stop' — stop proposed calibration; this is NOT rollback. The ControlDesk UI "
        "applies any pending changes before stopping, so treat COM stop as potentially "
        "applying them. Cancel unwanted changes and verify before stopping. "
        "Results include the observed proposed state, or null if it could not be verified. "
        "Check state and parameter values before retrying an unconfirmed action."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.CALIBRATION, ToolGroup.PROPOSED_CALIBRATION),
)
async def proposed_calibration_manage(
    params: ProposedCalibrationManageInput,
) -> (
    ProposedCalibrationStartResult
    | ProposedCalibrationStopResult
    | ProposedCalibrationApplyResult
    | ProposedCalibrationCancelResult
    | ErrorEnvelope
):
    if params.action == ProposedCalibrationManageAction.start:
        return await calibration_service.start_proposed_calibration(ProposedCalibrationStartInput())
    if params.action == ProposedCalibrationManageAction.stop:
        return await calibration_service.stop_proposed_calibration(ProposedCalibrationStopInput())
    if params.action == ProposedCalibrationManageAction.apply:
        return await calibration_service.apply_proposed_calibration(ProposedCalibrationApplyInput())
    # cancel
    return await calibration_service.cancel_proposed_calibration(ProposedCalibrationCancelInput())


# ── GROUP: PAGE_MANAGEMENT ────────────────────────────────────────────────────
# ── Tool 5 — calibration_page_manage ─────────────────────────────────────────


@mcp.tool(
    name="controldesk_calibration_page_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Manages ECU calibration page copy operations (requires platform_name). "
        "Set 'action' to specify what to do: "
        "'copy_working_to_reference' — copy the working (RAM) page values to the reference "
        "(flash) page, making current tuned values the new baseline "
        "(calibration and measurement must be STOPPED); "
        "'copy_reference_to_working' — copy the reference (flash) page values back to the "
        "working (RAM) page, reverting all live edits to the factory baseline "
        "(calibration and measurement must be STOPPED). "
        "The platform must remain connected to the ECU for both operations."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.CALIBRATION, ToolGroup.PAGE_MANAGEMENT),
)
async def calibration_page_manage(
    params: CalibrationPageManageInput,
) -> CalibrationCopyWorkingPageToReferenceResult | CalibrationCopyReferencePageToWorkingResult | ErrorEnvelope:
    if params.platform_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="platform_name is required for page copy operations.",
            recovery_hint="Set platform_name to the name of the platform to copy pages for.",
        )
    if params.action == CalibrationPageManageAction.copy_working_to_reference:
        return await calibration_service.copy_working_page_to_reference(
            CalibrationCopyWorkingPageToReferenceInput(platform_name=params.platform_name)
        )
    # copy_reference_to_working
    return await calibration_service.copy_reference_page_to_working(
        CalibrationCopyReferencePageToWorkingInput(platform_name=params.platform_name)
    )


# ═══════════════════════════════════════════════════════════════════════════════
# META / Optional tool catalog
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 6 — calibration_discover ────────────────────────────────────────────


@mcp.tool(
    name="controldesk_calibration_discover",
    tool_category=MCPToolCategory.SEARCH,
    description=(
        "Returns a catalogue of all available calibration operations "
        "for an overview. Call this tool when you need to manage "
        "proposed calibration sessions or perform ECU page copy operations. "
        "The catalogue lists each tool, its purpose, and the actions it supports."
    ),
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(ToolDomain.CALIBRATION, ToolGroup.ONLINE_CALIBRATION),
)
async def calibration_discover(ctx: Context) -> CalibrationDiscoverResult:
    return CalibrationDiscoverResult(
        tools=[
            ToolActionEntry(
                tool_name="controldesk_calibration_query",
                purpose="Read-only query for current calibration state (Started/Stopped) and proposed session state.",
                actions=["get_state"],
                required_params_per_action={"get_state": []},
            ),
            ToolActionEntry(
                tool_name="controldesk_proposed_calibration_manage",
                purpose=(
                    "Manage proposed calibration session lifecycle: start, stop, apply, or cancel a proposed session."
                ),
                actions=["start", "stop", "apply", "cancel"],
                required_params_per_action={
                    "start": [],
                    "stop": [],
                    "apply": [],
                    "cancel": [],
                },
            ),
            ToolActionEntry(
                tool_name="controldesk_calibration_page_manage",
                purpose=(
                    "Copy ECU calibration pages: working-to-reference or reference-to-working (requires platform_name)."
                ),
                actions=["copy_working_to_reference", "copy_reference_to_working"],
                required_params_per_action={
                    "copy_working_to_reference": ["platform_name"],
                    "copy_reference_to_working": ["platform_name"],
                },
            ),
        ]
    )
