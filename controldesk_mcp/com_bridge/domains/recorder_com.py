"""COM bridge for ControlDesk main recorder operations.

Provides low-level COM interface wrappers for:
- Main recorder configuration (filename, naming, integration settings)
- Signal management (add/remove/list signals in recorder)
- Recorder lifecycle (start/stop/get_state)

All functions run on the STA thread via com_bridge.dispatch(). Recorder
references are resolved from the current application's active experiment.

RecordingState enum (dSPACE.ToolAutomation.ControlDeskNG.RecordingState):
  Idling = 0          -- recorder not started / stopped
  WaitingForTrigger = 1  -- started with trigger, waiting for start condition
  Running = 2         -- recording is active
Note: Pause/Resume do NOT exist on IXaMainRecorder (confirmed from IXaMainRecorder.g.cs).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeError, BridgeOperationError, BridgePreconditionError
from controldesk_mcp.utils.logger import get_logger

_log = get_logger(__name__)

# ── RecordingState enum mapping ───────────────────────────────────────────────

_RECORDING_STATE: dict[int, str] = {
    0: "Idling",
    1: "WaitingForTrigger",
    2: "Running",
}


def _parse_recording_state(raw: Any) -> str:
    """Map a COM RecordingState integer (or string) to its canonical name."""
    if isinstance(raw, bool):
        return str(raw)
    if isinstance(raw, int):
        return _RECORDING_STATE.get(raw, str(raw))
    if isinstance(raw, str):
        try:
            return _RECORDING_STATE.get(int(raw), raw)
        except ValueError:
            return raw
    return str(raw)


def _read_recording_state(recorder: Any) -> str:
    try:
        raw_state = recorder.State
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMainRecorder", method="State") from exc
    state = _parse_recording_state(raw_state)
    if state not in _RECORDING_STATE.values():
        raise BridgeOperationError(
            f"Unrecognized main recorder state: {raw_state!r}.",
            error_code="RECORDER_STATE_UNKNOWN",
            recovery_hint="Inspect the recorder state and ControlDesk automation interface before retrying.",
        )
    return state


def _require_lifecycle_state(recorder: Any, operation: str) -> str:
    state = _read_recording_state(recorder)
    valid = {
        "start": state == "Idling",
        "stop": state != "Idling",
        "trigger": state == "WaitingForTrigger",
    }
    if not valid[operation]:
        codes = {
            "start": "RECORDER_ALREADY_STARTED",
            "stop": "RECORDER_NOT_STARTED",
            "trigger": "RECORDER_NOT_WAITING_FOR_TRIGGER",
        }
        raise BridgePreconditionError(
            f"Cannot {operation} recorder while its state is {state}.",
            error_code=codes[operation],
            recovery_hint="Query recorder state before choosing the next operation.",
        )
    return state


def _sanitized_error(message: str, exc: Exception, member: str, **kwargs: Any) -> BridgeOperationError:
    """Wrap a failure with the mapped (sanitized) COM description and metadata."""
    mapped = (
        exc
        if isinstance(exc, BridgeError)
        else map_com_error(exc, interface="IXaMainRecorder" if member else "", method=member)
    )
    error = BridgeOperationError(f"{message}: {mapped}", hresult=mapped.hresult, **kwargs)
    error.com_interface, error.com_method = mapped.com_interface, mapped.com_method
    return error


def _mutation_error(operation: str, exc: Exception) -> BridgeOperationError:
    members = {"start": "Start", "stop": "Stop", "trigger": "InvokeTrigger"}
    return _sanitized_error(
        f"Recorder {operation} outcome is unconfirmed",
        exc,
        members[operation],
        error_code="RECORDER_OPERATION_OUTCOME_UNKNOWN",
        recovery_hint=f"The {operation} may have taken effect; query recorder state before retrying.",
        retryable=False,
    )


def _start_error(recorder: Any, exc: Exception) -> BridgeOperationError:
    """Classify a failed Start: definite refusal if the recorder is still Idling, otherwise unknown."""
    try:
        state = _read_recording_state(recorder)
    except Exception:
        state = None
    if state != "Idling":
        return _mutation_error("start", exc)
    return _sanitized_error(
        "Recorder did not start",
        exc,
        "Start",
        error_code="RECORDER_START_REFUSED",
        recovery_hint=(
            "The recorder is still Idling, so nothing was recorded. Resolve the cause in the message first; "
            "for an existing output file, change the base filename, raise automatic_naming_start_index past "
            "the existing files (automatic naming does not skip them), or pass overwrite_existing=True."
        ),
        retryable=False,
    )


def _read_last_recorded_files(recorder: Any) -> list[str]:
    recorded_files = recorder.LastRecordedFiles
    if recorded_files is None or isinstance(recorded_files, (str, bytes)):
        raise BridgeOperationError("Main recorder returned an invalid LastRecordedFiles collection.")
    try:
        filenames = list(recorded_files)
    except TypeError as exc:
        raise BridgeOperationError("Main recorder returned an invalid LastRecordedFiles collection.") from exc
    if any(not isinstance(filename, str) for filename in filenames):
        raise BridgeOperationError("Main recorder returned an invalid LastRecordedFiles collection.")
    return filenames


def _read_elapsed_time(recorder: Any) -> float | None:
    """Return IXaMainRecorder.ElapsedTime in seconds, or None when no acquisition has occurred."""
    elapsed = recorder.ElapsedTime
    if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)):
        raise BridgeOperationError("Main recorder returned an invalid ElapsedTime.")
    return None if elapsed < 0 else float(elapsed)


def _metadata_warning(operation: str, member: str, exc: Exception) -> str:
    error = exc if isinstance(exc, BridgeError) else map_com_error(exc, interface="IXaMainRecorder", method=member)
    _log.warning(
        "Recorder %s completed, but IXaMainRecorder.%s could not be read (error_code=%s)",
        operation,
        member,
        error.error_code,
    )
    return (
        f"Recorder {operation} completed, but IXaMainRecorder.{member} could not be read "
        f"({error.error_code}). Do not retry the {operation} blindly; query recorder state before further action."
    )


def _timestamp_utc() -> str:
    """Return current UTC timestamp as ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _recorder_unavailable_error(app: Any) -> BridgeError:
    """Explain a missing main recorder, distinguishing missing project or experiment."""
    try:
        project = app.ActiveProject
        experiment = app.ActiveExperiment if project is not None else None
    except Exception:
        project = experiment = True
    if project is None:
        return BridgePreconditionError(
            "No active project open; the main recorder needs an active project and experiment.",
            error_code="BRIDGE_NO_PROJECT",
            recovery_hint="Open a project with controldesk_project_open before using recorder tools.",
        )
    if experiment is None:
        return BridgePreconditionError(
            "No active experiment; the main recorder needs an active experiment.",
            error_code="BRIDGE_NO_EXPERIMENT",
            recovery_hint="Activate an experiment with controldesk_project_experiment_manage with "
            "action='activate' first.",
        )
    return BridgeOperationError("Main recorder is unavailable for the active ControlDesk target.")


def _get_recorder(app: Any) -> Any:
    """Resolve the main recorder for the current active experiment."""
    try:
        mdm = app.MeasurementDataManagement
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="MeasurementDataManagement") from exc
    try:
        recorder = mdm.MainRecorder
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMeasurementDataManagement", method="MainRecorder") from exc
    if recorder is None:
        raise _recorder_unavailable_error(app)
    return recorder


def _parse_connection_path(connection_path: str) -> dict[str, str]:
    """Extract platform_name, raster_name, variable_name from connection path."""
    match = re.match(r"^([^(]+)\(([^)]*)\)://(.+)$", connection_path)
    if match:
        return {
            "platform_name": match.group(1),
            "raster_name": match.group(2),
            "variable_name": match.group(3),
        }
    return {
        "platform_name": "",
        "raster_name": "",
        "variable_name": connection_path,
    }


# ── Tool 1: configure_main_recorder ──────────────────────────────────────────


_RECORDER_CONFIG_PROPERTIES: tuple[tuple[str, str, type], ...] = (
    ("base_filename", "BaseFileName", str),
    ("automatic_naming_enabled", "AutomaticNamingEnabled", bool),
    ("automatic_naming_start_index", "AutomaticNamingStartIndex", int),
    ("automatic_naming_minimum_digits", "AutomaticNamingMinimumDigits", int),
    ("add_to_experiment_enabled", "AddToExperimentEnabled", bool),
    ("open_in_data_pool_enabled", "OpenInMeasurementDataPoolEnabled", bool),
    ("write_to_file_enabled", "WriteToFileEnabled", bool),
    ("automatic_signal_configuration_enabled", "AutomaticSignalConfigurationEnabled", bool),
    ("description", "Description", str),
)


def _read_recorder_config(recorder: Any) -> dict[str, Any]:
    """Read every setting that configure_main_recorder writes, validating COM types."""
    config: dict[str, Any] = {}
    for key, member, expected in _RECORDER_CONFIG_PROPERTIES:
        try:
            value = getattr(recorder, member)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaMainRecorder", method=member) from exc
        if expected is int and isinstance(value, float) and value.is_integer():
            value = int(value)
        if isinstance(value, bool) is not (expected is bool) or not isinstance(value, expected):
            error = BridgeOperationError(f"Main recorder returned an invalid {member}.")
            error.com_interface, error.com_method = "IXaMainRecorder", member
            raise error
        config[key] = value
    return config


def get_config(app: Any) -> dict[str, Any]:
    """Return the main recorder settings that configure_main_recorder can restore."""
    recorder = _get_recorder(app)
    return {**_read_recorder_config(recorder), "timestamp_utc": _timestamp_utc()}


def configure_main_recorder(
    app: Any,
    base_filename: str,
    automatic_naming_enabled: bool,
    automatic_naming_start_index: int,
    automatic_naming_minimum_digits: int,
    add_to_experiment_enabled: bool,
    open_in_data_pool_enabled: bool,
    write_to_file_enabled: bool,
    automatic_signal_configuration_enabled: bool,
    description: str,
) -> dict[str, Any]:
    """Configure the current main recorder and return the settings it replaced.

    The previous settings are read before any write so that a failed read changes nothing.
    A failed write may leave some settings applied, so it is reported as an unknown outcome.
    """
    recorder = _get_recorder(app)
    previous = _read_recorder_config(recorder)
    applied = {
        "base_filename": base_filename,
        "automatic_naming_enabled": automatic_naming_enabled,
        "automatic_naming_start_index": automatic_naming_start_index,
        "automatic_naming_minimum_digits": automatic_naming_minimum_digits,
        "add_to_experiment_enabled": add_to_experiment_enabled,
        "open_in_data_pool_enabled": open_in_data_pool_enabled,
        "write_to_file_enabled": write_to_file_enabled,
        "automatic_signal_configuration_enabled": automatic_signal_configuration_enabled,
        "description": description,
    }
    for key, member, _ in _RECORDER_CONFIG_PROPERTIES:
        try:
            setattr(recorder, member, applied[key])
        except Exception as exc:
            raise _sanitized_error(
                "Recorder configure outcome is unconfirmed",
                exc,
                member,
                error_code="RECORDER_CONFIGURE_OUTCOME_UNKNOWN",
                recovery_hint=(
                    "Some settings may have been applied. Call controldesk_recorder_query with action='get_config' "
                    "and compare it with the settings you saved before configuring."
                ),
                retryable=False,
            ) from exc

    return {"configured": True, **applied, "previous": previous, "timestamp_utc": _timestamp_utc()}


# ── Tool 2: add_signal ────────────────────────────────────────────────────────


def add_signal(app: Any, connection_path: str) -> dict[str, Any]:
    """Add a signal to the main recorder's signal list.

    Looks up the IXaMeasurementSignal by connection_path from
    MeasurementConfiguration.Signals and inserts it into the recorder.

    Returns: dict with added=True and connection_path
    Raises: BridgeOperationError on COM error
    """
    recorder = _get_recorder(app)
    try:
        meas_signals = app.MeasurementDataManagement.MeasurementConfiguration.Signals
        if not meas_signals.Contains(connection_path):
            raise BridgeOperationError(f"Signal '{connection_path}' not found in measurement configuration")
        sig = meas_signals.Item(connection_path)
        recorder.Signals.Insert(sig)
        return {
            "added": True,
            "connection_path": connection_path,
            "timestamp_utc": _timestamp_utc(),
        }
    except BridgeOperationError:
        raise
    except Exception as exc:
        raise _sanitized_error(f"Failed to add signal '{connection_path}' to main recorder", exc, "") from exc


# ── Tool 3: remove_signal ─────────────────────────────────────────────────────


def remove_signal(app: Any, connection_path: str) -> dict[str, Any]:
    """Remove a signal from the main recorder's signal list.

    Returns: dict with removed=True and connection_path
    Raises: BridgeOperationError on COM error
    """
    recorder = _get_recorder(app)
    try:
        recorder.Signals.Remove(connection_path)
        return {
            "removed": True,
            "connection_path": connection_path,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception as exc:
        raise _sanitized_error(
            f"Failed to remove signal '{connection_path}' from main recorder", exc, "Signals.Remove"
        ) from exc


# ── Tool 4: list_signals (transient) ─────────────────────────────────────────


def list_signals(app: Any) -> dict[str, Any]:
    """List all signals in the main recorder's signal list.

    Transient: always re-obtains the recorder reference from the app.
    Returns: dict with total_count and signals list
    Raises: BridgeError on COM error or unavailable collection items
    """
    interface, member = "IXaApplication", "MeasurementDataManagement"
    try:
        mdm = app.MeasurementDataManagement
        interface, member = "IXaMeasurementDataManagement", "MainRecorder"
        recorder = mdm.MainRecorder
        if recorder is None:
            raise _recorder_unavailable_error(app)
        interface, member = "IXaMainRecorder", "Signals"
        signals_col = recorder.Signals
        interface, member = "IXaRecordingSignals", "Count"
        count = int(signals_col.Count)
        signals = []
        for i in range(count):
            interface, member = "IXaRecordingSignals", "Item"
            sig = signals_col.Item(i)
            if sig is None:
                raise BridgeOperationError(f"Signal at index {i} is unavailable.")
            interface, member = "IXaMeasurementSignal", "Identifier"
            identifier = sig.Identifier
            if identifier is None:
                raise BridgeOperationError(f"Signal identifier at index {i} is unavailable.")
            interface, member = "IXaVariableIdentifier", "Path"
            connection_path = str(identifier.Path)
            interface, member = "IXaMeasurementSignal", "VariableName"
            variable_name = str(sig.VariableName)
            interface, member = "IXaMeasurementSignal", "PlatformName"
            platform_name = str(sig.PlatformName)
            interface, member = "IXaMeasurementSignal", "RasterName"
            raster_name = str(sig.RasterName)
            interface, member = "IXaMeasurementSignal", "Active"
            active = bool(sig.Active)
            interface, member = "IXaMeasurementSignal", "RecordingEnabled"
            recording_enabled = bool(sig.RecordingEnabled)
            signals.append(
                {
                    "connection_path": connection_path,
                    "variable_name": variable_name,
                    "platform_name": platform_name,
                    "raster_name": raster_name,
                    "active": active,
                    "recording_enabled": recording_enabled,
                }
            )
        return {"total_count": count, "signals": signals}
    except BridgeError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method=member) from exc


# ── Tool 5: start_recorder ────────────────────────────────────────────────────


def start_recorder(
    app: Any,
    with_trigger: bool,
    overwrite_existing: bool,
) -> dict[str, Any]:
    """Start the main recorder.

    Returns: dict with started=True and post-start metadata or warnings
    Raises: BridgeOperationError on COM error
    """
    recorder = _get_recorder(app)
    _require_lifecycle_state(recorder, "start")
    try:
        recorder.Start(with_trigger, overwrite_existing)
    except Exception as exc:
        raise _start_error(recorder, exc) from exc

    warnings = []
    base_filename = None
    try:
        base_filename = recorder.BaseFileName
        if not isinstance(base_filename, str):
            raise BridgeOperationError("Main recorder returned an invalid BaseFileName.")
    except Exception as exc:
        base_filename = None
        warnings.append(_metadata_warning("start", "BaseFileName", exc))

    state = None
    try:
        state = _read_recording_state(recorder)
    except Exception as exc:
        warnings.append(_metadata_warning("start", "State", exc))

    return {
        "started": True,
        "base_filename": base_filename,
        "with_trigger": with_trigger,
        "state": state,
        "warnings": warnings,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 6: stop_recorder ─────────────────────────────────────────────────────


def stop_recorder(app: Any) -> dict[str, Any]:
    """Stop the main recorder.

    Returns: dict with stopped=True, most-recent files, and attribution warnings
    Raises: BridgeOperationError on COM error
    """
    recorder = _get_recorder(app)
    state_before = _require_lifecycle_state(recorder, "stop")
    try:
        recorder.Stop()
    except Exception as exc:
        raise _mutation_error("stop", exc) from exc

    warnings = []
    last_recorded_files = None
    try:
        last_recorded_files = _read_last_recorded_files(recorder)
    except Exception as exc:
        warnings.append(_metadata_warning("stop", "LastRecordedFiles", exc))

    # ControlDesk resets LastRecordedFiles when recording starts, so a recorder
    # observed Running before Stop lists only the files of this recording.
    output_files = last_recorded_files if state_before == "Running" else None
    if output_files is None:
        warnings.append(
            "Files produced by this stop are unknown. The most recently recorded files are not necessarily "
            "produced by this stop; do not repeat the stop to resolve this uncertainty."
        )

    elapsed_time_s = None
    try:
        elapsed_time_s = _read_elapsed_time(recorder)
    except Exception as exc:
        warnings.append(_metadata_warning("stop", "ElapsedTime", exc))

    return {
        "stopped": True,
        "output_files": output_files,
        "last_recorded_files": last_recorded_files,
        "elapsed_time_s": elapsed_time_s,
        "warnings": warnings,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 7: get_state (transient) ─────────────────────────────────────────────


def get_state(app: Any) -> dict[str, Any]:
    """Return current state of the main recorder.

    Transient: always re-obtains the recorder reference from the app.
    Returns: dict with state (Idling/WaitingForTrigger/Running) and is_running
    Raises: BridgeError on COM error
    """
    interface, member = "IXaApplication", "MeasurementDataManagement"
    try:
        mdm = app.MeasurementDataManagement
        interface, member = "IXaMeasurementDataManagement", "MainRecorder"
        recorder = mdm.MainRecorder
        if recorder is None:
            raise _recorder_unavailable_error(app)
        interface, member = "IXaMainRecorder", "State"
        state_str = _read_recording_state(recorder)
        is_running = state_str == "Running"
        interface, member = "IXaMainRecorder", "LastRecordedFiles"
        last_files = _read_last_recorded_files(recorder)
    except BridgeError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method=member) from exc

    warnings = []
    elapsed_time_s = None
    try:
        elapsed_time_s = _read_elapsed_time(recorder)
    except Exception as exc:
        error = exc if isinstance(exc, BridgeError) else map_com_error(exc, interface=interface, method="ElapsedTime")
        warnings.append(f"IXaMainRecorder.ElapsedTime could not be read ({error.error_code}).")
    return {
        "state": state_str,
        "is_running": is_running,
        "last_recorded_files": last_files,
        "elapsed_time_s": elapsed_time_s,
        "warnings": warnings,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 8: invoke_trigger ────────────────────────────────────────────────────


def invoke_trigger(app: Any) -> dict[str, Any]:
    """Bypass the start trigger and begin recording immediately.

    Only valid when state is WaitingForTrigger. Calls IXaMainRecorder.InvokeTrigger().
    Returns: dict with triggered=True and new state
    Raises: BridgeOperationError on COM error
    """
    recorder = _get_recorder(app)
    _require_lifecycle_state(recorder, "trigger")
    try:
        recorder.InvokeTrigger()
    except Exception as exc:
        raise _mutation_error("trigger", exc) from exc
    state = None
    warnings = []
    try:
        state = _read_recording_state(recorder)
    except Exception as exc:
        warnings.append(_metadata_warning("trigger", "State", exc))
    return {
        "triggered": True,
        "state": state,
        "warnings": warnings,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 9: export_recorder ───────────────────────────────────────────────────


def export_recorder(app: Any, full_path: str, overwrite_existing: bool) -> dict[str, Any]:
    """Export the recorder configuration to a file.

    Calls IXaMainRecorder.Export(FullPath, OverwriteExisting).
    Returns: dict with exported=True and full_path
    Raises: BridgeOperationError on COM error
    """
    recorder = _get_recorder(app)
    try:
        recorder.Export(full_path, overwrite_existing)
        return {
            "exported": True,
            "full_path": full_path,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception as exc:
        raise _sanitized_error(f"Failed to export recorder to '{full_path}'", exc, "Export") from exc


# ── Tool 10: import_signals ───────────────────────────────────────────────────


def import_signals(app: Any, full_path: str) -> dict[str, Any]:
    """Import signals from a previously exported recorder file.

    Calls IXaMainRecorder.ImportSignals(FullPath).
    Returns: dict with imported=True and full_path
    Raises: BridgeOperationError on COM error
    """
    recorder = _get_recorder(app)
    try:
        recorder.ImportSignals(full_path)
        return {
            "imported": True,
            "full_path": full_path,
            "timestamp_utc": _timestamp_utc(),
        }
    except Exception as exc:
        raise _sanitized_error(f"Failed to import signals from '{full_path}'", exc, "ImportSignals") from exc
