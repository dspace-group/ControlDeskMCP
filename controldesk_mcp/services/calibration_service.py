"""Service facade for ControlDesk online calibration operations.

Owns: orchestration of calibration lifecycle over the COM CalibrationManagement
      and ProposedCalibration interfaces.
Calls: com_bridge.dispatch() exclusively — never imports win32com/comtypes.
"""

from __future__ import annotations

from controldesk_mcp import com_bridge
from controldesk_mcp.com_bridge.errors import BridgeError
from controldesk_mcp.config.settings import get_settings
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
    ProposedCalibrationStartInput,
    ProposedCalibrationStartResult,
    ProposedCalibrationStopInput,
    ProposedCalibrationStopResult,
)
from controldesk_mcp.models.envelope_builder import build_envelope
from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.utils.logger import get_logger

_log = get_logger(__name__)


async def start_calibration(
    params: CalibrationStartInput,
) -> CalibrationStartResult | ErrorEnvelope:  # noqa: ARG001
    """Start online calibration on all connected platforms."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.calibration_start,
            app,
            timeout_ms=get_settings().com_state_change_timeout_ms,
        )
        return CalibrationStartResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def dry_run_start_calibration(
    params: CalibrationStartInput,  # noqa: ARG001
) -> DryRunPreviewResult | ErrorEnvelope:
    """Preview calibration_start without starting anything.

    Uses the same read-only state check as calibration_start. It does not validate
    platform readiness, so a start that would be attempted may still fail.
    """
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        check = await com_bridge.dispatch(com_bridge.domains.calibration_com.calibration_start_check, app)
    except BridgeError as exc:
        return build_envelope(exc)
    platforms = check["platforms"]
    current_state = {"calibration_state": check["calibration_state"], "platforms": platforms}
    if check["already_started"]:
        message = (
            "Online calibration is already started globally and on every platform; "
            "StartOnlineCalibration would not be called."
        )
    elif check["calibration_state"] == "Stopped":
        message = (
            "Online calibration is stopped; a start would be attempted. This preview does not validate "
            "platform readiness or guarantee that all platforms will start."
        )
    elif platforms is None:
        message = (
            "Online calibration is started globally, but platform states could not be read; "
            "a start would be attempted. Check individual platform states before proceeding."
        )
    else:
        pending = [p["platform_name"] or "<unnamed>" for p in platforms if p["calibration_state"] != "Started"]
        message = (
            "Online calibration is started globally, but not confirmed on every platform; a start would be "
            f"attempted for all platforms. Not confirmed started: {', '.join(pending) or 'none listed'}."
        )
    return DryRunPreviewResult(
        tool="calibration_start",
        action="start",
        target="online_calibration",
        would_execute=not check["already_started"],
        current_state=current_state,
        message=message,
    )


async def stop_calibration(
    params: CalibrationStopInput,
) -> CalibrationStopResult | ErrorEnvelope:  # noqa: ARG001
    """Stop online calibration on all platforms."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.calibration_stop,
            app,
            timeout_ms=get_settings().com_state_change_timeout_ms,
        )
        return CalibrationStopResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def dry_run_stop_calibration(
    params: CalibrationStopInput,  # noqa: ARG001
) -> DryRunPreviewResult | ErrorEnvelope:
    """Preview calibration_stop using a read-only global and per-platform state check."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        check = await com_bridge.dispatch(com_bridge.domains.calibration_com.calibration_start_check, app)
    except BridgeError as exc:
        return build_envelope(exc)

    calibration_state = check["calibration_state"]
    platforms = check["platforms"]
    would_execute = calibration_state == "Started"
    if not would_execute:
        message = "Online calibration is stopped; StopOnlineCalibration would not be called."
    elif platforms is None:
        message = (
            "Online calibration is started globally, but platform states could not be read; "
            "a stop would be attempted. This preview does not guarantee that all platforms will stop."
        )
    else:
        message = (
            "Online calibration is started globally; a stop would be attempted. "
            "This preview reports platform states but does not guarantee that all platforms will stop."
        )

    return DryRunPreviewResult(
        tool="calibration_stop",
        action="stop",
        target="online_calibration",
        would_execute=would_execute,
        current_state={"calibration_state": calibration_state, "platforms": platforms},
        message=message,
    )


async def activate_reference_page(
    params: CalibrationActivateReferencePageInput,
) -> CalibrationActivateReferencePageResult | ErrorEnvelope:  # noqa: ARG001
    """Switch all platforms to the ECU reference (flash) page."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.calibration_activate_reference_page,
            app,
        )
        return CalibrationActivateReferencePageResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def activate_working_page(  # noqa: ARG001
    params: CalibrationActivateWorkingPageInput,
) -> CalibrationActivateWorkingPageResult | ErrorEnvelope:
    """Switch all platforms back to the ECU working (RAM) page."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.calibration_activate_working_page,
            app,
        )
        return CalibrationActivateWorkingPageResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def refresh_parameters(  # noqa: ARG001
    params: CalibrationRefreshParametersInput,
) -> CalibrationRefreshParametersResult | ErrorEnvelope:
    """Re-upload ECU parameter values to refresh the ControlDesk view."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.calibration_refresh_parameters,
            app,
        )
        return CalibrationRefreshParametersResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def start_proposed_calibration(  # noqa: ARG001
    params: ProposedCalibrationStartInput,
) -> ProposedCalibrationStartResult | ErrorEnvelope:
    """Start a proposed calibration session (staged-write mode)."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.proposed_calibration_start,
            app,
        )
        return ProposedCalibrationStartResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def stop_proposed_calibration(  # noqa: ARG001
    params: ProposedCalibrationStopInput,
) -> ProposedCalibrationStopResult | ErrorEnvelope:
    """Stop proposed calibration session without applying staged changes."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.proposed_calibration_stop,
            app,
        )
        return ProposedCalibrationStopResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def apply_proposed_calibration(  # noqa: ARG001
    params: ProposedCalibrationApplyInput,
) -> ProposedCalibrationApplyResult | ErrorEnvelope:
    """Commit staged proposed calibration changes to the ECU working page."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.proposed_calibration_apply,
            app,
        )
        return ProposedCalibrationApplyResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def cancel_proposed_calibration(
    params: ProposedCalibrationCancelInput,
) -> ProposedCalibrationCancelResult | ErrorEnvelope:  # noqa: ARG001
    """Cancel proposed calibration and revert ECU to pre-session values."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.proposed_calibration_cancel,
            app,
        )
        return ProposedCalibrationCancelResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def get_calibration_state(
    params: CalibrationGetStateInput,
) -> CalibrationGetStateResult | ErrorEnvelope:  # noqa: ARG001
    """Query the current online calibration and proposed calibration state."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.calibration_get_state,
            app,
        )
        return CalibrationGetStateResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def copy_working_page_to_reference(
    params: CalibrationCopyWorkingPageToReferenceInput,
) -> CalibrationCopyWorkingPageToReferenceResult | ErrorEnvelope:
    """Copy the working page contents to the reference page for a specific platform."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.calibration_copy_working_page_to_reference,
            app,
            params.platform_name,
        )
        return CalibrationCopyWorkingPageToReferenceResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)


async def copy_reference_page_to_working(
    params: CalibrationCopyReferencePageToWorkingInput,
) -> CalibrationCopyReferencePageToWorkingResult | ErrorEnvelope:
    """Copy the reference page contents to the working page for a specific platform."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        result = await com_bridge.dispatch(
            com_bridge.domains.calibration_com.calibration_copy_reference_page_to_working,
            app,
            params.platform_name,
        )
        return CalibrationCopyReferencePageToWorkingResult(**result)
    except BridgeError as exc:
        return build_envelope(exc)
