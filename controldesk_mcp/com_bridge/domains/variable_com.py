"""COM wrappers for ControlDesk variable read/write interfaces.

All functions must be called on the STA thread via com_bridge.dispatch().

COM entry points:
  - app.ActiveExperiment.Platforms.Item(n).ActiveVariableDescription.Variables
    (IXaVariables)
  - app.ActiveExperiment.Platforms.Item(n).ActiveVariableDescription.DataSets
    (IXaDataSets)
  - app.ActiveExperiment.Platforms.Item(n).VariableDescriptions
    (IXaVariableDescriptions)

Prerequisites for variable read/write tools:
  - An active variable description must be available.
  - To access hardware or VEOS memory, the platform must be connected and
    online calibration must be started. Otherwise, parameter access can use
    ControlDesk's mirrored memory.
  - For devices with separate memory pages, writing requires the working page.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from controldesk_mcp.com_bridge.domains.measurement_com import is_measurement_running
from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeError, BridgeOperationError, BridgePreconditionError

# ── Internal helpers ──────────────────────────────────────────────────────────


def _utc_now() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _safe_to_list(com_value: Any) -> list:
    """Convert a COM SAFEARRAY / tuple / single value to a flat Python list."""
    if com_value is None:
        return []
    if isinstance(com_value, (list, tuple)):
        result = list(com_value)
        # Flatten 2D SAFEARRAY (tuple of tuples) e.g. from axis ValueConverted
        if result and isinstance(result[0], (list, tuple)):
            return [item for row in result for item in row]
        return result
    try:
        result = list(com_value)
        if result and isinstance(result[0], (list, tuple)):
            return [item for row in result for item in row]
        return result
    except TypeError:
        return [com_value]


def _require_active_experiment(app: Any) -> Any:
    """Return app.ActiveExperiment or raise BridgePreconditionError."""
    try:
        exp = app.ActiveExperiment
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="ActiveExperiment") from exc
    if exp is None:
        raise BridgePreconditionError(
            "No active experiment open. Call controldesk_project_experiment_manage with action='activate' first.",
            error_code="BRIDGE_NO_EXPERIMENT",
            recovery_hint="Load and activate an experiment before calling variable tools.",
        )
    return exp


_MAX_PLATFORM_DEPTH = 4


def _platform_name(plat: Any) -> str:
    try:
        name = plat.Name
    except Exception:  # noqa: BLE001
        return ""
    return name if isinstance(name, str) else ""


def _sub_platforms(plat: Any) -> list[Any]:
    """Return nested platforms, e.g. application processes of a multi-application SDF."""
    try:
        children = plat.Platforms
        count = children.Count
    except Exception:  # noqa: BLE001 - platform types without sub-platforms
        return []
    if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
        return []
    result = []
    for i in range(count):
        try:
            result.append(children.Item(i))
        except Exception as exc:
            raise map_com_error(exc, interface="IXaPlatforms", method="Item") from exc
    return result


def _iter_platforms(app: Any) -> list[Any]:
    """Return all experiment platforms depth-first, parents before their sub-platforms."""
    _require_active_experiment(app)
    try:
        platforms = app.ActiveExperiment.Platforms
        count = int(platforms.Count)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperimentPlatforms", method="Count") from exc

    result: list[Any] = []

    def _walk(plat: Any, depth: int) -> None:
        result.append(plat)
        if depth < _MAX_PLATFORM_DEPTH:
            for child in _sub_platforms(plat):
                _walk(child, depth + 1)

    for i in range(0, count):
        try:
            plat = platforms.Item(i)
        except Exception:  # noqa: BLE001
            continue
        _walk(plat, 1)
    return result


def _get_platform(app: Any, platform_name: str) -> Any:
    """Return the platform named *platform_name*, including nested sub-platforms."""
    _require_active_experiment(app)
    try:
        return app.ActiveExperiment.Platforms.Item(platform_name)
    except Exception as exc:
        for plat in _iter_platforms(app):
            if _platform_name(plat) == platform_name:
                return plat
        raise BridgePreconditionError(
            f"Platform '{platform_name}' not found in the active experiment. "
            "Use controldesk_platform_query with action='list' to enumerate valid names.",
            error_code="BRIDGE_PLATFORM_NOT_FOUND",
            recovery_hint="Use controldesk_platform_query with action='list' to get the current platform names.",
        ) from exc


def _active_description_scopes(app: Any) -> list[tuple[str, Any]]:
    """Return (platform name, active variable description) for every platform that has one."""
    scopes: list[tuple[str, Any]] = []
    for plat in _iter_platforms(app):
        try:
            var_desc = plat.ActiveVariableDescription
        except Exception:  # noqa: BLE001
            continue
        if var_desc is not None:
            scopes.append((_platform_name(plat), var_desc))
    return scopes


_NO_VARIABLES_HINT = (
    "Ensure a variable description is loaded and active. For a multi-application SDF, its applications must "
    "be loaded on the platform so their sub-platforms expose variables."
)


class _VariableScopes:
    """Variable collections of all platforms and sub-platforms with an active variable description."""

    def __init__(self, scopes: list[tuple[str, Any]]) -> None:
        self.scopes = scopes

    def resolve(self, identifier: str, search_mode: str) -> Any:
        method = "ItemByPath" if search_mode == "path" else "Item"
        matches: list[tuple[str, Any]] = []
        for platform_name, variables in self.scopes:
            try:
                matches.append((platform_name, getattr(variables, method)(identifier)))
            except Exception:  # noqa: BLE001 - not present in this description
                continue
        if not matches:
            if search_mode == "path":
                raise BridgePreconditionError(
                    f"Variable with path '{identifier}' not found in the active variable "
                    "description. Verify the path format is correct "
                    "(e.g., 'XCP()://VariableName').",
                    error_code="BRIDGE_VARIABLE_NOT_FOUND",
                    recovery_hint="Use controldesk_variable_list with action='list_all' or "
                    "controldesk_variable_find to discover valid paths.",
                )
            raise BridgePreconditionError(
                f"Variable '{identifier}' not found in the active variable description. "
                "Variable names are case-sensitive.",
                error_code="BRIDGE_VARIABLE_NOT_FOUND",
                recovery_hint="Use controldesk_variable_list with action='list_all' to discover available "
                "variable names.",
            )
        if len(matches) > 1 and len({_connection_path(var) for _, var in matches}) != 1:
            platforms = ", ".join(sorted({name or "<unnamed>" for name, _ in matches}))
            raise BridgePreconditionError(
                f"Variable '{identifier}' matches variables on several platforms ({platforms}).",
                error_code="BRIDGE_VARIABLE_AMBIGUOUS",
                recovery_hint="Use the full connection path shown by controldesk_variable_find or the "
                "ControlDesk Variables pane.",
            )
        return matches[0][1]


def _connection_path(var: Any) -> str | None:
    try:
        path = var.Identifier.ConnectionPath
    except Exception:  # noqa: BLE001
        return None
    return path if isinstance(path, str) and path else None


def _get_active_variables(app: Any) -> _VariableScopes:
    """Return the variable collections of all platforms and sub-platforms with variables.

    Raises BridgePreconditionError if no such platform exists.
    """
    collections: list[tuple[str, Any]] = []
    for platform_name, var_desc in _active_description_scopes(app):
        try:
            variables = var_desc.Variables
        except Exception:  # noqa: BLE001
            continue
        if variables is not None:
            collections.append((platform_name, variables))
    if not collections:
        raise BridgePreconditionError(
            "No platform has an active variable description with accessible variables.",
            error_code="BRIDGE_NO_VARIABLE_DESCRIPTION",
            recovery_hint=_NO_VARIABLES_HINT,
        )
    return _VariableScopes(collections)


def _lookup_variable(variables: _VariableScopes, identifier: str, search_mode: str | None) -> Any:
    """Look up a variable by name (Item) or path (ItemByPath) across all variable scopes."""
    if search_mode is None:
        search_mode = "path" if "://" in identifier else "name"
    return variables.resolve(identifier, search_mode)


# VariableType enum from the ControlDesk automation type library.
_VARIABLE_TYPE_NAME: dict[int, str] = {
    0: "Parameter",
    1: "Curve",
    2: "Map",
    4: "ValueBlock",
    5: "String",
    6: "CommonAxis",
    7: "Measurement",
    15: "Calculated",
    16: "MeasurementArray",
    17: "Struct",
    18: "StructArray",
}


def _variable_type_str(var: Any) -> str:
    """Return the type name for a variable COM object, or the raw value if unmapped."""
    try:
        raw = var.Type
    except Exception:  # noqa: BLE001
        return "Unknown"
    try:
        return _VARIABLE_TYPE_NAME.get(int(raw), str(raw))
    except (TypeError, ValueError):
        return str(raw)


_READ_TYPE_FOR_VARIABLE_TYPE: dict[str, str] = {
    "Parameter": "scalar",
    "Measurement": "scalar",
    "Calculated": "scalar",
    "Curve": "curve",
    "Map": "map",
    "String": "string",
    "ValueBlock": "array_element",
    "MeasurementArray": "array_element",
}


def _measurement_read_warnings(app: Any, variable_type: str, value: Any) -> list[dict[str, str]]:
    if value is not None or variable_type not in {"Measurement", "MeasurementArray"}:
        return []
    if is_measurement_running(app):
        return []
    return [
        {
            "code": "MEASUREMENT_NOT_RUNNING",
            "message": "Measurement is not running; the measurement signal value is unavailable.",
        }
    ]


def _require_variable_type(var: Any, expected: str, target: str) -> None:
    """Reject a known variable type that differs from *expected*; unknown types fall through to COM."""
    actual = _variable_type_str(var)
    if actual == expected or actual not in _VARIABLE_TYPE_NAME.values():
        return
    suggestion = _READ_TYPE_FOR_VARIABLE_TYPE.get(actual)
    hint = (
        f"Use read_type/action '{suggestion}' for {actual} variables."
        if suggestion
        else f"{actual} variables cannot be accessed as {expected}."
    )
    if suggestion == "array_element":
        hint += " List element paths with controldesk_variable_list with action='list_array_elements'."
    raise BridgePreconditionError(
        f"Variable '{target}' is a {actual}, not a {expected}.",
        error_code="VARIABLE_TYPE_MISMATCH",
        recovery_hint=hint,
    )


def _com_bool(value: Any) -> bool | None:
    """Convert a COM Boolean without treating unexpected values as false."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (-1, 0, 1):
        return value != 0
    return None


def _require_boolean_property(obj: Any, property_name: str, target: str) -> bool:
    try:
        value = _com_bool(getattr(obj, property_name))
    except Exception as exc:
        raise BridgePreconditionError(
            f"Cannot read {property_name} for '{target}'; the write was not attempted.",
            error_code="VARIABLE_WRITE_SAFETY_UNKNOWN",
            recovery_hint="Verify the variable's write permissions and initialization restriction in ControlDesk.",
        ) from exc
    if value is None:
        raise BridgePreconditionError(
            f"Cannot determine {property_name} for '{target}'; the write was not attempted.",
            error_code="VARIABLE_WRITE_SAFETY_UNKNOWN",
            recovery_hint="Verify the variable's write permissions and initialization restriction in ControlDesk.",
        )
    return value


def _require_writable(obj: Any, target: str) -> None:
    if not _require_boolean_property(obj, "IsWritable", target):
        raise BridgePreconditionError(
            f"Variable '{target}' is not writable.",
            error_code="VARIABLE_NOT_WRITABLE",
            recovery_hint="Choose a writable variable or verify the active variable description.",
        )


def _require_writable_variable(app: Any, var: Any, target: str) -> None:
    """Check write restrictions immediately before mutation on the STA thread."""
    _require_writable(var, target)
    if not _require_boolean_property(var, "IsChangeableOnlyDuringInitialization", target):
        return

    try:
        platform_name = var.Identifier.PlatformName
        if not isinstance(platform_name, str) or not platform_name.strip():
            raise ValueError("variable has no platform name")
        platform = _get_platform(app, platform_name)
        try:
            sub_platforms = platform.Platforms
        except AttributeError:
            has_sub_platforms = False
        else:
            count = sub_platforms.Count
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise ValueError("invalid sub-platform count")
            has_sub_platforms = count > 0
        state = None if has_sub_platforms else platform.RealTimeApplication.State
    except Exception as exc:
        raise BridgePreconditionError(
            f"Cannot establish the real-time application state for '{target}'; the write was not attempted.",
            error_code="VARIABLE_APPLICATION_STATE_UNKNOWN",
            recovery_hint="Verify the variable's platform and its real-time application state in ControlDesk.",
        ) from exc

    if has_sub_platforms:
        raise BridgePreconditionError(
            f"Cannot verify the owning application for initialization-only variable '{target}' on a "
            "platform with sub-platforms; the write was not attempted.",
            error_code="VARIABLE_APPLICATION_STATE_UNKNOWN",
            recovery_hint=(
                "The parent platform's state may not represent the variable's application. "
                "Use a supported ControlDesk workflow after verifying the owning application is stopped."
            ),
        )

    if not isinstance(state, int) or isinstance(state, bool) or state not in (2, 7):
        raise BridgePreconditionError(
            f"Variable '{target}' is initialization-only and its real-time application is not confirmed stopped.",
            error_code="VARIABLE_INIT_ONLY_LOCKED",
            recovery_hint=(
                "Check the real-time application state. Only documented Stopped or StoppedFromFlash states "
                "are accepted; a stopped calibration session is not sufficient."
            ),
        )


def _require_writable_axis(app: Any, axis: Any, target: str) -> None:
    try:
        axis_type = axis.AxisType
    except Exception as exc:
        raise BridgePreconditionError(
            f"Cannot determine the axis type for '{target}'; the write was not attempted.",
            error_code="VARIABLE_WRITE_SAFETY_UNKNOWN",
            recovery_hint="Inspect the axis type and write permissions in ControlDesk.",
        ) from exc
    if not isinstance(axis_type, int) or isinstance(axis_type, bool) or axis_type not in (0, 1, 2):
        raise BridgePreconditionError(
            f"Unrecognized axis type for '{target}'; the write was not attempted.",
            error_code="VARIABLE_WRITE_SAFETY_UNKNOWN",
            recovery_hint="Inspect the axis type and write permissions in ControlDesk.",
        )
    if axis_type == 1:
        raise BridgePreconditionError(
            f"Axis for '{target}' is fixed and cannot be written.",
            error_code="VARIABLE_NOT_WRITABLE",
            recovery_hint="Omit the fixed axis values or choose a writable axis.",
        )
    if axis_type == 2:
        _require_writable_variable(app, axis, f"{target} common axis")


def _unknown_write_outcome(exc: Exception, target: str, interface: str, method: str) -> BridgeOperationError:
    mapped = map_com_error(exc, interface=interface, method=method)
    recovery_hint = (
        "Inspect the target values and ControlDesk/platform state before retrying; "
        "offline parameter reads can show mirrored values."
    )
    if mapped.error_code == "DEVICE_NOT_ONLINE":
        recovery_hint = f"{recovery_hint} {mapped.recovery_hint}"
    error = BridgeOperationError(
        f"Write to '{target}' did not return a confirmed result and may have changed values. "
        f"ControlDesk reported {mapped.error_code}: {mapped}",
        error_code="VARIABLE_WRITE_OUTCOME_UNKNOWN",
        hresult=mapped.hresult,
        recovery_hint=recovery_hint,
    )
    error.com_interface = mapped.com_interface
    error.com_method = mapped.com_method
    return error


def _variable_metadata(var: Any) -> dict[str, Any]:
    """Build the full metadata dict for a variable COM object."""
    meta: dict[str, Any] = {"variable_type": _variable_type_str(var)}

    # Identifier
    identifier: dict[str, Any] = {}
    try:
        ident = var.Identifier
        try:
            identifier["unique_name"] = str(ident.UniqueName)
        except Exception:  # noqa: BLE001
            pass
        try:
            identifier["path"] = str(ident.Path)
        except Exception:  # noqa: BLE001
            pass
        try:
            identifier["connection_path"] = str(ident.ConnectionPath)
        except Exception:  # noqa: BLE001
            pass
        try:
            identifier["uri"] = str(ident.URI)
        except Exception:  # noqa: BLE001
            pass
        try:
            platform_name = ident.PlatformName
            if isinstance(platform_name, str) and platform_name:
                identifier["platform_name"] = platform_name
        except Exception:  # noqa: BLE001
            pass
        try:
            identifier["raster_name"] = str(ident.RasterName)
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pass
    meta["identifier"] = identifier

    # Name (top-level convenience field)
    meta["name"] = identifier.get("unique_name", "")

    # Readability / writability
    try:
        meta["is_readable"] = bool(var.IsReadable)
    except Exception:  # noqa: BLE001
        meta["is_readable"] = True
    try:
        meta["is_writable"] = _com_bool(var.IsWritable)
    except Exception:  # noqa: BLE001
        meta["is_writable"] = None
    try:
        meta["is_changeable_only_during_initialization"] = _com_bool(var.IsChangeableOnlyDuringInitialization)
    except Exception:  # noqa: BLE001
        meta["is_changeable_only_during_initialization"] = None

    # Limits
    try:
        meta["hard_limits"] = {
            "min": float(var.HardLimits.Minimum),
            "max": float(var.HardLimits.Maximum),
        }
    except Exception:  # noqa: BLE001
        pass
    try:
        meta["weak_limits"] = {
            "min": float(var.WeakLimits.Minimum),
            "max": float(var.WeakLimits.Maximum),
        }
    except Exception:  # noqa: BLE001
        pass

    # Unit
    try:
        meta["unit"] = str(var.Unit)
    except Exception:  # noqa: BLE001
        meta["unit"] = ""

    # Description
    try:
        description = var.Description
        meta["description"] = "" if description is None else str(description)
    except Exception:  # noqa: BLE001
        meta["description"] = ""

    return meta


# ── Tool 1 — find_variable ────────────────────────────────────────────────────


def find_variable(app: Any, identifier: str, search_mode: str | None = None) -> dict[str, Any]:
    """Find a variable by name or path and return full metadata."""
    variables = _get_active_variables(app)
    try:
        var = _lookup_variable(variables, identifier, search_mode)
    except BridgePreconditionError as exc:
        if exc.error_code != "BRIDGE_VARIABLE_NOT_FOUND":
            raise
        return {"found": False}
    meta = _variable_metadata(var)
    meta["found"] = True
    return meta


# ── Tool 2 — list_all_variables ───────────────────────────────────────────────


def list_all_variables(app: Any) -> dict[str, Any]:
    """Enumerate all variables grouped by type."""
    scopes = _get_active_variables(app).scopes
    multiple_scopes = len(scopes) > 1
    total_count = 0
    by_type: dict[str, list[dict[str, Any]]] = {}
    for platform_name, variables in scopes:
        try:
            count = int(variables.Count)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaVariables", method="Count") from exc
        total_count += count
        _append_variables_by_type(variables, count, by_type, platform_name if multiple_scopes else None)

    return {"total_count": total_count, "by_type": by_type}


def _append_variables_by_type(
    variables: Any, count: int, by_type: dict[str, list[dict[str, Any]]], platform_name: str | None
) -> None:
    for i in range(0, count):
        try:
            var = variables.Item(i)
            var_type = _variable_type_str(var)
            entry: dict[str, Any] = {}
            try:
                entry["name"] = str(var.Identifier.UniqueName)
            except Exception:  # noqa: BLE001
                entry["name"] = f"[{i}]"
            try:
                entry["is_readable"] = bool(var.IsReadable)
            except Exception:  # noqa: BLE001
                entry["is_readable"] = True
            try:
                entry["is_writable"] = bool(var.IsWritable)
            except Exception:  # noqa: BLE001
                entry["is_writable"] = False
            try:
                entry["unit"] = str(var.Unit)
            except Exception:  # noqa: BLE001
                entry["unit"] = ""
            try:
                entry["connection_path"] = str(var.Identifier.Path)
            except Exception:  # noqa: BLE001
                entry["connection_path"] = ""
            if platform_name is not None:
                entry["platform_name"] = platform_name
            by_type.setdefault(var_type, []).append(entry)
        except Exception:  # noqa: BLE001
            continue


# ── Tool 3 — get_variable_info (alias to find_variable) ──────────────────────


def get_variable_info(app: Any, variable_name: str) -> dict[str, Any]:
    """Return full metadata for a named variable (alias to find_variable)."""
    return find_variable(app, variable_name)


# ── Tool 4 — read_scalar_variable ─────────────────────────────────────────────


def read_scalar_variable(app: Any, variable_name: str, value_format: str = "Converted") -> dict[str, Any]:
    """Read the current value of a scalar variable."""
    variables = _get_active_variables(app)
    var = _lookup_variable(variables, variable_name, None)
    method = "ValueSource" if value_format == "Source" else "ValueConverted"
    try:
        if value_format == "Source":
            raw_value = var.ValueSource
        else:
            raw_value = var.ValueConverted

        # Convert to a JSON-serialisable scalar
        try:
            value = float(raw_value)
            if value.is_integer():
                value = int(value)
        except (TypeError, ValueError):
            value = raw_value

        unit = ""
        try:
            unit = str(var.Unit)
        except Exception:  # noqa: BLE001
            pass

        variable_type = _variable_type_str(var)
        return {
            "variable_name": variable_name,
            "variable_type": variable_type,
            "value": value,
            "value_format": value_format,
            "unit": unit if value_format != "Source" else "raw",
            "timestamp_utc": _utc_now(),
            "warnings": _measurement_read_warnings(app, variable_type, value),
        }
    except BridgeError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaVariableBase", method=method) from exc


# ── Tool 5 — write_scalar_variable ────────────────────────────────────────────


def write_scalar_variable(
    app: Any,
    variable_name: str,
    value: float | int | str,
    value_format: str = "Converted",
) -> dict[str, Any]:
    """Write a new value to a scalar parameter variable."""
    variables = _get_active_variables(app)
    var = _lookup_variable(variables, variable_name, None)
    _require_writable_variable(app, var, variable_name)
    try:
        if value_format == "Source":
            var.ValueSource = value
        else:
            var.ValueConverted = value
    except Exception as exc:
        raise _unknown_write_outcome(exc, variable_name, "IXaParameterVariable", "Value(set)") from exc

    try:
        unit = ""
        try:
            unit = str(var.Unit)
        except Exception:  # noqa: BLE001
            pass

        return {
            "written": True,
            "variable_name": variable_name,
            "variable_type": _variable_type_str(var),
            "value_written": value,
            "value_format": value_format,
            "unit": unit if value_format != "Source" else "raw",
            "timestamp_utc": _utc_now(),
        }
    except (BridgeOperationError, BridgePreconditionError):
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaParameterVariable", method="ValueConverted(set)") from exc


# ── Tool 6 — read_curve_variable ──────────────────────────────────────────────


def read_curve_variable(app: Any, variable_name: str, value_format: str = "Converted") -> dict[str, Any]:
    """Read axis and function values from a 1-D curve variable."""
    variables = _get_active_variables(app)
    var = _lookup_variable(variables, variable_name, None)
    _require_variable_type(var, "Curve", variable_name)
    try:
        axis = var.Axis
        func_vals = var.FunctionValues

        if value_format == "Source":
            axis_values = _safe_to_list(axis.ValueSource)
            func_values = _safe_to_list(func_vals.ValueSource)
        else:
            axis_values = _safe_to_list(axis.ValueConverted)
            func_values = _safe_to_list(func_vals.ValueConverted)

        axis_unit = ""
        func_unit = ""
        try:
            axis_unit = str(axis.Unit)
        except Exception:  # noqa: BLE001
            pass
        try:
            func_unit = str(func_vals.Unit)
        except Exception:  # noqa: BLE001
            pass

        return {
            "variable_name": variable_name,
            "variable_type": "Curve",
            "axis": {
                "size": len(axis_values),
                "values": [float(v) for v in axis_values],
                "unit": axis_unit,
            },
            "function_values": {
                "size": len(func_values),
                "values": [float(v) for v in func_values],
                "unit": func_unit,
            },
            "value_format": value_format,
            "timestamp_utc": _utc_now(),
        }
    except (BridgeOperationError, BridgePreconditionError):
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaCurveVariable", method="Axis") from exc


# ── Tool 7 — write_curve_variable ─────────────────────────────────────────────


def write_curve_variable(
    app: Any,
    variable_name: str,
    function_values: list,
    axis_values: list | None = None,
    value_format: str = "Converted",
) -> dict[str, Any]:
    """Write function values (and optionally axis) to a 1-D curve variable."""
    variables = _get_active_variables(app)
    var = _lookup_variable(variables, variable_name, None)
    _require_variable_type(var, "Curve", variable_name)
    _require_writable_variable(app, var, variable_name)
    try:
        func_vals = var.FunctionValues
        axis = var.Axis if axis_values is not None else None
        if axis_values is not None:
            _require_writable_axis(app, axis, variable_name)
        axis_written = 0

        try:
            if value_format == "Source":
                func_vals.ValueSource = tuple(function_values)
                if axis is not None and axis_values is not None:
                    axis.ValueSource = tuple(axis_values)
                    axis_written = len(axis_values)
            else:
                func_vals.ValueConverted = tuple(function_values)
                if axis is not None and axis_values is not None:
                    axis.ValueConverted = tuple(axis_values)
                    axis_written = len(axis_values)
        except Exception as exc:
            raise _unknown_write_outcome(exc, variable_name, "IXaCurveVariable", "Value(set)") from exc

        return {
            "written": True,
            "variable_name": variable_name,
            "variable_type": "Curve",
            "function_values_written": len(function_values),
            "axis_values_written": axis_written,
            "function_values_count": len(function_values),
            "axis_values_count": axis_written,
            "value_format": value_format,
            "timestamp_utc": _utc_now(),
        }
    except (BridgeOperationError, BridgePreconditionError):
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaCurveVariable", method="FunctionValues.ValueConverted(set)") from exc


# ── Tool 8 — read_map_variable ────────────────────────────────────────────────


def read_map_variable(app: Any, variable_name: str, value_format: str = "Converted") -> dict[str, Any]:
    """Read X axis, Y axis, and 2-D function matrix from a map variable."""
    variables = _get_active_variables(app)
    var = _lookup_variable(variables, variable_name, None)
    _require_variable_type(var, "Map", variable_name)
    try:
        x_axis = var.XAxis
        y_axis = var.YAxis
        func_vals = var.FunctionValues

        if value_format == "Source":
            x_values = _safe_to_list(x_axis.ValueSource)
            y_values = _safe_to_list(y_axis.ValueSource)
            raw_2d = func_vals.ValueSource
        else:
            x_values = _safe_to_list(x_axis.ValueConverted)
            y_values = _safe_to_list(y_axis.ValueConverted)
            raw_2d = func_vals.ValueConverted

        cols = len(x_values)  # x_count
        rows = len(y_values)  # y_count

        # COM stores FunctionValues as [x_count][y_count] (x-major).
        # Convert to user-friendly [y_count][x_count] (y-major) by transposing.
        matrix: list[list[float]] = []
        if cols > 0 and rows > 0 and raw_2d:
            for y in range(rows):
                matrix.append([float(raw_2d[x][y]) for x in range(cols)])
        else:
            flat_values = _safe_to_list(raw_2d)
            matrix = [[float(v) for v in flat_values]]

        x_unit = ""
        y_unit = ""
        func_unit = ""
        try:
            x_unit = str(x_axis.Unit)
        except Exception:  # noqa: BLE001
            pass
        try:
            y_unit = str(y_axis.Unit)
        except Exception:  # noqa: BLE001
            pass
        try:
            func_unit = str(func_vals.Unit)
        except Exception:  # noqa: BLE001
            pass

        return {
            "variable_name": variable_name,
            "variable_type": "Map",
            "x_axis": {
                "size": cols,
                "values": [float(v) for v in x_values],
                "unit": x_unit,
            },
            "y_axis": {
                "size": rows,
                "values": [float(v) for v in y_values],
                "unit": y_unit,
            },
            "function_values": {
                "rows": rows,
                "cols": cols,
                "values": matrix,
                "unit": func_unit,
            },
            "value_format": value_format,
            "timestamp_utc": _utc_now(),
        }
    except (BridgeOperationError, BridgePreconditionError):
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMapVariable", method="XAxis") from exc


# ── Tool 9 — write_map_variable ───────────────────────────────────────────────


def write_map_variable(
    app: Any,
    variable_name: str,
    function_values: list[list],
    x_axis_values: list | None = None,
    y_axis_values: list | None = None,
    value_format: str = "Converted",
) -> dict[str, Any]:
    """Write function matrix (and optionally axes) to a 2-D map variable."""
    variables = _get_active_variables(app)
    var = _lookup_variable(variables, variable_name, None)
    _require_variable_type(var, "Map", variable_name)
    _require_writable_variable(app, var, variable_name)
    try:
        func_vals = var.FunctionValues
        x_axis = var.XAxis if x_axis_values is not None else None
        y_axis = var.YAxis if y_axis_values is not None else None
        if x_axis_values is not None:
            _require_writable_axis(app, x_axis, variable_name)
        if y_axis_values is not None:
            _require_writable_axis(app, y_axis, variable_name)

        # User provides function_values in y-major [y_count][x_count] format.
        # COM FunctionValues.ValueConverted expects x-major [x_count][y_count].
        # Must transpose: nested[x][y] = function_values[y][x].
        rows = len(function_values)  # y_count
        cols = len(function_values[0]) if function_values else 0  # x_count
        nested = [[float(function_values[y][x]) for y in range(rows)] for x in range(cols)]

        x_axis_written = False
        y_axis_written = False

        try:
            if value_format == "Source":
                # Axes must be monotonic before function values.
                if x_axis is not None and x_axis_values is not None:
                    x_axis.ValueSource = tuple(x_axis_values)
                    x_axis_written = True
                if y_axis is not None and y_axis_values is not None:
                    y_axis.ValueSource = tuple(y_axis_values)
                    y_axis_written = True
                func_vals.ValueSource = nested
            else:
                if x_axis is not None and x_axis_values is not None:
                    x_axis.ValueConverted = tuple(x_axis_values)
                    x_axis_written = True
                if y_axis is not None and y_axis_values is not None:
                    y_axis.ValueConverted = tuple(y_axis_values)
                    y_axis_written = True
                func_vals.ValueConverted = nested
        except Exception as exc:
            raise _unknown_write_outcome(exc, variable_name, "IXaMapVariable", "Value(set)") from exc

        return {
            "written": True,
            "variable_name": variable_name,
            "variable_type": "Map",
            "function_values_written": [rows, cols],
            "rows": rows,
            "cols": cols,
            "x_axis_written": x_axis_written,
            "y_axis_written": y_axis_written,
            "value_format": value_format,
            "timestamp_utc": _utc_now(),
        }
    except (BridgeOperationError, BridgePreconditionError):
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMapVariable", method="FunctionValues.ValueConverted(set)") from exc


# ── Tool 10 — list_array_elements ─────────────────────────────────────────────


def list_array_elements(app: Any, variable_name: str) -> dict[str, Any]:
    """List all sub-elements of an array variable."""
    variables = _get_active_variables(app)
    var = _lookup_variable(variables, variable_name, None)
    try:
        sub_elements = var.SubElements
        count = int(sub_elements.Count)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMeasurementArrayVariable", method="SubElements") from exc

    elements = []
    for i in range(0, count):
        try:
            elem = sub_elements.Item(i)
            entry: dict[str, Any] = {"index": i}
            try:
                entry["path"] = str(elem.Identifier.Path)
            except Exception:  # noqa: BLE001
                entry["path"] = ""
            try:
                entry["type"] = _variable_type_str(elem)
            except Exception:  # noqa: BLE001
                entry["type"] = "Unknown"
            try:
                entry["is_readable"] = bool(elem.IsReadable)
            except Exception:  # noqa: BLE001
                entry["is_readable"] = True
            try:
                entry["is_writable"] = bool(elem.IsWritable)
            except Exception:  # noqa: BLE001
                entry["is_writable"] = False
            try:
                entry["unit"] = str(elem.Unit)
            except Exception:  # noqa: BLE001
                entry["unit"] = ""
            elements.append(entry)
        except Exception:  # noqa: BLE001
            continue

    return {
        "variable_name": variable_name,
        "variable_type": _variable_type_str(var),
        "total_count": count,
        "elements": elements,
    }


# ── Tool 11 — read_array_element ──────────────────────────────────────────────


def read_array_element(app: Any, element_path: str, value_format: str = "Converted") -> dict[str, Any]:
    """Read the value of a specific array element by its path."""
    variables = _get_active_variables(app)
    # Array elements are accessed via ItemByPath
    elem = _lookup_variable(variables, element_path, "path")
    try:
        if value_format == "Source":
            raw_value = elem.ValueSource
        else:
            raw_value = elem.ValueConverted

        try:
            value = float(raw_value)
            if value.is_integer():
                value = int(value)
        except (TypeError, ValueError):
            value = raw_value

        unit = ""
        try:
            unit = str(elem.Unit)
        except Exception:  # noqa: BLE001
            pass

        variable_type = _variable_type_str(elem)
        # Extract index from path (e.g., "XCP()://ParamVector[3]" → 3)
        index = None
        try:
            m = re.search(r"\[(\d+)\]$", element_path)
            if m:
                index = int(m.group(1))
        except Exception:  # noqa: BLE001
            pass

        return {
            "element_path": element_path,
            "variable_type": variable_type,
            "index": index,
            "value": value,
            "value_format": value_format,
            "unit": unit if value_format != "Source" else "raw",
            "timestamp_utc": _utc_now(),
            "warnings": _measurement_read_warnings(app, variable_type, value),
        }
    except BridgeError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaVariableBase", method="ValueConverted") from exc


# ── Tool 12 — write_array_element ─────────────────────────────────────────────


def write_array_element(
    app: Any,
    element_path: str,
    value: float | int | str,
    value_format: str = "Converted",
) -> dict[str, Any]:
    """Write a new value to a specific array element by its path."""
    variables = _get_active_variables(app)
    elem = _lookup_variable(variables, element_path, "path")
    match = re.fullmatch(r"(.+)\[(\d+)\]", element_path)
    if match is None:
        raise BridgePreconditionError(
            f"Cannot identify the parent array of '{element_path}'; the write was not attempted.",
            error_code="VARIABLE_PARENT_UNVERIFIED",
            recovery_hint="Use a fully qualified array element path ending in a single index, e.g. 'XCP()://A[0]'.",
        )
    parent_path, index = match.group(1), int(match.group(2))
    parent = _lookup_variable(variables, parent_path, "path")
    try:
        parent_element_path = parent.SubElements.Item(index).Identifier.Path
        actual_element_path = elem.Identifier.Path
    except Exception as exc:
        raise BridgePreconditionError(
            f"Cannot verify the parent array of '{element_path}'; the write was not attempted.",
            error_code="VARIABLE_PARENT_UNVERIFIED",
            recovery_hint="Use controldesk_variable_list with action='list_array_elements' to verify the parent "
            "and element path.",
        ) from exc
    if (
        not isinstance(actual_element_path, str)
        or not actual_element_path
        or parent_element_path != actual_element_path
    ):
        raise BridgePreconditionError(
            f"Array element '{element_path}' does not match the identified parent; the write was not attempted.",
            error_code="VARIABLE_PARENT_UNVERIFIED",
            recovery_hint="Use controldesk_variable_list with action='list_array_elements' to verify the parent "
            "and element path.",
        )
    _require_writable_variable(app, parent, parent_path)
    _require_writable(elem, element_path)
    try:
        if value_format == "Source":
            elem.ValueSource = value
        else:
            elem.ValueConverted = value
    except Exception as exc:
        raise _unknown_write_outcome(exc, element_path, "IXaVariableBase", "Value(set)") from exc

    try:
        unit = ""
        try:
            unit = str(elem.Unit)
        except Exception:  # noqa: BLE001
            pass

        return {
            "written": True,
            "element_path": element_path,
            "variable_type": _variable_type_str(elem),
            "index": index,
            "value_written": value,
            "value_format": value_format,
            "unit": unit if value_format != "Source" else "raw",
            "timestamp_utc": _utc_now(),
        }
    except (BridgeOperationError, BridgePreconditionError):
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaVariableBase", method="ValueConverted(set)") from exc


# ── Tool 13 — list_group_variables ────────────────────────────────────────────


def _require_active_descriptions(app: Any) -> list[tuple[str, Any]]:
    scopes = _active_description_scopes(app)
    if not scopes:
        raise BridgePreconditionError(
            "No platform has an active variable description.",
            error_code="BRIDGE_NO_VARIABLE_DESCRIPTION",
            recovery_hint=_NO_VARIABLES_HINT,
        )
    return scopes


def _navigate_group(var_desc: Any, group_path: str) -> Any | None:
    """Return the group at *group_path*, or None when this description does not contain it."""
    try:
        group = var_desc.RootGroup
    except Exception as exc:
        raise map_com_error(exc, interface="IXaActiveVariableDescription", method="RootGroup") from exc
    if group is None:
        return None
    if group_path:
        for part in group_path.strip("/").split("/"):
            try:
                group = group.Groups.Item(part)
            except Exception:  # noqa: BLE001
                return None
    return group


def _group_contents(group: Any) -> tuple[list[str], list[dict[str, Any]]]:
    # Enumerate sub-groups (0-based)
    sub_groups: list[str] = []
    try:
        sg_coll = group.Groups
        sg_count = int(sg_coll.Count)
        for i in range(0, sg_count):
            try:
                sg = sg_coll.Item(i)
                sub_groups.append(str(sg.Name))
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass

    # Enumerate variables in the group (0-based)
    var_entries: list[dict[str, Any]] = []
    try:
        var_coll = group.Variables
        var_count = int(var_coll.Count)
        for i in range(0, var_count):
            try:
                var = var_coll.Item(i)
                entry: dict[str, Any] = {}
                try:
                    entry["name"] = str(var.Identifier.UniqueName)
                except Exception:  # noqa: BLE001
                    entry["name"] = f"[{i}]"
                try:
                    entry["type"] = _variable_type_str(var)
                except Exception:  # noqa: BLE001
                    entry["type"] = "Unknown"
                try:
                    entry["is_readable"] = bool(var.IsReadable)
                except Exception:  # noqa: BLE001
                    entry["is_readable"] = True
                try:
                    entry["is_writable"] = bool(var.IsWritable)
                except Exception:  # noqa: BLE001
                    entry["is_writable"] = False
                try:
                    entry["unit"] = str(var.Unit)
                except Exception:  # noqa: BLE001
                    entry["unit"] = ""
                var_entries.append(entry)
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass

    return sub_groups, var_entries


def list_group_variables(app: Any, group_path: str = "") -> dict[str, Any]:
    """List all variables in a group within the variable hierarchy.

    For multi-application SDFs, matching groups of all sub-platforms are merged and each variable
    entry is tagged with its platform name.
    """
    scopes = _require_active_descriptions(app)
    multiple_scopes = len(scopes) > 1
    matched = False
    root_error: BridgeError | None = None
    sub_groups: list[str] = []
    var_entries: list[dict[str, Any]] = []
    for platform_name, var_desc in scopes:
        try:
            group = _navigate_group(var_desc, group_path)
        except BridgeOperationError as exc:
            root_error = root_error or exc
            continue
        if group is None:
            continue
        matched = True
        groups, entries = _group_contents(group)
        sub_groups.extend(name for name in groups if name not in sub_groups)
        for entry in entries:
            if multiple_scopes:
                entry["platform_name"] = platform_name
            var_entries.append(entry)
    if not matched:
        if root_error is not None:
            raise root_error
        raise BridgePreconditionError(
            f"Group '{group_path}' not found. Use controldesk_variable_list with action='list_all' to discover "
            "available groups.",
            error_code="BRIDGE_GROUP_NOT_FOUND",
            recovery_hint="Check the group path spelling (case-sensitive).",
        )

    return {
        "group_path": group_path or "",
        "total_count": len(var_entries),
        "sub_groups": sub_groups,
        "variables": var_entries,
    }


def _activate_data_set(app: Any, data_set: str) -> dict[str, Any]:
    """Activate *data_set* on every active variable description that exposes it."""
    targets: list[tuple[str, Any]] = []
    for platform_name, var_desc in _require_active_descriptions(app):
        try:
            target = getattr(var_desc.DataSets, data_set)
        except Exception:  # noqa: BLE001
            continue
        # SDF descriptions (e.g. VEOS) expose a DataSets object whose page entries are None.
        if target is not None:
            targets.append((platform_name, target))
    if not targets:
        raise BridgePreconditionError(
            "No active variable description exposes calibration data sets.",
            error_code="BRIDGE_NO_DATA_SETS",
            recovery_hint=_NO_VARIABLES_HINT,
        )

    activated: list[str] = []
    for platform_name, target in targets:
        try:
            target.Activate()
        except Exception as exc:
            mapped = map_com_error(exc, interface="IXaDataSets", method=f"{data_set}.Activate")
            if not activated:
                raise mapped from exc
            error = BridgeOperationError(
                f"{data_set} was activated on {', '.join(activated)} but failed on '{platform_name}': {mapped}",
                error_code="DATA_SET_ACTIVATION_PARTIAL",
                hresult=mapped.hresult,
                recovery_hint="Check the active data set of each platform in ControlDesk before retrying.",
            )
            error.com_interface = mapped.com_interface
            error.com_method = mapped.com_method
            raise error from exc
        activated.append(platform_name)

    result: dict[str, Any] = {
        "activated": True,
        "data_set": data_set,
        "platform_name": activated[0],
        "timestamp_utc": _utc_now(),
    }
    if len(activated) > 1:
        result["platform_names"] = activated
    return result


# ── Tool 14 — activate_working_page ──────────────────────────────────────────


def activate_working_page(app: Any) -> dict[str, Any]:
    """Activate the working (RAM) data set."""
    return _activate_data_set(app, "WorkingDataSet")


# ── Tool 15 — activate_reference_page ────────────────────────────────────────


def activate_reference_page(app: Any) -> dict[str, Any]:
    """Activate the reference (flash) data set."""
    return _activate_data_set(app, "ReferenceDataSet")


# ── Tool 16 — list_variable_descriptions ─────────────────────────────────────


def list_variable_descriptions(app: Any, platform_name: str) -> dict[str, Any]:
    """List all variable descriptions loaded in the named platform."""
    plat = _get_platform(app, platform_name)
    try:
        var_descs = plat.VariableDescriptions
        count = int(var_descs.Count)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperimentPlatform", method="VariableDescriptions") from exc

    def _build_entry(vd: Any, fallback_name: str) -> dict[str, Any]:
        entry: dict[str, Any] = {}
        try:
            entry["name"] = str(vd.Name)
        except Exception:  # noqa: BLE001
            entry["name"] = fallback_name
        try:
            entry["is_active"] = bool(vd.Active)
        except Exception:  # noqa: BLE001
            entry["is_active"] = False
        try:
            entry["a2l_path"] = str(vd.FullName)
        except Exception:  # noqa: BLE001
            entry["a2l_path"] = ""
        entry["mot_path"] = ""
        return entry

    descriptions = []
    # Try direct COM iteration first (works for any collection with _NewEnum).
    try:
        for vd in var_descs:
            descriptions.append(_build_entry(vd, f"[{len(descriptions)}]"))
    except Exception:  # noqa: BLE001
        descriptions = []

    # Fall back to integer indexing if iteration produced no results.
    if not descriptions:
        for i in range(1, count + 1):
            try:
                vd = var_descs.Item(i)
                descriptions.append(_build_entry(vd, f"[{i}]"))
            except Exception:  # noqa: BLE001
                # Try 0-based index for COM collections that start at 0.
                try:
                    vd = var_descs.Item(i - 1)
                    descriptions.append(_build_entry(vd, f"[{i - 1}]"))
                except Exception:  # noqa: BLE001
                    continue

    return {
        "platform_name": platform_name,
        "total_count": count,
        "variable_descriptions": descriptions,
    }


# ── Tool 17 — activate_variable_description ───────────────────────────────────


def activate_variable_description(app: Any, platform_name: str, description_name: str) -> dict[str, Any]:
    """Activate a named variable description on a platform."""
    plat = _get_platform(app, platform_name)
    try:
        vd = plat.VariableDescriptions.Item(description_name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Variable description '{description_name}' not found on platform '{platform_name}'. "
            "Use controldesk_variable_description_manage with action='list' to enumerate loaded descriptions.",
            error_code="BRIDGE_VARIABLE_DESCRIPTION_NOT_FOUND",
            recovery_hint="Load the description via controldesk_platform_manage with "
            "action='add_variable_description' first.",
        ) from exc
    try:
        vd.Activate()
        return {
            "activated": True,
            "platform_name": platform_name,
            "description_name": description_name,
        }
    except Exception as exc:
        raise map_com_error(exc, interface="IXaVariableDescription", method="Activate") from exc


# ── Tool 18 — remove_variable_description ─────────────────────────────────────


def remove_variable_description(app: Any, platform_name: str, description_name: str) -> dict[str, Any]:
    """Remove a named variable description from a platform."""
    plat = _get_platform(app, platform_name)
    var_descs = plat.VariableDescriptions
    try:
        exists = bool(var_descs.Contains(description_name))
    except Exception:  # noqa: BLE001
        exists = False
    if not exists:
        raise BridgePreconditionError(
            f"Variable description '{description_name}' not found on platform '{platform_name}'.",
            error_code="BRIDGE_VARIABLE_DESCRIPTION_NOT_FOUND",
            recovery_hint="Use controldesk_variable_description_manage with action='list' to enumerate loaded "
            "descriptions.",
        )
    try:
        vd = var_descs.Item(description_name)
        vd.Remove()
        return {
            "removed": True,
            "platform_name": platform_name,
            "description_name": description_name,
        }
    except Exception as exc:
        raise map_com_error(exc, interface="IXaVariableDescription", method="Remove") from exc


# ── Tool 19 — read_string_variable ────────────────────────────────────────────


def read_string_variable(app: Any, variable_name: str) -> dict[str, Any]:
    """Read the current string value from a string-type variable."""
    variables = _get_active_variables(app)
    var = _lookup_variable(variables, variable_name, None)
    try:
        value_obj: Any
        try:
            value_obj = var.Value
        except Exception:
            # Some string-like variables expose their textual value via ValueConverted.
            try:
                value_obj = var.ValueConverted
            except Exception as exc:
                raise BridgePreconditionError(
                    (
                        f"Variable '{variable_name}' cannot be read with read_type='string'. "
                        "It does not expose a string value via Value or ValueConverted."
                    ),
                    error_code="BRIDGE_VARIABLE_NOT_STRING",
                    recovery_hint="Use controldesk_variable_read with read_type='scalar' for numeric/enum-like "
                    "variables.",
                ) from exc

        if isinstance(value_obj, bytes):
            value = value_obj.decode("utf-8", errors="replace")
        elif isinstance(value_obj, str):
            value = value_obj
        else:
            raise BridgePreconditionError(
                (
                    f"Variable '{variable_name}' returned non-string value type "
                    f"'{type(value_obj).__name__}' for read_type='string'."
                ),
                error_code="BRIDGE_VARIABLE_NOT_STRING",
                recovery_hint="Use controldesk_variable_read with read_type='scalar' for non-string variables.",
            )

        max_length = None
        try:
            max_length = int(var.MaxLength)
        except Exception:  # noqa: BLE001
            pass

        result: dict[str, Any] = {
            "variable_name": variable_name,
            "variable_type": "String",
            "value": value,
            "timestamp_utc": _utc_now(),
        }
        if max_length is not None:
            result["max_length"] = max_length
        return result
    except (BridgeOperationError, BridgePreconditionError):
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaStringVariable", method="Value") from exc


# ── Tool 20 — write_string_variable ───────────────────────────────────────────


def write_string_variable(app: Any, variable_name: str, value: str) -> dict[str, Any]:
    """Write a new string value to a string-type variable."""
    variables = _get_active_variables(app)
    var = _lookup_variable(variables, variable_name, None)
    _require_writable_variable(app, var, variable_name)
    try:
        var.Value = value
    except Exception as exc:
        raise _unknown_write_outcome(exc, variable_name, "IXaStringVariable", "Value(set)") from exc

    try:
        return {
            "written": True,
            "variable_name": variable_name,
            "variable_type": "String",
            "value_written": value,
            "timestamp_utc": _utc_now(),
        }
    except (BridgeOperationError, BridgePreconditionError):
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaStringVariable", method="Value(set)") from exc
