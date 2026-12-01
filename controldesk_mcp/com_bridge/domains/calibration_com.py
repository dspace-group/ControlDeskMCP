"""COM bridge for ControlDesk online calibration operations.

Provides low-level COM interface wrappers for calibration lifecycle management.
All functions run on the STA thread via com_bridge.dispatch().

Calibration operations resolve their COM objects from the current application.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from controldesk_mcp.com_bridge.domains.platform_com import _get_platform
from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeError, BridgeOperationError, BridgePreconditionError
from controldesk_mcp.utils.logger import get_logger

_log = get_logger(__name__)


def _timestamp_utc() -> str:
    """Return current UTC timestamp as ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _current_calibration_management(app: Any) -> Any:
    try:
        return app.CalibrationManagement
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="CalibrationManagement") from exc


def _online_state(mgmt: Any) -> int:
    try:
        raw = mgmt.State
    except Exception as exc:
        raise map_com_error(exc, interface="IXaCalibrationManagement", method="State") from exc
    return _validated_online_state(raw)


def _call_online_calibration(mgmt: Any, method: str) -> Any:
    try:
        return getattr(mgmt, method)()
    except Exception as exc:
        mapped = map_com_error(exc, interface="IXaCalibrationManagement", method=method)
        error = BridgeOperationError(
            f"Online calibration {method} did not return a confirmed result: {mapped}",
            error_code="CALIBRATION_OPERATION_OUTCOME_UNKNOWN",
            hresult=mapped.hresult,
            recovery_hint="Calibration, measurement, or parameter state may have changed. Check state before retrying.",
        )
        error.com_interface, error.com_method = mapped.com_interface, mapped.com_method
        raise error from exc


# ── Tool 1: calibration_start ────────────────────────────────────────────────────


_PLATFORM_CALIBRATION_STATES = {0: "Stopped", 1: "Started"}


def _platform_calibration_states(app: Any) -> list[dict[str, Any]] | None:
    """Return per-platform calibration states, or None if the platforms cannot be enumerated."""
    try:
        platforms = app.ActiveExperiment.Platforms
        count = int(platforms.Count)
    except Exception as exc:  # noqa: BLE001
        _log.warning("Cannot enumerate platforms for calibration state (exception_type=%s)", type(exc).__name__)
        return None
    states = []
    for index in range(count):
        name, state = None, "Unknown"
        try:
            platform = platforms.Item(index)
            name = str(platform.Name)
            raw = platform.CalibrationState
            if isinstance(raw, int) and not isinstance(raw, bool):
                state = _PLATFORM_CALIBRATION_STATES.get(raw, "Unknown")
        except Exception as exc:  # noqa: BLE001
            _log.warning(
                "Cannot read calibration state of platform index %d (exception_type=%s)", index, type(exc).__name__
            )
        states.append({"platform_name": name, "calibration_state": state})
    return states


def calibration_start_check(app: Any) -> dict[str, Any]:
    """Read the state that decides whether calibration_start calls StartOnlineCalibration.

    Per-platform states are read only when the global state is started, because ControlDesk
    can report a global start while individual platforms remain stopped.
    """
    mgmt = _current_calibration_management(app)
    global_started = _online_state(mgmt) == 1
    platforms = _platform_calibration_states(app) if global_started else None
    already_started = (
        global_started and bool(platforms) and all(p["calibration_state"] == "Started" for p in platforms or [])
    )
    return {
        "calibration_state": "Started" if global_started else "Stopped",
        "platforms": platforms,
        "already_started": already_started,
    }


def calibration_start(app: Any) -> dict[str, Any]:
    """Start online calibration on all connected platforms.

    Does not call StartOnlineCalibration when calibration is confirmed started globally
    and on every platform in the active experiment.

    Returns: dict with the reported start outcome and any warnings
    Raises: BridgeOperationError on COM error or an unknown global state
    """
    check = calibration_start_check(app)
    if check["already_started"]:
        return {"started": False, "start_result": None, "already_started": True, "warnings": []}
    mgmt = _current_calibration_management(app)
    raw_result = _call_online_calibration(mgmt, "StartOnlineCalibration")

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
        "already_started": False,
        "warnings": warnings,
    }


# ── Tool 2: calibration_stop ─────────────────────────────────────────────────────


def calibration_stop(app: Any) -> dict[str, Any]:
    """Stop online calibration on all platforms.

    Reports the global state observed after the request.
    """
    mgmt = _current_calibration_management(app)
    if _online_state(mgmt) == 0:
        raise BridgePreconditionError(
            "Online calibration is already stopped; StopOnlineCalibration was not attempted.",
            error_code="CALIBRATION_NOT_RUNNING",
            recovery_hint="Check global and individual platform calibration states before further action.",
        )
    _call_online_calibration(mgmt, "StopOnlineCalibration")
    try:
        state = _online_state(mgmt)
    except BridgeError as exc:
        error = BridgeOperationError(
            f"StopOnlineCalibration returned, but the resulting state could not be read: {exc}",
            error_code="CALIBRATION_OPERATION_OUTCOME_UNKNOWN",
            hresult=exc.hresult,
            recovery_hint="Calibration, measurement, or parameter state may have changed. Check state before retrying.",
        )
        error.com_interface, error.com_method = exc.com_interface, exc.com_method
        raise error from exc
    if state != 0:
        raise BridgeOperationError(
            "StopOnlineCalibration returned, but the global stopped state was not confirmed.",
            error_code="CALIBRATION_OPERATION_OUTCOME_UNKNOWN",
            recovery_hint="Calibration, measurement, or parameter state may still change. Check state before retrying.",
        )
    return {"stopped": True}


# ── Tool 3: calibration_activate_reference_page ──────────────────────────────────


def calibration_activate_reference_page(app: Any) -> dict[str, Any]:
    """Switch all platforms to the ECU reference (flash) page.

    Requires active calibration session.

    Returns: dict with activated=True, page="ReferencePage"
    Raises: BridgeOperationError on COM error
    """
    try:
        mgmt = app.CalibrationManagement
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
    try:
        mgmt = app.CalibrationManagement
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
    try:
        mgmt = app.CalibrationManagement
        mgmt.RefreshConnectedParameters()
        return {"refreshed": True, "timestamp_utc": _timestamp_utc()}
    except Exception as exc:
        raise BridgeOperationError(
            "Failed to refresh calibration parameters. Ensure online calibration is running and ECU is connected.",
        ) from exc


# ── Tools 6–9: proposed calibration ────────────────────────────────────────────


def _current_proposed_calibration(app: Any) -> tuple[Any, Any]:
    mgmt = _current_calibration_management(app)
    try:
        return mgmt, mgmt.ProposedCalibration
    except Exception as exc:
        raise map_com_error(exc, interface="IXaCalibrationManagement", method="ProposedCalibration") from exc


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
        _log.warning(
            "Proposed calibration %s returned, but state could not be verified (error_code=%s)", method, exc.error_code
        )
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
    if _online_state(mgmt) == 0:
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
