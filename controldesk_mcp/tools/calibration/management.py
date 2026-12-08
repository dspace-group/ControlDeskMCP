"""MCP tools for ControlDesk online calibration.

Tools implemented (domain: online calibration):

  MAIN (always loaded):
    calibration_start  — Start online calibration on all platforms
    calibration_stop   — Stop online calibration on all platforms
    calibration_manage — Mutating page operations: activate_reference_page,
                         activate_working_page, refresh_parameters

  Additional operations:
    GROUP: CALIBRATION_QUERY
      calibration_query   — Read-only state query: get_state

    GROUP: PROPOSED_CALIBRATION
      proposed_calibration_manage — Proposed calibration lifecycle: start, stop, apply, cancel

    GROUP: PAGE_MANAGEMENT
      calibration_page_manage — Page copy operations: copy_working_to_reference,
                                copy_reference_to_working


Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.calibration_service.
"""

from __future__ import annotations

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
        "Starts online calibration on all platforms of the active experiment, so parameters on the "
        "working page can be read and written live. Before calling: platforms are connected; check "
        "controldesk_calibration_query with action='get_state'. If calibration is already started "
        "globally and on every platform, nothing is done and already_started=true. Otherwise a start is "
        "attempted on all platforms, which can succeed on all, some or none: read start_result and "
        "warnings, and check platform states before any retry; do not retry automatically. dry_run=true "
        "reports the global and per-platform states without starting."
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
        "Stops online calibration on all platforms, which can interrupt platform communication, "
        "measurement and recording. Before calling: finish recordings and measurement and resolve pending"
        " proposed calibration changes. A stopped or unknown state blocks the call. The result confirms "
        "the global state only, not each platform's; check controldesk_calibration_query with "
        "action='get_state' and platform states before retrying. dry_run=true previews the state without "
        "stopping."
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
        "Switches all platforms between the reference and working calibration pages, or re-reads "
        "parameter values from the ECUs. Online calibration must be running "
        "(controldesk_calibration_query with action='get_state'). Actions: 'activate_reference_page' — "
        "the ECU's flash baseline, read-only; 'activate_working_page' — the RAM page, where parameter "
        "writes take effect; 'refresh_parameters' — upload all parameter values from the ECUs to "
        "ControlDesk, without writing to them. To select data sets of variable descriptions instead, use "
        "controldesk_variable_data_set_manage."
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
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: CALIBRATION_QUERY ───────────────────────────────────────────────────────
# ── Tool 4 — calibration_query ───────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_calibration_query",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Reads the online calibration state (Started or Stopped) and the proposed calibration state "
        "(Active or Inactive); changes nothing. 'get_state' is the only action. To start or stop, use "
        "controldesk_calibration_start or controldesk_calibration_stop."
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
        "Starts, applies, cancels or stops a proposed calibration session, in which parameter changes are"
        " held back until applied. Actions: 'start' — hold back downloads (online calibration running, "
        "working page active; no-op if already active); 'apply' — write pending changes to the platforms;"
        " 'cancel' — discard pending changes (not ones already applied); 'stop' — end the session. 'stop'"
        " is NOT rollback: the ControlDesk UI applies any pending changes before stopping, so treat "
        "'stop' as possibly applying them; cancel unwanted ones and verify first. 'apply' and 'cancel' do"
        " not end the session. Results include the observed state or null; check state and values before "
        "retrying."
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
        "Copies all values between the working (RAM) and reference (flash) pages of one platform's ECU "
        "(requires platform_name). Actions: 'copy_working_to_reference' — make the tuned values the new "
        "baseline; 'copy_reference_to_working' — revert all live edits to the baseline. Before calling: "
        "online calibration and measurement are stopped (controldesk_calibration_stop, "
        "controldesk_measurement_stop), and the platform stays connected."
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
