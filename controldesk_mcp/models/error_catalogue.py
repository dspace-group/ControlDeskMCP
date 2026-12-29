"""Authoritative metadata for error codes emitted by ControlDesk MCP."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final, Mapping

from controldesk_mcp.models.errors import ErrorCategory

ERROR_CODE_CATALOGUE_URI: Final[str] = "controldesk://server/error-catalogue"


@dataclass(frozen=True)
class ErrorCodeDefinition:
    """Documented behavior for one error code."""

    categories: tuple[ErrorCategory, ...]
    retryable: bool
    summary: str


_CATEGORY_CODES: Final[dict[ErrorCategory, frozenset[str]]] = {
    "CONNECTION": frozenset(
        """
        COM_ACTIVE_OBJECT_UNAVAILABLE
        COM_DISCONNECTED
        COM_FIXED_TARGET_MISMATCH
        COM_FIXED_TARGET_UNAVAILABLE
        COM_SERVER_EXEC_FAILED
        COM_SERVER_FAULT
        COM_SERVER_STOPPING
        COM_SERVER_UNAVAILABLE
        """.split()
    ),
    "UI_BLOCKING": frozenset({"COM_UI_BLOCKING"}),
    "PRECONDITION": frozenset(
        """
        APP_ATTACH_ONLY_SWITCH_UNSUPPORTED
        APP_ATTACH_ONLY_VERSION_CONFLICT
        APP_FIXED_TARGET_CONFLICT
        BRIDGE_BUS_ACCESS_NOT_FOUND
        BRIDGE_BUS_PLATFORM_NOT_FOUND
        BRIDGE_BUS_SYSTEM_NOT_FOUND
        BRIDGE_CALIBRATION_NOT_STARTED
        BRIDGE_DIAG_INTERFACE_NOT_FOUND
        BRIDGE_DIAG_INVALID_PHYSICAL_CONNECTION
        BRIDGE_DIAG_INVALID_PROTOCOL
        BRIDGE_DIAG_LINK_NOT_FOUND
        BRIDGE_DIAG_NO_DATABASE
        BRIDGE_DIAG_PLATFORM_CONNECTED
        BRIDGE_DIAG_PLATFORM_NOT_FOUND
        BRIDGE_DIAG_STATUS_SETTING_UNKNOWN
        BRIDGE_DIAG_VEHICLE_NOT_FOUND
        BRIDGE_DIAG_WRONG_TYPE
        BRIDGE_EXPERIMENT_NOT_FOUND
        BRIDGE_GROUP_NOT_FOUND
        BRIDGE_INSTRUMENT_NOT_FOUND
        BRIDGE_INTERNAL_ERROR
        BRIDGE_INVALID_ARGUMENT
        BRIDGE_INVALID_BUS_TYPE
        BRIDGE_INVALID_TIME_AXIS
        BRIDGE_LAYOUT_NOT_FOUND
        BRIDGE_LOGGER_ALREADY_RUNNING
        BRIDGE_LOGGER_NOT_FOUND
        BRIDGE_LOGGER_STATE_UNKNOWN
        BRIDGE_MEASUREMENT_ACTIVE
        BRIDGE_MONITOR_ALREADY_RUNNING
        BRIDGE_MONITOR_NOT_FOUND
        BRIDGE_MONITOR_STATE_UNKNOWN
        BRIDGE_NO_ACTIVE_LAYOUT
        BRIDGE_NO_BUS_NAVIGATOR
        BRIDGE_NO_DATA_SETS
        BRIDGE_NO_EXPERIMENT
        BRIDGE_NO_PROJECT
        BRIDGE_NO_ROOT
        BRIDGE_NO_VARIABLE_DESCRIPTION
        BRIDGE_PLATFORM_DISCONNECTED
        BRIDGE_PLATFORM_NOT_FOUND
        BRIDGE_PRECONDITION
        BRIDGE_PROJECT_NOT_FOUND
        BRIDGE_REPLAY_NOT_FOUND
        BRIDGE_ROOT_NOT_FOUND
        BRIDGE_SYSTEM_NOT_FOUND
        BRIDGE_VARIABLE_AMBIGUOUS
        BRIDGE_VARIABLE_DESCRIPTION_NOT_FOUND
        BRIDGE_VARIABLE_NOT_FOUND
        BRIDGE_VARIABLE_NOT_STRING
        BRIDGE_WINDOW_NOT_FOUND
        BRIDGE_WINDOW_NOT_NORMAL
        BRIDGE_WRONG_BITNESS
        BUS_REPLAY_ALREADY_RUNNING
        BUS_REPLAY_STATE_UNKNOWN
        CALIBRATION_NOT_RUNNING
        DATA_LOGGER_ALREADY_EXISTS
        DATA_LOGGER_NOT_FOUND
        DATA_LOGGER_PLATFORM_NOT_FOUND
        DEVICE_NOT_ONLINE
        EXPERIMENT_INACTIVE_CREATION_UNSUPPORTED
        EXPERIMENT_STATE_UNKNOWN
        INSTRUMENT_XY_PLOTTER_UNSUPPORTED
        MEASUREMENT_ALREADY_RUNNING
        MEASUREMENT_CONFIGURATION_UNKNOWN
        MEASUREMENT_NOT_RUNNING
        MEASUREMENT_PLATFORM_NOT_CONNECTED
        MEASUREMENT_PLATFORM_STATE_UNKNOWN
        MEASUREMENT_RASTER_NAME_EXISTS
        MEASUREMENT_RASTER_NOT_FOUND
        MEASUREMENT_RASTER_NOT_REMOVABLE
        MEASUREMENT_SIGNAL_LIST_EMPTY
        PLATFORM_CALIBRATION_ACTIVE
        PLATFORM_MEASUREMENT_ACTIVE
        PLATFORM_STATE_UNKNOWN
        PREVIEW_STALE
        PROJECT_OVERWRITE_UNSUPPORTED
        PROJECT_SETTINGS_UNSUPPORTED
        PROPOSED_CALIBRATION_NOT_ACTIVE
        READ_ONLY_MODE
        RECORDER_ALREADY_STARTED
        RECORDER_NOT_STARTED
        RECORDER_NOT_WAITING_FOR_TRIGGER
        TOOLSET_DISABLED
        TOOLSET_ENABLE_UNAVAILABLE
        VARIABLE_APPLICATION_STATE_UNKNOWN
        VARIABLE_INIT_ONLY_LOCKED
        VARIABLE_NOT_WRITABLE
        VARIABLE_PARENT_UNVERIFIED
        VARIABLE_TYPE_MISMATCH
        VARIABLE_WRITE_SAFETY_UNKNOWN
        """.split()
    ),
    "OPERATION": frozenset(
        """
        BRIDGE_INVALID_ARGUMENT
        BRIDGE_OPERATION_ERROR
        BRIDGE_OPERATION_FAILED
        BUS_LOGGER_START_OUTCOME_UNKNOWN
        BUS_LOGGER_STOP_OUTCOME_UNKNOWN
        BUS_MONITOR_START_OUTCOME_UNKNOWN
        BUS_MONITOR_STOP_OUTCOME_UNKNOWN
        BUS_REPLAY_ACTIVATE_OUTCOME_UNKNOWN
        BUS_REPLAY_CLEAR_ALL_OUTCOME_UNKNOWN
        BUS_REPLAY_CONFIGURE_OUTCOME_UNKNOWN
        BUS_REPLAY_CREATE_OUTCOME_UNKNOWN
        BUS_REPLAY_REMOVE_OUTCOME_UNKNOWN
        BUS_REPLAY_RENAME_OUTCOME_UNKNOWN
        BUS_REPLAY_START_OUTCOME_UNKNOWN
        BUS_REPLAY_STOP_OUTCOME_UNKNOWN
        CALIBRATION_OPERATION_OUTCOME_UNKNOWN
        CALIBRATION_STATE_UNKNOWN
        COM_DISPATCH_ERROR
        COM_MEMBER_NOT_FOUND
        COM_UNKNOWN_NAME
        COM_WRONG_THREAD
        DATA_LOGGER_OPERATION_OUTCOME_UNKNOWN
        DATA_SET_ACTIVATION_PARTIAL
        DIAG_DATABASE_FILE_SOURCE_PATH_INVALID
        DIAG_INTERFACE_SELECTION_OUTCOME_UNKNOWN
        DIAG_LINK_CONFIGURATION_OUTCOME_UNKNOWN
        DIAG_LINK_SELECTION_OUTCOME_UNKNOWN
        DIAG_ODX_FILE_OUTCOME_UNKNOWN
        DIAG_SELECTION_STATE_UNKNOWN
        DIAG_VEHICLE_SELECTION_OUTCOME_UNKNOWN
        INSTRUMENT_ADD_OUTCOME_UNKNOWN
        INSTRUMENT_ARRANGE_OUTCOME_UNKNOWN
        INSTRUMENT_CONFIGURE_OUTCOME_UNKNOWN
        INSTRUMENT_CONNECT_OUTCOME_UNKNOWN
        INSTRUMENT_DISCONNECT_OUTCOME_UNKNOWN
        INSTRUMENT_MOVE_OUTCOME_UNKNOWN
        INSTRUMENT_REMOVE_OUTCOME_UNKNOWN
        INSTRUMENT_SIGNAL_STATE_UNKNOWN
        LOG_ENUMERATION_FAILED
        MEASUREMENT_OPERATION_OUTCOME_UNKNOWN
        MEASUREMENT_RASTER_ADD_OUTCOME_UNKNOWN
        MEASUREMENT_STATE_UNKNOWN
        PLATFORM_OPERATION_OUTCOME_UNKNOWN
        PROPOSED_CALIBRATION_OUTCOME_UNKNOWN
        PROPOSED_CALIBRATION_STATE_UNKNOWN
        RECORDER_CONFIGURE_OUTCOME_UNKNOWN
        RECORDER_OPERATION_OUTCOME_UNKNOWN
        RECORDER_START_REFUSED
        RECORDER_STATE_UNKNOWN
        RECORDER_STOP_CONDITION_OUTCOME_UNKNOWN
        VARIABLE_WRITE_OUTCOME_UNKNOWN
        WINDOW_VISIBILITY_UNKNOWN
        """.split()
    ),
    "VERSION_MISMATCH": frozenset({"COM_VERSION_MISMATCH"}),
    "TIMEOUT": frozenset({"COM_BUSY", "COM_TIMEOUT"}),
    "INPUT_VALIDATION": frozenset(
        """
        BRIDGE_BAD_INPUT
        EXPERIMENT_INACTIVE_CREATION_UNSUPPORTED
        INVALID_ACTION
        INVALID_ARGUMENT
        INVALID_PARAM
        MISSING_PARAM
        VARIABLE_NOT_FOUND
        VARIABLE_RESOLUTION_AMBIGUOUS
        VARIABLE_RESOLUTION_FAILED
        """.split()
    ),
    "SYSTEM": frozenset(
        {
            "BRIDGE_ACCESS_DENIED",
            "BRIDGE_NOT_LICENSED",
            "BRIDGE_OUT_OF_MEMORY",
            "COM_TYPE_LIBRARY_UNAVAILABLE",
            "TOOL_OUTCOME_UNKNOWN",
        }
    ),
    "UNKNOWN": frozenset({"BRIDGE_ERROR", "BRIDGE_NOT_INSTALLED", "BRIDGE_UNKNOWN", "ECU_DIAG_SETUP_RESULT_MISSING"}),
}

_RETRYABLE_CODES: Final[frozenset[str]] = frozenset({"BRIDGE_OUT_OF_MEMORY", "COM_BUSY", "COM_SERVER_FAULT"})

_ACRONYMS: Final[frozenset[str]] = frozenset({"APP", "COM", "DIAG", "ECU", "MCP", "ODX", "UI"})
_SUMMARY_OVERRIDES: Final[dict[str, str]] = {
    "BRIDGE_ERROR": "A ControlDesk bridge error occurred.",
    "BRIDGE_INVALID_ARGUMENT": "ControlDesk rejected an argument as invalid.",
    "BRIDGE_NOT_INSTALLED": "No ControlDesk installation was found.",
    "BRIDGE_NO_EXPERIMENT": "No experiment is currently open.",
    "BRIDGE_NO_PROJECT": "No project is currently open.",
    "BRIDGE_UNKNOWN": "The bridge could not determine the cause of the failure.",
    "COM_BUSY": "The call did not start because an earlier ControlDesk call is still running; nothing was executed.",
    "COM_SERVER_EXEC_FAILED": "ControlDesk could not start or accept COM activation.",
    "EXPERIMENT_INACTIVE_CREATION_UNSUPPORTED": ("ControlDesk cannot create a new experiment without activating it."),
    "PREVIEW_STALE": ("The preview token no longer matches the current target, options or items; nothing was changed."),
    "TOOL_OUTCOME_UNKNOWN": (
        "The tool may have changed ControlDesk state, but its final outcome could not be confirmed."
    ),
}


def _summary_for(error_code: str) -> str:
    if error_code in _SUMMARY_OVERRIDES:
        return _SUMMARY_OVERRIDES[error_code]
    words = [word if word in _ACRONYMS else word.lower() for word in error_code.split("_")]
    words[0] = words[0] if words[0] in _ACRONYMS else words[0].capitalize()
    return f"{' '.join(words)}."


_ALL_CODES = frozenset().union(*_CATEGORY_CODES.values())
ERROR_CODE_CATALOGUE: Final[dict[str, ErrorCodeDefinition]] = {
    error_code: ErrorCodeDefinition(
        categories=tuple(sorted(category for category, codes in _CATEGORY_CODES.items() if error_code in codes)),
        retryable=error_code in _RETRYABLE_CODES,
        summary=_summary_for(error_code),
    )
    for error_code in sorted(_ALL_CODES)
}

ERROR_CODE_GROUPS: Final[dict[str, tuple[str, ...]]] = {
    "request": ("INVALID_ARGUMENT",),
    "tool_access": ("TOOLSET_DISABLED",),
    "connection": (
        "COM_ACTIVE_OBJECT_UNAVAILABLE",
        "COM_BUSY",
        "COM_DISCONNECTED",
        "COM_FIXED_TARGET_MISMATCH",
        "COM_FIXED_TARGET_UNAVAILABLE",
        "COM_SERVER_EXEC_FAILED",
        "COM_SERVER_FAULT",
        "COM_SERVER_STOPPING",
        "COM_SERVER_UNAVAILABLE",
        "COM_TIMEOUT",
        "COM_UI_BLOCKING",
        "COM_VERSION_MISMATCH",
    ),
    "bridge": (
        "BRIDGE_INVALID_ARGUMENT",
        "BRIDGE_OPERATION_ERROR",
        "BRIDGE_OPERATION_FAILED",
        "BRIDGE_UNKNOWN",
        "COM_DISPATCH_ERROR",
        "COM_MEMBER_NOT_FOUND",
        "COM_UNKNOWN_NAME",
        "COM_WRONG_THREAD",
    ),
    "system": (
        "BRIDGE_ACCESS_DENIED",
        "BRIDGE_NOT_LICENSED",
        "BRIDGE_OUT_OF_MEMORY",
        "COM_TYPE_LIBRARY_UNAVAILABLE",
    ),
    "mutation": ("READ_ONLY_MODE", "TOOL_OUTCOME_UNKNOWN"),
}


def tool_error_codes_uri(tool_name: str) -> str:
    """Return the resource URI that lists the error codes declared for one tool."""
    return f"{ERROR_CODE_CATALOGUE_URI}/{tool_name}"


def expand_error_code_declaration(declaration: Mapping[str, Any]) -> dict[str, list[dict[str, object]]]:
    """Resolve a tool's ``error_code_declaration`` metadata into full definitions per action.

    Action-specific codes come first with source ``"action"``; group codes follow
    with their group name as source. A code is listed once, under its first source.
    """
    tool_groups = list(declaration.get("groups", []))
    expanded: dict[str, list[dict[str, object]]] = {}
    for action, action_declaration in declaration.get("actions", {}).items():
        sources = [(code, "action") for code in action_declaration.get("codes", [])]
        for group in [*action_declaration.get("groups", []), *tool_groups]:
            sources.extend((code, group) for code in ERROR_CODE_GROUPS[group])
        entries: dict[str, dict[str, object]] = {}
        for code, source in sources:
            if code in entries:
                continue
            definition = ERROR_CODE_CATALOGUE[code]
            entries[code] = {
                "code": code,
                "source": source,
                "categories": list(definition.categories),
                "retryable": definition.retryable,
                "summary": definition.summary,
            }
        expanded[action] = list(entries.values())
    return expanded
