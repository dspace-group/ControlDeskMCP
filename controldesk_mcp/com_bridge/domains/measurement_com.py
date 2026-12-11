"""COM bridge for ControlDesk measurement operations.

Provides low-level COM interface wrappers for:
- Signal management (add/remove/list)
- Buffer configuration
- Measurement lifecycle (start/stop/state)
- Trigger rules (create/remove/configure conditions)
- Recordings (list/export/import)
- Bookmarks (add/list/remove)
- On-platform data loggers (list/create/activate/deactivate/start/stop/remove)
- Rasters (add/list/remove)
- Global settings

All functions run on the STA thread via com_bridge.dispatch().

Key considerations:
- _trigger_rules_cache keyed by rule_name (persistent until removed)
"""

from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from typing import Any, Callable

from controldesk_mcp.com_bridge.domains.platform_com import (
    _CONNECTION_STATE_NAME,
    _MEASUREMENT_STATE_NAME,
    _known_state,
)
from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeError, BridgeOperationError, BridgePreconditionError
from controldesk_mcp.utils.logger import get_logger

_log = get_logger(__name__)

# ── Persistent COM references ─────────────────────────────────────────────────

_trigger_rules_cache: dict[str, Any] = {}


def _timestamp_utc() -> str:
    """Return current UTC timestamp as ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ── Tool 1: signal_add ────────────────────────────────────────────────────────


def signal_add(app: Any, connection_path: str) -> dict[str, Any]:
    """Add a signal to the measurement configuration.

    Returns: dict with added=True and signal metadata
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        config = mdm.MeasurementConfiguration
        signals = config.Signals
        signal = signals.Add(connection_path)

        return {
            "added": True,
            "connection_path": connection_path,
            "variable_name": str(signal.VariableName),
            "platform_name": str(signal.PlatformName),
            "raster_name": str(signal.RasterName),
            "is_connected": bool(signal.IsConnected),
            "active": bool(signal.Active),
            "recording_enabled": bool(signal.RecordingEnabled),
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception:
        raise BridgeOperationError(
            f"Failed to add signal '{connection_path}'. Variable may not exist or platform may not be connected."
        )


# ── Tool 2: signal_remove ─────────────────────────────────────────────────────


def signal_remove(app: Any, connection_path: str) -> dict[str, Any]:
    """Remove a signal from the measurement configuration.

    Returns: dict with removed=True and connection_path
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        config = mdm.MeasurementConfiguration
        signals = config.Signals
        signal = signals.Item(connection_path)
        signals.Remove(signal)

        return {
            "removed": True,
            "connection_path": connection_path,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception:
        raise BridgeOperationError(
            f"Failed to remove signal '{connection_path}'. Ensure measurement is stopped and the signal exists."
        )


# ── Tool 3: list_signals ──────────────────────────────────────────────────────


def list_signals(app: Any) -> dict[str, Any]:
    """List all configured signals in the measurement configuration.

    Returns: dict with total_count and signals array
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        config = mdm.MeasurementConfiguration
        signals = config.Signals

        signals_list = []
        for i in range(signals.Count):
            sig = signals.Item(i)
            if sig:
                signals_list.append(
                    {
                        "connection_path": str(sig.Identifier.Path),
                        "variable_name": str(sig.VariableName),
                        "platform_name": str(sig.PlatformName),
                        "raster_name": str(sig.RasterName),
                        "is_connected": bool(sig.IsConnected),
                        "active": bool(sig.Active),
                        "recording_enabled": bool(sig.RecordingEnabled),
                    }
                )

        return {
            "total_count": len(signals_list),
            "signals": signals_list,
        }
    except Exception:
        raise BridgeOperationError("Failed to enumerate measurement signals. Ensure online calibration is running.")


# ── Tool 4: configure_buffer ──────────────────────────────────────────────────


def configure_buffer(
    app: Any,
    buffer_size_seconds: float,
    warning_enabled: bool = False,
    warning_time_seconds: float = 3.0,
) -> dict[str, Any]:
    """Configure the measurement ring buffer.

    Returns: dict with configured=True and buffer settings
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        config = mdm.MeasurementConfiguration
        buffer = config.Buffer
        buffer.Size = buffer_size_seconds
        buffer.WarningEnabled = warning_enabled
        if warning_enabled:
            buffer.WarningTime = warning_time_seconds

        return {
            "configured": True,
            "buffer_size_seconds": buffer_size_seconds,
            "warning_enabled": warning_enabled,
            "warning_time_seconds": warning_time_seconds,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception:
        raise BridgeOperationError("Failed to configure measurement buffer. Ensure measurement is stopped.")


# ── Tool 5: get_configuration ─────────────────────────────────────────────────


def get_configuration(app: Any) -> dict[str, Any]:
    """Get current measurement configuration state.

    Returns: dict with buffer, signal_count, signals, platforms_connected
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaApplication", "MeasurementDataManagement") from exc

    try:
        config = mdm.MeasurementConfiguration
    except Exception as exc:
        raise _measurement_configuration_com_error(
            exc, "IXaMeasurementDataManagement", "MeasurementConfiguration"
        ) from exc

    try:
        buffer = config.Buffer
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaMeasurementConfiguration", "Buffer") from exc

    try:
        signals = config.Signals
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaMeasurementConfiguration", "Signals") from exc

    try:
        signals_summary = []
        for i in range(int(signals.Count)):
            sig = signals.Item(i)
            if sig:
                signals_summary.append(
                    {
                        "connection_path": str(sig.Identifier.Path),
                        "platform_name": str(sig.PlatformName),
                        "raster_name": str(sig.RasterName),
                    }
                )
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaMeasurementSignals", "Enumerate") from exc

    try:
        platforms_collection = config.Platforms
        platforms = []
        for i in range(int(platforms_collection.Count)):
            p = platforms_collection.Item(i)
            if p:
                platforms.append(str(p.Name))
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaMeasurementConfiguration", "Platforms") from exc

    try:
        return {
            "buffer": {
                "size_seconds": float(buffer.Size),
                "warning_enabled": bool(buffer.WarningEnabled),
                "warning_time_seconds": float(buffer.WarningTime),
            },
            "signal_count": len(signals_summary),
            "signals": signals_summary,
            "platforms_connected": platforms,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaMeasurementConfiguration", "Buffer") from exc


# ── Tools 6–8: measurement lifecycle ──────────────────────────────────────────


def _measurement_state_com_error(exc: Exception, interface: str, method: str) -> BridgeError:
    _log.warning("Measurement state query failed on %s.%s (exception_type=%s)", interface, method, type(exc).__name__)
    error = map_com_error(exc, interface=interface, method=method)
    if error.error_code == "BRIDGE_UNKNOWN":
        error.recovery_hint = "Inspect the reported COM error and ControlDesk version before retrying."
    error.com_interface = interface
    error.com_method = method
    return error


def _current_measurement_management(app: Any) -> Any:
    try:
        return app.MeasurementDataManagement
    except Exception as exc:
        raise _measurement_state_com_error(exc, "IXaApplication", "MeasurementDataManagement") from exc


def _is_measuring(mdm: Any) -> bool:
    try:
        state_val = mdm.IsMeasuring
    except Exception as exc:
        raise _measurement_state_com_error(exc, "IXaMeasurementDataManagement", "IsMeasuring") from exc

    if isinstance(state_val, bool):
        return state_val
    if type(state_val) is int and state_val in (0, 1, -1):
        # COM Boolean true can be represented as -1; some wrappers use 1.
        return state_val != 0
    raise BridgeOperationError(
        f"Unrecognized IsMeasuring value: {state_val!r}; expected a Boolean.",
        error_code="MEASUREMENT_STATE_UNKNOWN",
        recovery_hint="Verify measurement state in ControlDesk before performing dependent operations.",
    )


def is_measurement_running(app: Any) -> bool:
    """Return whether global measurement is running."""
    return _is_measuring(_current_measurement_management(app))


def _change_measurement_state(
    mdm: Any,
    *,
    start: bool,
    precondition_check: Callable[[], None] | None = None,
) -> None:
    method = "Start" if start else "Stop"
    if _is_measuring(mdm) == start:
        raise BridgePreconditionError(
            f"Measurement is already {'running' if start else 'stopped'}; {method} was not attempted.",
            error_code="MEASUREMENT_ALREADY_RUNNING" if start else "MEASUREMENT_NOT_RUNNING",
            recovery_hint="Check measurement, platform, and recorder states before taking further action.",
        )
    if precondition_check is not None:
        precondition_check()

    recovery = (
        "Measurement, calibration, or recording state may have changed or may still change. "
        "Inspect those states in ControlDesk before retrying."
    )
    try:
        getattr(mdm, method)()
    except Exception as exc:
        mapped = map_com_error(exc, interface="IXaMeasurementDataManagement", method=method)
        error = BridgeOperationError(
            f"Measurement {method} did not return a confirmed result: {mapped}",
            error_code="MEASUREMENT_OPERATION_OUTCOME_UNKNOWN",
            recovery_hint=recovery,
            hresult=mapped.hresult,
        )
        error.com_interface, error.com_method = mapped.com_interface, mapped.com_method
        raise error from exc

    try:
        observed = _is_measuring(mdm)
    except BridgeError as exc:
        error = BridgeOperationError(
            f"Measurement {method} returned, but the resulting state could not be read: {exc}",
            error_code="MEASUREMENT_OPERATION_OUTCOME_UNKNOWN",
            recovery_hint=recovery,
            hresult=exc.hresult,
        )
        error.com_interface, error.com_method = exc.com_interface, exc.com_method
        raise error from exc
    if observed != start:
        raise BridgeOperationError(
            f"Measurement {method} returned, but the requested state was not confirmed.",
            error_code="MEASUREMENT_OPERATION_OUTCOME_UNKNOWN",
            recovery_hint=recovery,
        )


def _check_measurement_start_preconditions(app: Any, mdm: Any) -> None:
    try:
        configuration = mdm.MeasurementConfiguration
    except Exception as exc:
        raise _measurement_configuration_com_error(
            exc, "IXaMeasurementDataManagement", "MeasurementConfiguration"
        ) from exc

    try:
        signals = configuration.Signals
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaMeasurementConfiguration", "Signals") from exc

    try:
        signal_count = signals.Count
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaMeasurementSignals", "Count") from exc

    if type(signal_count) is not int or signal_count < 0:
        raise BridgePreconditionError(
            f"Cannot establish the measurement signal count; Start was not attempted (count={signal_count!r}).",
            error_code="MEASUREMENT_CONFIGURATION_UNKNOWN",
            recovery_hint="Query the measurement configuration and signal list in ControlDesk before starting.",
        )
    if signal_count == 0:
        raise BridgePreconditionError(
            "The measurement signal list is empty; Start was not attempted.",
            error_code="MEASUREMENT_SIGNAL_LIST_EMPTY",
            recovery_hint="Add at least one signal to the measurement signal list, then retry.",
        )

    try:
        experiment = app.ActiveExperiment
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaApplication", "ActiveExperiment") from exc

    if experiment is None:
        raise BridgePreconditionError(
            "There is no active experiment; Start was not attempted.",
            error_code="MEASUREMENT_PLATFORM_STATE_UNKNOWN",
            recovery_hint="Activate an experiment, then query its platform list before starting.",
        )

    try:
        platforms = experiment.Platforms
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaActiveExperiment", "Platforms") from exc

    try:
        platform_count = platforms.Count
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaExperimentPlatforms", "Count") from exc

    if type(platform_count) is not int or platform_count < 0:
        raise BridgePreconditionError(
            f"Cannot establish the active experiment platform count; Start was not attempted "
            f"(count={platform_count!r}).",
            error_code="MEASUREMENT_PLATFORM_STATE_UNKNOWN",
            recovery_hint="Query the active experiment's platform list and connection states before starting.",
        )
    if platform_count == 0:
        raise BridgePreconditionError(
            "The active experiment has no platforms; Start was not attempted.",
            error_code="MEASUREMENT_PLATFORM_NOT_CONNECTED",
            recovery_hint="Connect the hardware or load the corresponding VPU, then retry.",
        )

    disconnected: list[str] = []
    for index in range(platform_count):
        try:
            platform = platforms.Item(index)
        except Exception as exc:
            raise _measurement_configuration_com_error(exc, "IXaExperimentPlatforms", "Item") from exc

        try:
            name = platform.Name
        except Exception as exc:
            raise _measurement_configuration_com_error(exc, "IXaExperimentPlatform", "Name") from exc

        if not isinstance(name, str) or not name:
            raise BridgePreconditionError(
                f"Cannot establish the name of experiment platform at index {index}; Start was not attempted.",
                error_code="MEASUREMENT_PLATFORM_STATE_UNKNOWN",
                recovery_hint="Query the active experiment's platform list before starting.",
            )

        try:
            raw_state = platform.ConnectionState
        except Exception as exc:
            raise _measurement_configuration_com_error(exc, "IXaExperimentPlatform", "ConnectionState") from exc

        state = _known_state(raw_state, _CONNECTION_STATE_NAME)
        if state is None:
            raise BridgePreconditionError(
                f"Cannot establish the connection state of platform '{name}'; Start was not attempted.",
                error_code="MEASUREMENT_PLATFORM_STATE_UNKNOWN",
                recovery_hint="Query the platform connection state in ControlDesk before starting.",
            )
        if state != "Connected":
            disconnected.append(name)

    if disconnected:
        names = ", ".join(disconnected)
        raise BridgePreconditionError(
            f"Experiment platforms are not connected ({names}); Start was not attempted.",
            error_code="MEASUREMENT_PLATFORM_NOT_CONNECTED",
            recovery_hint=(
                "Connect each platform's hardware or load its VPU in VEOS. "
                "The MCP tool cannot confirm ControlDesk's partial-readiness dialog."
            ),
        )


def _measuring_platforms(app: Any) -> tuple[list[str] | None, list[str]]:
    measuring: list[str] = []
    stopped: list[str] = []
    try:
        platforms = app.ActiveExperiment.Platforms
        count = platforms.Count
        if type(count) is not int or count < 0:
            raise ValueError(f"Unrecognized platform count: {count!r}.")
        for index in range(count):
            platform = platforms.Item(index)
            name = platform.Name
            if not isinstance(name, str) or not name:
                raise ValueError(f"Platform at index {index} has no readable name.")
            state = _known_state(platform.MeasurementState, _MEASUREMENT_STATE_NAME)
            if state is None:
                raise ValueError(f"Measurement state of platform '{name}' is unrecognized.")
            (measuring if state == "Running" else stopped).append(name)
    except Exception as exc:
        _log.warning("Could not verify platform measurement states after Start (exception_type=%s)", type(exc).__name__)
        return None, [
            "Measurement was observed running, but individual platform states could not be verified. "
            "Query platform states; do not retry Start solely because this list is unavailable."
        ]
    warnings = []
    if stopped:
        warnings.append(
            f"These platforms were not measuring when checked: {', '.join(stopped)}. "
            "Query platform states before attempting another start."
        )
    return measuring, warnings


def start_measurement(app: Any) -> dict[str, Any]:
    """Request measurement and report observed global and individual platform states."""
    mdm = _current_measurement_management(app)
    _change_measurement_state(
        mdm,
        start=True,
        precondition_check=lambda: _check_measurement_start_preconditions(app, mdm),
    )
    platforms, warnings = _measuring_platforms(app)
    return {
        "started": True,
        "platforms_measuring": platforms,
        "warnings": warnings,
        "timestamp_utc": _timestamp_utc(),
    }


def stop_measurement(app: Any) -> dict[str, Any]:
    """Request measurement stop and confirm the observed global state."""
    mdm = _current_measurement_management(app)
    _change_measurement_state(mdm, start=False)
    return {"stopped": True, "timestamp_utc": _timestamp_utc()}


def preview_start_measurement(app: Any) -> dict[str, Any]:
    """Run start_measurement's read-only checks without calling Start."""
    mdm = _current_measurement_management(app)
    if _is_measuring(mdm):
        return {
            "measuring": True,
            "would_execute": False,
            "blocked_by": "MEASUREMENT_ALREADY_RUNNING",
            "message": "Measurement is already running; Start would not be called.",
        }
    try:
        _check_measurement_start_preconditions(app, mdm)
    except BridgePreconditionError as exc:
        return {
            "measuring": False,
            "would_execute": False,
            "blocked_by": exc.error_code,
            "message": str(exc).replace("Start was not attempted", "Start would not be called"),
        }
    return {
        "measuring": False,
        "would_execute": True,
        "blocked_by": None,
        "message": (
            "Measurement is stopped, the signal list is not empty, and every platform reports Connected; "
            "Start would be called. ControlDesk may still show dialogs or start online calibration."
        ),
    }


def preview_stop_measurement(app: Any) -> dict[str, Any]:
    """Run stop_measurement's read-only state check without calling Stop."""
    measuring = _is_measuring(_current_measurement_management(app))
    return {
        "measuring": measuring,
        "would_execute": measuring,
        "blocked_by": None if measuring else "MEASUREMENT_NOT_RUNNING",
        "message": (
            "Measurement is running; Stop would be called. Stop and verify recorders first."
            if measuring
            else "Measurement is stopped; Stop would not be called."
        ),
    }


def _measurement_configuration_com_error(exc: Exception, interface: str, method: str) -> BridgeError:
    _log.warning(
        "Measurement configuration query failed on %s.%s (exception_type=%s)", interface, method, type(exc).__name__
    )
    error = map_com_error(exc, interface=interface, method=method)
    if error.error_code == "BRIDGE_UNKNOWN":
        error.recovery_hint = "Inspect the reported COM error and ControlDesk version before retrying."
    error.com_interface = interface
    error.com_method = method
    return error


def get_measurement_state(app: Any) -> dict[str, Any]:
    """Query current measurement state (transient lookup).

    Returns: dict with state, is_measuring, timestamp_utc
    Raises: BridgeError on COM error or an unrecognized state
    """
    is_measuring = _is_measuring(_current_measurement_management(app))
    return {
        "state": "Measuring" if is_measuring else "NotMeasuring",
        "is_measuring": is_measuring,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 9: create_trigger_rule ───────────────────────────────────────────────


def create_trigger_rule(
    app: Any,
    rule_name: str,
    expression: str,
    signal_mappings: dict[str, str],
) -> dict[str, Any]:
    """Create a trigger rule and cache it for later condition assignment.

    Returns: dict with created=True, rule_name, expression, mappings, enabled
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        trigger_rules = mdm.TriggerRules
        rule = trigger_rules.Add(rule_name)

        # Configure expression
        rule.Expression = expression

        # Add signal mappings
        for alias, path in signal_mappings.items():
            rule.SignalMappings.Add(alias, path)

        # Cache the rule for later assignment
        _trigger_rules_cache[rule_name] = rule

        return {
            "created": True,
            "rule_name": rule_name,
            "expression": expression,
            "mappings": signal_mappings,
            "enabled": True,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception:
        raise BridgeOperationError(
            f"Failed to create trigger rule '{rule_name}'. "
            f"Ensure all signals in mappings exist in measurement configuration "
            f"and expression is valid."
        )


# ── Tool 10: remove_trigger_rule ──────────────────────────────────────────────


def remove_trigger_rule(app: Any, rule_name: str) -> dict[str, Any]:
    """Remove a trigger rule.

    Returns: dict with removed=True, rule_name
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        trigger_rules = mdm.TriggerRules
        rule = trigger_rules.Item(rule_name)
        trigger_rules.Remove(rule)

        _trigger_rules_cache.pop(rule_name, None)

        return {
            "removed": True,
            "rule_name": rule_name,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception:
        raise BridgeOperationError(
            f"Failed to remove trigger rule '{rule_name}'. "
            f"Rule may not exist or may still be attached to a recorder condition."
        )


# ── Tool 11: configure_time_limit_condition ───────────────────────────────────


# Enums.StopConditionType in the ControlDesk automation interface.
_STOP_CONDITION_TYPE_NAMES = {0: "TimeLimit", 1: "Trigger"}
_STOP_CONDITION_TYPE_TIME_LIMIT = 0


def _read_stop_condition(stop_condition: Any) -> dict[str, Any]:
    raw_type = stop_condition.Type
    return {
        "enabled": bool(stop_condition.Enabled),
        "condition_type": _STOP_CONDITION_TYPE_NAMES.get(raw_type, str(raw_type)),
        "time_limit_seconds": float(stop_condition.TimeLimit),
    }


def _read_start_condition(start_condition: Any) -> dict[str, Any]:
    def read_property(property_name: str) -> Any:
        try:
            return getattr(start_condition, property_name)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaStartCondition", method=property_name) from exc

    trigger = read_property("Trigger")
    if trigger is None:
        trigger_rule_name = None
    else:
        try:
            trigger_rule_name = str(trigger.Name)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaTriggerRule", method="Name") from exc

    return {
        "enabled": bool(read_property("Enabled")),
        "trigger_rule_name": trigger_rule_name,
        "trigger_delay_seconds": float(read_property("TriggerDelay")),
        "recording_cycles": int(read_property("RecordingCycles")),
    }


def get_stop_condition(app: Any) -> dict[str, Any]:
    """Read the main recorder start and stop conditions without changing them."""
    try:
        main_recorder = app.MeasurementDataManagement.MainRecorder
        if main_recorder is None:
            raise BridgeOperationError("Main recorder is unavailable for the active ControlDesk target.")
        stop_snapshot = _read_stop_condition(main_recorder.StopCondition)
    except BridgeError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaStopCondition", method="") from exc

    try:
        start_snapshot = _read_start_condition(main_recorder.StartCondition)
    except BridgeError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMainRecorder", method="StartCondition") from exc

    return {**stop_snapshot, "start_condition": start_snapshot}


def configure_time_limit_condition(
    app: Any,
    enabled: bool,
    time_limit_seconds: float,
) -> dict[str, Any]:
    """Configure the time-limit stop condition on the main recorder.

    ControlDesk evaluates the condition only when the recorder is started with
    ``WithTrigger=True``. The time limit is written whether the condition is
    enabled or disabled; the type is changed only when enabling, so disabling
    preserves an existing trigger-based condition.

    Returns: dict with the settings read back after writing and the previous settings
    Raises: BridgeOperationError on COM error; non-retryable when a write may have taken effect
    """
    try:
        stop_condition = app.MeasurementDataManagement.MainRecorder.StopCondition
        previous = _read_stop_condition(stop_condition)
    except Exception as exc:
        mapped = map_com_error(exc, interface="IXaStopCondition", method="")
        raise BridgeOperationError(
            f"Failed to read the main recorder stop condition: {mapped}",
            hresult=mapped.hresult,
        ) from exc

    try:
        if enabled:
            stop_condition.Type = _STOP_CONDITION_TYPE_TIME_LIMIT
        stop_condition.TimeLimit = time_limit_seconds
        stop_condition.Enabled = enabled
        configured = _read_stop_condition(stop_condition)
    except Exception as exc:
        mapped = map_com_error(exc, interface="IXaStopCondition", method="")
        raise BridgeOperationError(
            f"Time-limit stop condition may have been partially configured or could not be verified: {mapped}",
            error_code="RECORDER_STOP_CONDITION_OUTCOME_UNKNOWN",
            recovery_hint=(
                "The stop condition may have changed. Ensure the recorder is idle, inspect the "
                f"stop condition, and restore the previous settings if needed: {previous}."
            ),
            retryable=False,
            hresult=mapped.hresult,
        ) from exc

    return {
        "configured": True,
        **configured,
        "previous": previous,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 12: configure_trigger_based_condition ────────────────────────────────


def configure_trigger_based_condition(
    app: Any,
    condition_type: str,
    rule_name: str,
    enabled: bool = True,
    trigger_delay_seconds: float = 0.0,
    recording_cycles: int = 1,
) -> dict[str, Any]:
    """Attach a trigger rule to recorder start/stop condition.

    Returns: dict with configured=True and condition details
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        recorder = mdm.MainRecorder

        # Resolve the cached trigger rule
        rule = _trigger_rules_cache.get(rule_name)
        if rule is None:
            rule = mdm.TriggerRules.Item(rule_name)

        if condition_type == "start":
            condition = recorder.StartCondition
            condition.Enabled = enabled
            condition.Trigger = rule
            condition.TriggerDelay = trigger_delay_seconds
            condition.RecordingCycles = recording_cycles
        else:
            condition = recorder.StopCondition
            condition.Enabled = enabled
            condition.Type = "Trigger"
            condition.Trigger = rule

        return {
            "configured": True,
            "condition_type": condition_type,
            "rule_name": rule_name,
            "enabled": enabled,
            "trigger_delay_seconds": trigger_delay_seconds,
            "recording_cycles": recording_cycles,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception:
        raise BridgeOperationError(
            f"Failed to configure trigger-based condition. "
            f"Ensure recording is stopped and the trigger rule '{rule_name}' exists."
        )


# ── Tool 13: list_recordings ──────────────────────────────────────────────────


def list_recordings(app: Any) -> dict[str, Any]:
    """List opened recordings in the measurement data pool.

    Returns: dict with total_count and recordings array
    Raises: BridgeError on COM error or unavailable collection items
    """
    interface, member = "IXaApplication", "MeasurementDataManagement"
    try:
        mdm = app.MeasurementDataManagement
        interface, member = "IXaMeasurementDataManagement", "Measurements"
        measurements = mdm.Measurements
        interface, member = "IXaMeasurements", "Count"
        count = int(measurements.Count)

        recordings_list = []
        for i in range(count):
            interface, member = "IXaMeasurements", "Item"
            m = measurements.Item(i)
            if m is None:
                raise BridgeOperationError(f"Measurement at index {i} is unavailable.")

            interface, member = "IXaMeasurement", "Signals"
            identifiers = m.Signals
            interface, member = "IXaMeasurementSignalIdentifiers", "Count"
            signal_count = int(identifiers.Count)
            sig_paths = []
            for j in range(signal_count):
                interface, member = "IXaMeasurementSignalIdentifiers", "Item"
                identifier = identifiers.Item(j)
                if identifier is None:
                    raise BridgeOperationError(f"Signal identifier at index {j} in measurement {i} is unavailable.")
                interface, member = "IXaVariableIdentifier", "Path"
                sig_paths.append(str(identifier.Path))

            interface, member = "IXaMeasurement", "FileName"
            filename = str(m.FileName)
            interface, member = "IXaMeasurement", "RecordingDateTime"
            recording_date_time = str(m.RecordingDateTime)
            interface, member = "IXaMeasurement", "Length"
            length = float(m.Length)
            recordings_list.append(
                {
                    "index": i,
                    "filename": filename,
                    "recording_date_time": recording_date_time,
                    "length_seconds": length,
                    "signal_count": len(sig_paths),
                    "signals": sig_paths,
                }
            )

        return {
            "total_count": len(recordings_list),
            "recordings": recordings_list,
        }
    except BridgeError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method=member) from exc


# ── Tool 14: export_recording ─────────────────────────────────────────────────


def export_recording(
    app: Any,
    recording_index: int,
    export_path: str,
    overwrite_existing: bool = True,
) -> dict[str, Any]:
    """Export a recording from the data pool to an external MF4 file.

    Returns: dict with exported=True, export_path
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        measurements = mdm.Measurements
        recording = measurements.Item(recording_index)
        recording.Export(export_path, overwrite_existing)

        import os

        file_size = 0
        try:
            file_size = os.path.getsize(export_path)
        except Exception:
            pass

        return {
            "exported": True,
            "export_path": export_path,
            "file_size_bytes": file_size,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception:
        raise BridgeOperationError(
            f"Failed to export recording at index {recording_index} to '{export_path}'. "
            f"Ensure the recording exists and the destination directory is writable."
        )


# ── Tool 15: import_recording ─────────────────────────────────────────────────


def import_recording(app: Any, import_path: str) -> dict[str, Any]:
    """Import a recording file into the measurement data pool.

    Returns: dict with imported=True, import_path, new_recording_index
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        measurements = mdm.Measurements
        measurements.Load(import_path)
        count_after = measurements.Count

        import os

        filename = os.path.basename(import_path)

        return {
            "imported": True,
            "import_path": import_path,
            "new_recording_index": count_after - 1,
            "filename": filename,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception:
        raise BridgeOperationError(
            f"Failed to import recording from '{import_path}'. Ensure the file exists and is a valid MF4 recording."
        )


# ── Tool 16: add_bookmark ─────────────────────────────────────────────────────


def add_bookmark(app: Any, title: str, description: str = "") -> dict[str, Any]:
    """Add a bookmark to the current live measurement.

    Returns: dict with added=True, title, description, timestamps
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        current_measurement = mdm.CurrentMeasurement
        bookmarks = current_measurement.Bookmarks
        bookmarks.AddNow(title, description)

        ts = _timestamp_utc()
        return {
            "added": True,
            "title": title,
            "description": description,
            "timestamp_utc": ts,
            "bookmark_timestamp": ts,
        }
    except Exception:
        raise BridgeOperationError("Failed to add bookmark. Ensure measurement is currently running.")


# ── Tool 17: list_bookmarks ───────────────────────────────────────────────────


def list_bookmarks(app: Any, recording_index: int) -> dict[str, Any]:
    """List all bookmarks in a recording.

    Returns: dict with recording_index, total_bookmarks, bookmarks array
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        recording = mdm.Measurements.Item(recording_index)
        bookmarks = recording.Bookmarks

        bookmarks_list = []
        for i in range(bookmarks.Count):
            bm = bookmarks.Item(i)
            if bm:
                bookmarks_list.append(
                    {
                        "title": str(bm.Title),
                        "description": str(bm.Description),
                        "timestamp_seconds": float(bm.Timestamp),
                    }
                )

        return {
            "recording_index": recording_index,
            "total_bookmarks": len(bookmarks_list),
            "bookmarks": bookmarks_list,
        }
    except Exception:
        raise BridgeOperationError(
            f"Failed to list bookmarks for recording at index {recording_index}. Ensure the recording exists."
        )


# ── Tools 18–23: on-platform data loggers ─────────────────────────────────────
#
# Documented object model: MeasurementConfiguration.DataLoggingPlatforms
# (IXaDataLoggerPlatforms) -> Item(name).DataLoggers (IXaDataLoggers) ->
# IXaDataLogger. Loggers have no file or format properties; output is written
# on the platform.

_DATA_LOGGER_ACTIONS: dict[str, str] = {
    "activate": "Activate",
    "deactivate": "Deactivate",
    "start": "Start",
    "stop": "Stop",
    "remove": "Remove",
}


def _read_bool(value: Any) -> bool:
    if type(value) is not bool:
        raise ValueError("Expected a boolean data logger property")
    return value


def _read_count(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Invalid data logging collection count")
    return value


def _data_logging_platforms(app: Any) -> Any:
    interface, method = "IXaApplication", "MeasurementDataManagement"
    try:
        mdm = app.MeasurementDataManagement
        interface, method = "IXaMeasurementDataManagement", "MeasurementConfiguration"
        config = mdm.MeasurementConfiguration
        interface, method = "IXaMeasurementConfiguration", "DataLoggingPlatforms"
        return config.DataLoggingPlatforms
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, interface, method) from exc


def _logger_info(platform_name: str, logger: Any) -> dict[str, Any]:
    interface = "IXaDataLogger"
    method = "Name"
    try:
        name = str(logger.Name)
        method = "GUID"
        guid = str(logger.GUID)
        method = "IsActive"
        is_active = _read_bool(logger.IsActive)
        method = "IsKnown"
        is_known = _read_bool(logger.IsKnown)
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, interface, method) from exc
    return {
        "platform_name": platform_name,
        "logger_name": name,
        "guid": guid,
        "is_active": is_active,
        "is_known": is_known,
    }


def _resolve_data_loggers(app: Any, platform_name: str) -> Any:
    platforms = _data_logging_platforms(app)
    interface, method = "IXaDataLoggerPlatforms", "Contains"
    try:
        found = _read_bool(platforms.Contains(platform_name))
        if found:
            interface, method = "IXaDataLoggerPlatforms", "Item"
            platform = platforms.Item(platform_name)
            interface, method = "IXaDataLoggerPlatform", "DataLoggers"
            return platform.DataLoggers
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, interface, method) from exc
    raise BridgePreconditionError(
        f"No data-logging platform named '{platform_name}' exists in the active experiment.",
        error_code="DATA_LOGGER_PLATFORM_NOT_FOUND",
        recovery_hint=(
            "Call action='list' to see data-logging platforms. Only MicroAutoBox III, MicroLabBox II, "
            "and SCALEXIO DS6001 platforms support on-platform data logging."
        ),
    )


def _resolve_data_logger(loggers: Any, platform_name: str, logger_name: str) -> Any:
    interface, method = "IXaDataLoggers", "Contains"
    try:
        found = _read_bool(loggers.Contains(logger_name))
        if found:
            interface, method = "IXaDataLoggers", "Item"
            return loggers.Item(logger_name)
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, interface, method) from exc
    raise BridgePreconditionError(
        f"Platform '{platform_name}' has no data logger named '{logger_name}'.",
        error_code="DATA_LOGGER_NOT_FOUND",
        recovery_hint="Call action='list' with this platform_name to see its data loggers.",
    )


def _data_logger_outcome_unknown(action: str, platform_name: str, logger_name: str) -> BridgeOperationError:
    return BridgeOperationError(
        f"Data logger '{logger_name}' on '{platform_name}': {action} failed after the request was sent.",
        error_code="DATA_LOGGER_OPERATION_OUTCOME_UNKNOWN",
        retryable=False,
        recovery_hint=(
            "The change may have taken effect. Call action='list' with this platform_name "
            "to check the logger before retrying."
        ),
    )


def list_data_loggers(app: Any, platform_name: str | None = None) -> dict[str, Any]:
    """List on-platform data loggers for all data-logging platforms or one platform.

    Returns: dict with total_platforms, total_loggers, and loggers
    Raises: BridgeError on COM error or when the requested platform does not exist
    """
    loggers_list: list[dict[str, Any]] = []
    if platform_name is not None:
        platform_entries = [(platform_name, _resolve_data_loggers(app, platform_name))]
    else:
        platforms = _data_logging_platforms(app)
        platform_entries = []
        interface, method = "IXaDataLoggerPlatforms", "Count"
        try:
            for i in range(_read_count(platforms.Count)):
                interface, method = "IXaDataLoggerPlatforms", "Item"
                platform = platforms.Item(i)
                interface, method = "IXaDataLoggerPlatform", "Name"
                name = str(platform.Name)
                interface, method = "IXaDataLoggerPlatform", "DataLoggers"
                platform_entries.append((name, platform.DataLoggers))
        except Exception as exc:
            raise _measurement_configuration_com_error(exc, interface, method) from exc

    for name, loggers in platform_entries:
        interface, method = "IXaDataLoggers", "Count"
        try:
            items = []
            for j in range(_read_count(loggers.Count)):
                interface, method = "IXaDataLoggers", "Item"
                items.append(loggers.Item(j))
        except Exception as exc:
            raise _measurement_configuration_com_error(exc, interface, method) from exc
        loggers_list.extend(_logger_info(name, logger) for logger in items)

    return {
        "total_platforms": len(platform_entries),
        "total_loggers": len(loggers_list),
        "loggers": loggers_list,
    }


def create_data_logger(app: Any, platform_name: str, logger_name: str) -> dict[str, Any]:
    """Create an on-platform data logger with IXaDataLoggers.Add.

    Returns: dict with created=True, logger info, and timestamp_utc
    Raises: BridgePreconditionError when the platform is missing or the name exists;
        non-retryable BridgeOperationError when Add may have taken effect
    """
    loggers = _resolve_data_loggers(app, platform_name)
    try:
        exists = _read_bool(loggers.Contains(logger_name))
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, "IXaDataLoggers", "Contains") from exc
    if exists:
        raise BridgePreconditionError(
            f"Platform '{platform_name}' already has a data logger named '{logger_name}'.",
            error_code="DATA_LOGGER_ALREADY_EXISTS",
            recovery_hint="Choose a different logger_name or use the existing logger.",
        )
    try:
        logger = loggers.Add(logger_name)
    except Exception as exc:
        raise _data_logger_outcome_unknown("create", platform_name, logger_name) from exc
    return {
        "created": True,
        "logger": _logger_info(platform_name, logger),
        "timestamp_utc": _timestamp_utc(),
    }


def run_data_logger_action(app: Any, platform_name: str, logger_name: str, action: str) -> dict[str, Any]:
    """Call Activate, Deactivate, Start, Stop, or Remove on a data logger.

    Returns: dict with action, names, observed is_active (null after remove or on read
        failure), warnings, and timestamp_utc
    Raises: BridgePreconditionError when the platform or logger is missing;
        non-retryable BridgeOperationError when the call may have taken effect
    """
    com_method = _DATA_LOGGER_ACTIONS[action]
    loggers = _resolve_data_loggers(app, platform_name)
    logger = _resolve_data_logger(loggers, platform_name, logger_name)
    try:
        getattr(logger, com_method)()
    except Exception as exc:
        raise _data_logger_outcome_unknown(action, platform_name, logger_name) from exc

    warnings: list[str] = []
    is_active: bool | None = None
    if action != "remove":
        try:
            is_active = _read_bool(logger.IsActive)
        except Exception as exc:
            _log.warning("Data logger IsActive read failed after %s (exception_type=%s)", action, type(exc).__name__)
            warnings.append(f"{action} was sent, but IsActive could not be read afterward.")
    return {
        "action": action,
        "platform_name": platform_name,
        "logger_name": logger_name,
        "is_active": is_active,
        "warnings": warnings,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 24: add_raster ───────────────────────────────────────────────────────

_MISSING_MEMBER_HRESULTS = (-2147352570, -2147352573)  # DISP_E_UNKNOWNNAME, DISP_E_MEMBERNOTFOUND


def _is_missing_member(exc: Exception) -> bool:
    return isinstance(exc, AttributeError) or bool(exc.args and exc.args[0] in _MISSING_MEMBER_HRESULTS)


def _interval_ms(period_seconds: float) -> float | None:
    if not isfinite(period_seconds) or (period_seconds < 0 and period_seconds != -1):
        raise ValueError("Invalid measurement raster sampling period")
    return period_seconds * 1000 if period_seconds > 0 else None


def _original_raster_name(raster: Any) -> str | None:
    """Return the base raster name of an additional raster, or None for other rasters."""
    try:
        original = raster.OriginalRaster
    except Exception as exc:
        if _is_missing_member(exc):
            return None
        raise
    return None if original is None else str(original.Name)


def _resolve_platform_rasters(app: Any, platform_name: str) -> Any:
    interface, method = "IXaApplication", "MeasurementDataManagement"
    try:
        mdm = app.MeasurementDataManagement
        interface, method = "IXaMeasurementDataManagement", "MeasurementConfiguration"
        config = mdm.MeasurementConfiguration
        interface, method = "IXaMeasurementConfiguration", "Platforms"
        platforms = config.Platforms
        interface, method = "IXaMeasurementPlatforms", "Count"
        count = platforms.Count
        for i in range(count):
            interface, method = "IXaMeasurementPlatforms", "Item"
            platform = platforms.Item(i)
            interface, method = "IXaMeasurementPlatform", "Name"
            if str(platform.Name) == platform_name:
                interface, method = "IXaMeasurementPlatform", "Rasters"
                return platform.Rasters
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, interface, method) from exc
    raise BridgePreconditionError(
        f"No measurement platform named '{platform_name}' exists in the active experiment.",
        error_code="MEASUREMENT_RASTER_NOT_FOUND",
        recovery_hint="Call controldesk_measurement_raster_manage with action='raster_list' to see platform names.",
    )


def _find_raster(rasters: Any, raster_name: str) -> Any | None:
    interface, method = "IXaMeasurementRasters", "Count"
    try:
        count = rasters.Count
        for i in range(count):
            interface, method = "IXaMeasurementRasters", "Item"
            raster = rasters.Item(i)
            interface, method = "IXaMeasurementRaster", "Name"
            if str(raster.Name) == raster_name:
                return raster
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, interface, method) from exc
    return None


def _raster_not_found(platform_name: str, raster_name: str) -> BridgePreconditionError:
    return BridgePreconditionError(
        f"Platform '{platform_name}' has no measurement raster named '{raster_name}'.",
        error_code="MEASUREMENT_RASTER_NOT_FOUND",
        recovery_hint="Call controldesk_measurement_raster_manage with action='raster_list' to see raster names.",
    )


def add_raster(app: Any, platform_name: str, raster_name: str, new_raster_name: str) -> dict[str, Any]:
    """Add an additional raster as a named copy of an existing platform raster.

    ControlDesk cannot create a raster from an arbitrary interval; the copy inherits the
    sampling period of ``raster_name``.

    Returns: dict with added=True, platform_name, raster_name, original_raster_name, raster_interval_ms
    Raises: BridgeError on COM error; a failed read-back after the add is an unknown outcome
    """
    rasters = _resolve_platform_rasters(app, platform_name)
    if _find_raster(rasters, new_raster_name) is not None:
        raise BridgePreconditionError(
            f"Platform '{platform_name}' already has a raster named '{new_raster_name}'.",
            error_code="MEASUREMENT_RASTER_NAME_EXISTS",
            recovery_hint="Choose a different new_raster_name, or use the existing raster.",
        )
    base = _find_raster(rasters, raster_name)
    if base is None:
        raise _raster_not_found(platform_name, raster_name)

    try:
        raster = base.AddAdditionalRaster(new_raster_name)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMeasurementTriggeredRaster", method="AddAdditionalRaster") from exc

    interface, method = "IXaMeasurementAdditionalTriggeredRaster", "Name"
    try:
        created_name = str(raster.Name)
        interface, method = "IXaMeasurementAdditionalTriggeredRaster", "SamplingPeriod"
        interval_ms = _interval_ms(float(raster.SamplingPeriod))
    except Exception as exc:
        mapped = map_com_error(exc, interface=interface, method=method)
        error = BridgeOperationError(
            f"Raster add may have succeeded, but reading the created raster failed: {mapped}",
            error_code="MEASUREMENT_RASTER_ADD_OUTCOME_UNKNOWN",
            retryable=False,
            recovery_hint=(
                "Inspect the raster list with controldesk_measurement_raster_manage "
                "using action='raster_list' before retrying."
            ),
            hresult=mapped.hresult,
        )
        error.com_interface, error.com_method = interface, method
        raise error from exc

    return {
        "added": True,
        "platform_name": platform_name,
        "raster_name": created_name,
        "original_raster_name": raster_name,
        "raster_interval_ms": interval_ms,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 25: list_rasters ─────────────────────────────────────────────────────


def list_rasters(app: Any) -> dict[str, Any]:
    """List all measurement rasters for all platforms.

    Returns: dict with total_rasters and rasters array; nonperiodic intervals are null.
    Additional rasters carry is_additional=True and their original_raster name.
    Raises: BridgeError on COM error or invalid raster metadata
    """
    interface, method = "IXaApplication", "MeasurementDataManagement"
    try:
        mdm = app.MeasurementDataManagement
        interface, method = "IXaMeasurementDataManagement", "MeasurementConfiguration"
        config = mdm.MeasurementConfiguration
        interface, method = "IXaMeasurementConfiguration", "Platforms"
        platforms = config.Platforms

        rasters_list = []
        interface, method = "IXaMeasurementPlatforms", "Count"
        platform_count = platforms.Count
        if type(platform_count) is not int or platform_count < 0:
            raise ValueError("Invalid measurement platform count")
        for i in range(platform_count):
            interface, method = "IXaMeasurementPlatforms", "Item"
            platform = platforms.Item(i)
            interface, method = "IXaMeasurementPlatform", "Name"
            platform_name = str(platform.Name)
            interface, method = "IXaMeasurementPlatform", "Rasters"
            rasters = platform.Rasters
            interface, method = "IXaMeasurementRasters", "Count"
            raster_count = rasters.Count
            if type(raster_count) is not int or raster_count < 0:
                raise ValueError("Invalid measurement raster count")
            for j in range(raster_count):
                interface, method = "IXaMeasurementRasters", "Item"
                raster = rasters.Item(j)
                interface, method = "IXaMeasurementRaster", "Name"
                raster_name = str(raster.Name)
                interface, method = "IXaMeasurementRaster", "SamplingPeriod"
                interval_ms = _interval_ms(float(raster.SamplingPeriod))
                interface, method = "IXaMeasurementAdditionalTriggeredRaster", "OriginalRaster"
                original = _original_raster_name(raster)
                rasters_list.append(
                    {
                        "platform_name": platform_name,
                        "raster_name": raster_name,
                        "raster_interval_ms": interval_ms,
                        "is_additional": original is not None,
                        "original_raster": original,
                    }
                )

        return {
            "total_rasters": len(rasters_list),
            "rasters": rasters_list,
        }
    except Exception as exc:
        raise _measurement_configuration_com_error(exc, interface, method) from exc


# ── Tool 26: remove_raster ────────────────────────────────────────────────────


def remove_raster(app: Any, platform_name: str, raster_name: str) -> dict[str, Any]:
    """Remove an additional raster by platform and name.

    Platform rasters come from the variable description and cannot be removed.

    Returns: dict with removed=True, platform_name, raster_name
    Raises: BridgeError on COM error or when the raster is missing or not removable
    """
    rasters = _resolve_platform_rasters(app, platform_name)
    raster = _find_raster(rasters, raster_name)
    if raster is None:
        raise _raster_not_found(platform_name, raster_name)
    try:
        original = _original_raster_name(raster)
    except Exception as exc:
        raise _measurement_configuration_com_error(
            exc, "IXaMeasurementAdditionalTriggeredRaster", "OriginalRaster"
        ) from exc
    if original is None:
        raise BridgePreconditionError(
            f"Raster '{raster_name}' on platform '{platform_name}' is not an additional raster and cannot be removed.",
            error_code="MEASUREMENT_RASTER_NOT_REMOVABLE",
            recovery_hint="Only rasters with is_additional=true in action='raster_list' can be removed.",
        )

    try:
        raster.Remove()
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMeasurementAdditionalTriggeredRaster", method="Remove") from exc

    return {
        "removed": True,
        "platform_name": platform_name,
        "raster_name": raster_name,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 27: configure_settings ───────────────────────────────────────────────


def configure_settings(
    app: Any,
    data_pool_path: str | None = None,
    auto_save_enabled: bool | None = None,
    auto_save_format: str | None = None,
) -> dict[str, Any]:
    """Configure global measurement settings.

    Returns: dict with configured=True and current settings
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        config = mdm.MeasurementConfiguration

        if data_pool_path is not None:
            config.DataPoolPath = data_pool_path
        if auto_save_enabled is not None:
            config.AutoSave.Enabled = auto_save_enabled
        if auto_save_format is not None:
            config.AutoSave.Format = auto_save_format

        current_path = str(config.DataPoolPath)
        current_auto_save = bool(config.AutoSave.Enabled)
        current_format = str(config.AutoSave.Format)

        return {
            "configured": True,
            "data_pool_path": current_path,
            "auto_save_enabled": current_auto_save,
            "auto_save_format": current_format,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception:
        raise BridgeOperationError(
            "Failed to configure measurement settings. Ensure measurement is stopped and data pool path exists."
        )


# ── Tool 28: remove_bookmark ──────────────────────────────────────────────────


def remove_bookmark(app: Any, recording_index: int, bookmark_index: int) -> dict[str, Any]:
    """Remove a bookmark from a recording in the data pool.

    Returns: dict with removed=True, recording_index, bookmark_index
    Raises: BridgeOperationError on COM error
    """
    try:
        mdm = app.MeasurementDataManagement
        recording = mdm.Measurements.Item(recording_index)
        bookmarks = recording.Bookmarks
        bookmark = bookmarks.Item(bookmark_index)
        bookmarks.Remove(bookmark)

        return {
            "removed": True,
            "recording_index": recording_index,
            "bookmark_index": bookmark_index,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception:
        raise BridgeOperationError(
            f"Failed to remove bookmark at index {bookmark_index} from recording "
            f"{recording_index}. Ensure both indices are valid."
        )


# ── Cache management ──────────────────────────────────────────────────────────


def clear_cache() -> None:
    """Clear all cached COM references. Called on shutdown."""
    _trigger_rules_cache.clear()
