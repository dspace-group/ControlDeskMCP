"""COM bridge for ControlDesk online calibration operations.

Provides low-level COM interface wrappers for calibration lifecycle management.
All functions run on the STA thread via com_bridge.dispatch().

Key considerations:
- Persistent ref: IXaCalibrationManagement cached from calibration_start through
  calibration_stop.
- Transient refs: calibration_refresh_parameters re-uses cached management ref.
- Error handling: Raise exceptions for all error conditions; dispatch handles wrapping.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from controldesk_mcp.com_bridge.domains.platform_com import _get_platform
from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeError, BridgeOperationError, BridgePreconditionError
from controldesk_mcp.utils.logger import get_logger

_log = get_logger(__name__)

# ── Persistent COM references ────────────────────────────────────────────────────

_calibration_mgmt: Any = None


def _timestamp_utc() -> str:
    """Return current UTC timestamp as ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ── Tool 1: calibration_start ────────────────────────────────────────────────────


def calibration_start(app: Any) -> dict[str, Any]:
    """Start online calibration on all connected platforms.

    Acquires and caches IXaCalibrationManagement for subsequent calls.

    Returns: dict with the reported start outcome and any warnings
    Raises: BridgeOperationError on COM error
    """
    global _calibration_mgmt
    try:
        _calibration_mgmt = app.CalibrationManagement
        raw_result = _calibration_mgmt.StartOnlineCalibration()
    except Exception as exc:
        _calibration_mgmt = None
        raise BridgeOperationError(
            f"Online calibration start did not return a result: {exc}",
            recovery_hint=("The start may have changed state. Query calibration and platform states before retrying."),
        ) from exc

    results = {0: "All", 1: "AtLeastOne", 2: "NoChange"}
    start_result = results.get(raw_result) if isinstance(raw_result, int) and not isinstance(raw_result, bool) else None
    warnings = []
    if start_result == "AtLeastOne":
        warnings.append(
            "At least one platform started; other platforms may not have. "
            "Check platform states before attempting another start."
        )
    elif start_result == "NoChange":
        warnings.append("No platform state was changed. Check calibration and platform states before another start.")
    elif start_result is None:
        warnings.append(
            f"Start returned an unrecognized result ({raw_result!r}); calibration state may have changed. "
            "Check calibration and platform states before retrying."
        )

    return {
        "started": None if start_result is None else start_result != "NoChange",
        "start_result": start_result,
        "warnings": warnings,
    }


# ── Tool 2: calibration_stop ─────────────────────────────────────────────────────


def calibration_stop(app: Any) -> dict[str, Any]:
    """Stop online calibration on all platforms.

    Uses cached IXaCalibrationManagement and releases it after the call.

    Returns: dict with stopped=True
    Raises: BridgeOperationError on COM error
    """
    global _calibration_mgmt
    try:
        mgmt = _calibration_mgmt or app.CalibrationManagement
        mgmt.StopOnlineCalibration()
        return {"stopped": True}
    except Exception as exc:
        raise BridgeOperationError(
            "Failed to stop online calibration.",
        ) from exc
    finally:
        _calibration_mgmt = None


# ── Tool 3: calibration_activate_reference_page ──────────────────────────────────


def calibration_activate_reference_page(app: Any) -> dict[str, Any]:
    """Switch all platforms to the ECU reference (flash) page.

    Requires active calibration session.

    Returns: dict with activated=True, page="ReferencePage"
    Raises: BridgeOperationError on COM error
    """
    global _calibration_mgmt
    try:
        mgmt = _calibration_mgmt or app.CalibrationManagement
        _calibration_mgmt = mgmt
        mgmt.ActivateReferencePageForSupportingPlatforms()
        return {"activated": True, "page": "ReferencePage"}
    except Exception as exc:
        raise BridgeOperationError(
            "Failed to activate reference page. Ensure online calibration is running.",
        ) from exc


# ── Tool 4: calibration_activate_working_page ────────────────────────────────────


def calibration_activate_working_page(app: Any) -> dict[str, Any]:
    """Switch all platforms back to the ECU working (RAM) page.

    Requires active calibration session.

    Returns: dict with activated=True, page="WorkingPage"
    Raises: BridgeOperationError on COM error
    """
    global _calibration_mgmt
    try:
        mgmt = _calibration_mgmt or app.CalibrationManagement
        _calibration_mgmt = mgmt
        mgmt.ActivateWorkingPageForSupportingPlatforms()
        return {"activated": True, "page": "WorkingPage"}
    except Exception as exc:
        raise BridgeOperationError(
            "Failed to activate working page. Ensure online calibration is running.",
        ) from exc


# ── Tool 5: calibration_refresh_parameters ───────────────────────────────────────


def calibration_refresh_parameters(app: Any) -> dict[str, Any]:
    """Re-upload ECU parameter values to refresh the ControlDesk view.

    Requires active calibration session.

    Returns: dict with refreshed=True, timestamp_utc
    Raises: BridgeOperationError on COM error
    """
    global _calibration_mgmt
    try:
        mgmt = _calibration_mgmt or app.CalibrationManagement
        _calibration_mgmt = mgmt
        mgmt.RefreshConnectedParameters()
        return {"refreshed": True, "timestamp_utc": _timestamp_utc()}
    except Exception as exc:
        raise BridgeOperationError(
            "Failed to refresh calibration parameters. Ensure online calibration is running and ECU is connected.",
        ) from exc


# ── Tools 6–9: proposed calibration ────────────────────────────────────────────


def _current_proposed_calibration(app: Any) -> tuple[Any, Any]:
    interface, member = "IXaApplication", "CalibrationManagement"
    try:
        mgmt = app.CalibrationManagement
        interface, member = "IXaCalibrationManagement", "ProposedCalibration"
        return mgmt, mgmt.ProposedCalibration
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method=member) from exc


def _validated_online_state(raw: Any) -> int:
    if not isinstance(raw, int) or isinstance(raw, bool) or raw not in (0, 1):
        raise BridgeOperationError(
            f"Unrecognized online calibration state: {raw!r}.",
            error_code="CALIBRATION_STATE_UNKNOWN",
            recovery_hint="Verify online calibration state in ControlDesk before performing dependent operations.",
        )
    return raw


def _validated_proposed_state(raw: Any) -> int:
    if not isinstance(raw, int) or isinstance(raw, bool) or raw not in (0, 1):
        raise BridgeOperationError(
            f"Unrecognized proposed calibration state: {raw!r}.",
            error_code="PROPOSED_CALIBRATION_STATE_UNKNOWN",
            recovery_hint="Verify proposed calibration state in ControlDesk before performing dependent operations.",
        )
    return raw


def _proposed_active(proposed: Any) -> bool:
    try:
        raw = proposed.State
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProposedCalibration", method="State") from exc
    return _validated_proposed_state(raw) == 0


def _call_proposed(proposed: Any, method: str) -> None:
    try:
        getattr(proposed, method)()
    except Exception as exc:
        mapped = map_com_error(exc, interface="IXaProposedCalibration", method=method)
        error = BridgeOperationError(
            f"Proposed calibration {method} did not return a confirmed result: {mapped}",
            error_code="PROPOSED_CALIBRATION_OUTCOME_UNKNOWN",
            hresult=mapped.hresult,
            recovery_hint=(
                "The proposed state or parameter values may have changed. Check both in ControlDesk before retrying."
            ),
        )
        error.com_interface, error.com_method = mapped.com_interface, mapped.com_method
        raise error from exc


def _observe_proposed(proposed: Any, method: str, *, expected_active: bool) -> tuple[bool | None, list[str]]:
    try:
        active = _proposed_active(proposed)
    except BridgeError as exc:
        _log.warning("Proposed calibration %s returned, but state could not be verified: %s", method, exc)
        return None, [
            f"{method} returned, but the proposed calibration state could not be verified ({exc.error_code}). "
            "Check state and parameter values before retrying."
        ]
    if active != expected_active:
        return active, [
            f"{method} returned, but proposed calibration was observed "
            f"{'active' if active else 'inactive'}. Check state and parameter values before further action."
        ]
    return active, []


def proposed_calibration_start(app: Any) -> dict[str, Any]:
    """Start proposed calibration, or report its documented already-active no-op."""
    mgmt, proposed = _current_proposed_calibration(app)
    if _proposed_active(proposed):
        return {"started": True, "already_active": True, "proposed_calibration_active": True, "warnings": []}
    try:
        online_state = mgmt.State
    except Exception as exc:
        raise map_com_error(exc, interface="IXaCalibrationManagement", method="State") from exc
    if _validated_online_state(online_state) == 0:
        raise BridgePreconditionError(
            "Online calibration is stopped; proposed calibration was not started.",
            error_code="CALIBRATION_NOT_RUNNING",
            recovery_hint="Start online calibration and verify the working page before starting proposed calibration.",
        )
    _call_proposed(proposed, "Start")
    active, warnings = _observe_proposed(proposed, "Start", expected_active=True)
    return {"started": active, "already_active": False, "proposed_calibration_active": active, "warnings": warnings}


def proposed_calibration_stop(app: Any) -> dict[str, Any]:
    """Stop proposed calibration; pending changes may be applied."""
    _, proposed = _current_proposed_calibration(app)
    if not _proposed_active(proposed):
        return {
            "stopped": True,
            "already_stopped": True,
            "changes_applied": False,
            "proposed_calibration_active": False,
            "warnings": [],
        }
    _call_proposed(proposed, "Stop")
    active, warnings = _observe_proposed(proposed, "Stop", expected_active=False)
    warnings.insert(
        0,
        "Pending changes may have been applied by the Stop request. "
        "The applied values cannot be determined from this result; verify the platform values.",
    )
    return {
        "stopped": None if active is None else not active,
        "already_stopped": False,
        "changes_applied": None,
        "proposed_calibration_active": active,
        "warnings": warnings,
    }


def _change_proposed_values(app: Any, method: str, result_name: str) -> dict[str, Any]:
    _, proposed = _current_proposed_calibration(app)
    if not _proposed_active(proposed):
        raise BridgePreconditionError(
            f"Proposed calibration is stopped; {method} was not attempted.",
            error_code="PROPOSED_CALIBRATION_NOT_ACTIVE",
            recovery_hint="Check proposed calibration state before applying or cancelling changes.",
        )
    _call_proposed(proposed, method)
    active, warnings = _observe_proposed(proposed, method, expected_active=True)
    return {result_name: True, "proposed_calibration_active": active, "warnings": warnings}


def proposed_calibration_apply(app: Any) -> dict[str, Any]:
    """Apply pending changes while leaving proposed calibration active."""
    return _change_proposed_values(app, "Apply", "applied")


def proposed_calibration_cancel(app: Any) -> dict[str, Any]:
    """Discard pending changes without undoing previously applied values."""
    return _change_proposed_values(app, "Cancel", "cancelled")


# ── Cache management ─────────────────────────────────────────────────────────────


def clear_cache() -> None:
    """Clear all cached COM references. Called on shutdown."""
    global _calibration_mgmt
    _calibration_mgmt = None


# ── Tool 10: calibration_get_state ───────────────────────────────────────────────


def calibration_get_state(app: Any) -> dict[str, Any]:
    """Query the current online calibration and proposed calibration state.

    Returns global calibration state from CalibrationManagement.State (0=stopped, 1=started)
    and proposed calibration state from ProposedCalibration.State (0=active, 1=inactive).

    Returns: dict with calibration_state, proposed_calibration_state, raw integer values
    Raises: BridgeOperationError on COM error
    """
    interface, member = "IXaApplication", "CalibrationManagement"
    try:
        mgmt = app.CalibrationManagement
        interface, member = "IXaCalibrationManagement", "State"
        cal_state = mgmt.State
        interface, member = "IXaCalibrationManagement", "ProposedCalibration"
        proposed = mgmt.ProposedCalibration
        interface, member = "IXaProposedCalibration", "State"
        proposed_state = proposed.State
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method=member) from exc

    cal_state = _validated_online_state(cal_state)
    proposed_state = _validated_proposed_state(proposed_state)
    return {
        "calibration_state": "Started" if cal_state == 1 else "Stopped",
        "calibration_state_raw": cal_state,
        "proposed_calibration_state": "Active" if proposed_state == 0 else "Inactive",
        "proposed_calibration_state_raw": proposed_state,
    }


# ── Tool 11: calibration_copy_working_page_to_reference ──────────────────────────


def calibration_copy_working_page_to_reference(app: Any, platform_name: str) -> dict[str, Any]:
    """Copy the working page contents to the reference page for a specific platform.

    This operation saves the current working-page parameter values as the new reference
    baseline. Online calibration and measurement MUST be stopped before calling this function.
    The platform must be connected to the ECU.

    Returns: dict with copied=True, platform_name, source_page, target_page
    Raises: BridgePreconditionError if platform not found; BridgeOperationError on COM error
    """
    plat = _get_platform(app, platform_name)  # raises BridgePreconditionError if not found
    try:
        plat.CopyWorkingPageToReferencePage()
        return {
            "copied": True,
            "platform_name": platform_name,
            "source_page": "WorkingPage",
            "target_page": "ReferencePage",
        }
    except Exception as exc:
        raise BridgeOperationError(
            f"Failed to copy working page to reference page for platform '{platform_name}'. "
            "Ensure online calibration and measurement are stopped and the platform is connected.",
        ) from exc


# ── Tool 12: calibration_copy_reference_page_to_working ──────────────────────────


def calibration_copy_reference_page_to_working(app: Any, platform_name: str) -> dict[str, Any]:
    """Copy the reference page contents to the working page for a specific platform.

    This operation restores the working page to the reference baseline values, reverting
    any live edits made since calibration started. Online calibration and measurement MUST
    be stopped before calling this function. The platform must be connected to the ECU.

    Returns: dict with copied=True, platform_name, source_page, target_page
    Raises: BridgePreconditionError if platform not found; BridgeOperationError on COM error
    """
    plat = _get_platform(app, platform_name)  # raises BridgePreconditionError if not found
    try:
        plat.CopyReferencePageToWorkingPage()
        return {
            "copied": True,
            "platform_name": platform_name,
            "source_page": "ReferencePage",
            "target_page": "WorkingPage",
        }
    except Exception as exc:
        raise BridgeOperationError(
            f"Failed to copy reference page to working page for platform '{platform_name}'. "
            "Ensure online calibration and measurement are stopped and the platform is connected.",
        ) from exc
