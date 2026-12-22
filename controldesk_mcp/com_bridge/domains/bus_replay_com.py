"""COM bridge for ControlDesk bus replay operations.

Provides low-level COM interface wrappers for replay lifecycle management.
All functions run on the STA thread via com_bridge.dispatch().

Replay references are resolved from the current application and bus access on
each call. Errors are raised for dispatch to handle.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.error_handling.preconditions import missing_bus_system_error
from controldesk_mcp.com_bridge.errors import BridgeError, BridgeOperationError, BridgePreconditionError
from controldesk_mcp.com_bridge.preview import (
    active_project_identity,
    collection_names,
    com_object_identity,
    preview_token,
    require_unchanged,
)
from controldesk_mcp.utils.logger import get_logger

_log = get_logger(__name__)

# Replay mode string → COM integer mapping
_REPLAY_MODE_TO_INT: dict[str, int] = {
    "Infinite": 0,
    "NumberOfPasses": 1,
    "Duration": 2,
}
_INT_TO_REPLAY_MODE: dict[int, str] = {v: k for k, v in _REPLAY_MODE_TO_INT.items()}

# Run state COM integer → string mapping
_INT_TO_RUN_STATE: dict[int, str] = {
    0: "Stopped",
    1: "Running",
}


def _get_physical_bus_access(
    app: Any,
    system_index: int,
    bus_type: str,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> Any:
    """Navigate BusNavigator hierarchy to PhysicalBusAccess.

    Path: app.BusNavigator.Systems[system_idx].BusPlatforms[bus_platform_idx]
          .<BusType>BusSystem.PhysicalBusAccesses[physical_bus_access_idx]
    """
    try:
        bus_nav = app.BusNavigator
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="BusNavigator") from exc

    try:
        system = bus_nav.Systems.Item(system_index)
    except Exception as exc:
        raise missing_bus_system_error(app, system_index) from exc

    try:
        bus_platform = system.BusPlatforms.Item(bus_platform_index)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Bus platform index {bus_platform_index} not found on system {system_index}.",
            error_code="BRIDGE_BAD_INPUT",
            recovery_hint="Check bus_platform_index.",
        ) from exc

    # Get the appropriate bus system (CANBusSystem, LINBusSystem, etc.)
    try:
        bus_system_attr = f"{bus_type}BusSystem"
        bus_system = getattr(bus_platform, bus_system_attr)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Bus type '{bus_type}' not available on bus platform {bus_platform_index}.",
            error_code="BRIDGE_BAD_INPUT",
            recovery_hint="Check bus_type (CAN, LIN, FlexRay, Ethernet).",
        ) from exc

    try:
        physical_bus_access = bus_system.PhysicalBusAccesses.Item(physical_bus_access_index)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Physical bus access index {physical_bus_access_index} not found.",
            error_code="BRIDGE_BAD_INPUT",
            recovery_hint="Check physical_bus_access_index.",
        ) from exc

    return physical_bus_access


def _get_replay(
    app: Any,
    replay_name: str,
    system_index: int,
    bus_type: str,
    bus_platform_index: int,
    physical_bus_access_index: int,
) -> Any:
    pba = _get_physical_bus_access(app, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    try:
        return pba.Replays.Item(replay_name)
    except Exception as exc:
        raise map_com_error(exc, interface="IBnReplays", method="Item") from exc


def _unknown_replay_outcome(
    exc: Exception,
    operation: str,
    *,
    interface: str = "IBnReplay",
    method: str | None = None,
) -> BridgeOperationError:
    mapped = map_com_error(exc, interface=interface, method=method or operation)
    error = BridgeOperationError(
        f"Replay {operation} did not return a confirmed result; the replay may have changed: {mapped}",
        error_code=f"BUS_REPLAY_{operation.upper()}_OUTCOME_UNKNOWN",
        recovery_hint="Inspect the replay on the selected physical bus access before retrying.",
        hresult=mapped.hresult,
    )
    error.com_interface, error.com_method = mapped.com_interface, mapped.com_method
    return error


def _read_replay_state(replay: Any) -> str:
    try:
        state_raw = replay.State
    except Exception as exc:
        raise map_com_error(exc, interface="IBnReplay", method="State") from exc
    try:
        return _INT_TO_RUN_STATE.get(int(state_raw), str(state_raw))
    except (TypeError, ValueError):
        return str(state_raw)


def _timestamp_utc() -> str:
    """Return current UTC timestamp as ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ── Tool 1: create_replay ───────────────────────────────────────────────────────


def create_replay(
    app: Any,
    replay_name: str,
    system_index: int,
    bus_type: str,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> dict[str, Any]:
    """Create a new replay on a physical bus access.

    Returns: dict with created=True, replay_name, system_index, bus_type, state,
             activated
    Raises: BridgeOperationError on COM error
    """
    pba = _get_physical_bus_access(app, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    try:
        replays = pba.Replays
    except Exception as exc:
        raise map_com_error(exc, interface="IBnPhysicalBusAccess", method="Replays") from exc

    try:
        replays.Add(replay_name)
    except Exception as exc:
        raise _unknown_replay_outcome(exc, "create", interface="IBnReplays", method="Add") from exc

    return {
        "created": True,
        "replay_name": replay_name,
        "system_index": system_index,
        "bus_type": bus_type,
        "state": "Stopped",
        "activated": False,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 2: configure_replay ───────────────────────────────────────────────────


def configure_replay(
    app: Any,
    replay_name: str,
    system_index: int,
    bus_type: str,
    log_file_full_path: str,
    log_file_section: int = 0,
    replay_mode: str = "Infinite",
    number_of_passes: int = 1,
    duration_seconds: float = 0.0,
    start_monitor_on_replay: bool = False,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> dict[str, Any]:
    """Configure replay playback settings.

    Sets source file, replay mode (Infinite/NumberOfPasses/Duration), and options.
    Must be called BEFORE start_replay.

    Returns: dict with configured=True, replay_name, log_file_full_path, etc.
    Raises: BridgeOperationError on COM error
    """
    replay = _get_replay(app, replay_name, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    try:
        config = replay.Configuration
    except Exception as exc:
        raise map_com_error(exc, interface="IBnReplay", method="Configuration") from exc

    try:
        # Set source file and section
        config.LogFileFullPath = log_file_full_path
        config.LogFileSection = log_file_section

        # Set replay mode and mode-specific parameters
        config.Mode = _REPLAY_MODE_TO_INT.get(replay_mode, 0)

        if replay_mode == "NumberOfPasses":
            config.NumberOfPasses = number_of_passes
        elif replay_mode == "Duration":
            config.Duration = duration_seconds

        # Monitor integration option
        config.StartMonitorOnReplay = start_monitor_on_replay

        return {
            "configured": True,
            "replay_name": replay_name,
            "log_file_full_path": log_file_full_path,
            "replay_mode": replay_mode,
            "number_of_passes": number_of_passes,
            "duration_seconds": duration_seconds if replay_mode == "Duration" else 0.0,
            "start_monitor_on_replay": start_monitor_on_replay,
            "timestamp_utc": _timestamp_utc(),
        }

    except Exception as exc:
        raise _unknown_replay_outcome(exc, "configure", method="Configuration") from exc


# ── Tool 3: start_replay ────────────────────────────────────────────────────────


def start_replay(
    app: Any,
    replay_name: str,
    system_index: int,
    bus_type: str,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> dict[str, Any]:
    """Activate and start replay transmission.

    Sets Activated=True and calls Start().

    Returns: dict with started=True, replay_name, state, activated, etc.
    Raises: BridgeOperationError on COM error
    """
    replay = _get_replay(app, replay_name, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    state = _read_replay_state(replay)
    if state == "Running":
        raise BridgePreconditionError(
            f"Replay '{replay_name}' is already running.",
            error_code="BUS_REPLAY_ALREADY_RUNNING",
            recovery_hint="Query the replay state; do not start an already-running replay.",
        )
    if state != "Stopped":
        raise BridgePreconditionError(
            f"Replay '{replay_name}' has an unrecognized state.",
            error_code="BUS_REPLAY_STATE_UNKNOWN",
            recovery_hint="Inspect the replay state in ControlDesk before starting it.",
        )
    try:
        # Set Activated flag (safety gate before Start)
        replay.Activated = True

        # Call Start() to begin transmission
        replay.Start()

    except Exception as exc:
        raise _unknown_replay_outcome(exc, "start", method="Start") from exc

    try:
        state = _read_replay_state(replay)
    except BridgeError as exc:
        raise _unknown_replay_outcome(exc, "start", method="State") from exc
    if state != "Running":
        raise BridgeOperationError(
            "Replay start was invoked but the running state was not confirmed.",
            error_code="BUS_REPLAY_START_OUTCOME_UNKNOWN",
            recovery_hint="Inspect the replay on the selected physical bus access before retrying.",
        )
    return {
        "started": True,
        "replay_name": replay_name,
        "state": state,
        "activated": True,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 4: stop_replay ─────────────────────────────────────────────────────────


def stop_replay(
    app: Any,
    replay_name: str,
    system_index: int,
    bus_type: str,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> dict[str, Any]:
    """Stop replay and deactivate.

    Calls Stop() and sets Activated=False.

    Returns: dict with stopped=True, replay_name, state, activated
    Raises: BridgeOperationError on COM error
    """
    replay = _get_replay(app, replay_name, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    state = _read_replay_state(replay)
    if state not in {"Running", "Stopped"}:
        raise BridgePreconditionError(
            f"Replay '{replay_name}' has an unrecognized state.",
            error_code="BUS_REPLAY_STATE_UNKNOWN",
            recovery_hint="Inspect the replay state in ControlDesk before stopping it.",
        )
    try:
        # Call Stop()
        replay.Stop()

        # Set Activated=False
        replay.Activated = False
    except Exception as exc:
        raise _unknown_replay_outcome(exc, "stop", method="Stop/Activated") from exc

    try:
        state = _read_replay_state(replay)
    except BridgeError as exc:
        raise _unknown_replay_outcome(exc, "stop", method="State") from exc
    if state != "Stopped":
        raise BridgeOperationError(
            "Replay stop was invoked but the stopped state was not confirmed.",
            error_code="BUS_REPLAY_STOP_OUTCOME_UNKNOWN",
            recovery_hint="Inspect the replay on the selected physical bus access before retrying.",
        )
    return {
        "stopped": True,
        "replay_name": replay_name,
        "state": state,
        "activated": False,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 5: get_replay_state ────────────────────────────────────────────────────


def get_replay_state(
    app: Any,
    replay_name: str,
    system_index: int,
    bus_type: str,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> dict[str, Any]:
    """Query current replay state (transient lookup).

    Fetches replay by name and returns state, activated status, config.

    Returns: dict with replay_name, state, is_running, activated, etc.
    Raises: BridgeOperationError on COM error
    """
    try:
        pba = _get_physical_bus_access(app, system_index, bus_type, bus_platform_index, physical_bus_access_index)
        replays = pba.Replays

        try:
            replay = replays.Item(replay_name)
        except Exception as lookup_error:
            for i in range(replays.Count):
                candidate = replays.Item(i)
                if str(candidate.Name).casefold() == replay_name.casefold():
                    raise map_com_error(lookup_error, interface="IBnReplays", method="Item") from lookup_error
            raise BridgePreconditionError(
                f"Replay '{replay_name}' not found.",
                error_code="BRIDGE_REPLAY_NOT_FOUND",
                recovery_hint="Use controldesk_bus_replay_query with action='list' to enumerate existing replays.",
            ) from lookup_error

        state_raw = replay.State
        state = _INT_TO_RUN_STATE.get(int(state_raw), str(state_raw))
        is_running = state == "Running"
        activated = bool(replay.Activated)

        config = replay.Configuration
        log_file_path = config.LogFileFullPath if config else ""
        replay_mode_raw = int(config.Mode) if config else 0
        replay_mode = _INT_TO_REPLAY_MODE.get(replay_mode_raw, str(replay_mode_raw))

        return {
            "replay_name": replay_name,
            "state": state,
            "is_running": is_running,
            "activated": activated,
            "log_file_path": log_file_path,
            "replay_mode": replay_mode,
            "timestamp_utc": _timestamp_utc(),
        }

    except BridgeError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IBnReplays", method="get_replay_state") from exc


# ── Tool 6: list_replays ────────────────────────────────────────────────────────


def list_replays(
    app: Any,
    system_index: int,
    bus_type: str,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> dict[str, Any]:
    """Enumerate all replays on a physical bus access (transient lookup).

    Returns: dict with system_index, bus_type, total_count, replays array
    Raises: BridgeOperationError on COM error
    """
    pba = _get_physical_bus_access(app, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    try:
        replays_collection = pba.Replays
        count = replays_collection.Count
    except Exception as exc:
        raise map_com_error(exc, interface="IBnReplays", method="Count") from exc

    try:
        replays_list = []
        for i in range(count):
            replay = replays_collection.Item(i)
            if replay:
                state_raw = replay.State
                state = _INT_TO_RUN_STATE.get(int(state_raw), str(state_raw))
                activated = bool(replay.Activated)
                config = replay.Configuration
                log_file_path = config.LogFileFullPath if config else ""
                replay_mode_raw = int(config.Mode) if config else 0
                replay_mode = _INT_TO_REPLAY_MODE.get(replay_mode_raw, str(replay_mode_raw))

                replays_list.append(
                    {
                        "name": replay.Name,
                        "state": state,
                        "activated": activated,
                        "log_file_path": log_file_path,
                        "replay_mode": replay_mode,
                    }
                )

        return {
            "system_index": system_index,
            "bus_type": bus_type,
            "total_count": len(replays_list),
            "replays": replays_list,
            "timestamp_utc": _timestamp_utc(),
        }

    except Exception as exc:
        raise map_com_error(exc, interface="IBnReplays", method="Item") from exc


# ── Tool 7: remove_replay ───────────────────────────────────────────────────────


def remove_replay(
    app: Any,
    replay_name: str,
    system_index: int,
    bus_type: str,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> dict[str, Any]:
    """Remove a specific replay (transient operation).

    Returns: dict with removed=True, replay_name
    Raises: BridgeOperationError on COM error
    """
    replay = _get_replay(app, replay_name, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    try:
        replay.Remove()
    except Exception as exc:
        raise _unknown_replay_outcome(exc, "remove", method="Remove") from exc

    return {
        "removed": True,
        "replay_name": replay_name,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 8: clear_all_replays ───────────────────────────────────────────────────


def _replay_scope(
    app: Any, pba: Any, system_index: int, bus_type: str, bus_platform_index: int, physical_bus_access_index: int
) -> str:
    return (
        f"bus replay clear_all on system {system_index} {bus_type} "
        f"(platform {bus_platform_index}, access {physical_bus_access_index}, "
        f"project_context {active_project_identity(app)}, access_identity {com_object_identity(pba)})"
    )


def preview_clear_all_replays(
    app: Any,
    system_index: int,
    bus_type: str,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> dict[str, Any]:
    """Read-only: list the replays clear_all would remove."""
    pba = _get_physical_bus_access(app, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    scope = _replay_scope(app, pba, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    names = collection_names(pba.Replays, interface="IBnReplays")
    return {"scope": scope, "items": names, "preview_token": preview_token(scope, names)}


def clear_all_replays(
    app: Any,
    system_index: int,
    bus_type: str,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
    expected_token: str | None = None,
) -> dict[str, Any]:
    """Remove all replays from a physical bus access (transient operation).

    Returns: dict with cleared=True, replays_removed count
    Raises: BridgeOperationError on COM error; PREVIEW_STALE when *expected_token* no longer matches
    """
    pba = _get_physical_bus_access(app, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    if expected_token is not None:
        scope = _replay_scope(app, pba, system_index, bus_type, bus_platform_index, physical_bus_access_index)
        require_unchanged(expected_token, scope, collection_names(pba.Replays, interface="IBnReplays"))
    try:
        replays = pba.Replays
        count = replays.Count
    except Exception as exc:
        raise map_com_error(exc, interface="IBnReplays", method="Count") from exc

    try:
        replays.Clear()
    except Exception as exc:
        raise _unknown_replay_outcome(exc, "clear_all", interface="IBnReplays", method="Clear") from exc

    return {
        "cleared": True,
        "replays_removed": count,
        "system_index": system_index,
        "bus_type": bus_type,
        "timestamp_utc": _timestamp_utc(),
    }


# ── Tool 9: set_replay_activated ────────────────────────────────────────────────


def set_replay_activated(
    app: Any,
    replay_name: str,
    system_index: int,
    bus_type: str,
    activated: bool,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> dict[str, Any]:
    """Set or clear the Activated flag on a replay.

    Returns: dict with activated flag, replay_name, state, previous_activated
    Raises: BridgeOperationError on COM error
    """
    replay = _get_replay(app, replay_name, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    try:
        previous_activated = bool(replay.Activated)
    except Exception as exc:
        raise map_com_error(exc, interface="IBnReplay", method="Activated") from exc

    try:
        # Set activation flag
        replay.Activated = activated

        state_raw = replay.State
        state_after = _INT_TO_RUN_STATE.get(int(state_raw), str(state_raw))

        return {
            "activated": activated,
            "replay_name": replay_name,
            "state": state_after,
            "previous_activated": previous_activated,
            "timestamp_utc": _timestamp_utc(),
        }

    except Exception as exc:
        raise _unknown_replay_outcome(exc, "activate", method="Activated") from exc


# ── rename_replay ─────────────────────────────────────────────────────────────


def rename_replay(
    app: Any,
    replay_name: str,
    new_name: str,
    system_index: int,
    bus_type: str,
    bus_platform_index: int = 0,
    physical_bus_access_index: int = 0,
) -> dict[str, Any]:
    """Rename an existing replay."""
    replay = _get_replay(app, replay_name, system_index, bus_type, bus_platform_index, physical_bus_access_index)
    try:
        replay.Name = new_name

        return {"old_name": replay_name, "new_name": new_name}

    except Exception as exc:
        raise _unknown_replay_outcome(exc, "rename", method="Name") from exc
