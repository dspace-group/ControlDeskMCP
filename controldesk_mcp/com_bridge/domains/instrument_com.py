"""COM wrappers for ControlDesk layout instrument management interfaces.

All functions must be called on the STA thread via com_bridge.dispatch().

COM entry point:
  app.LayoutManagement.ActiveLayout.Instruments   (IViTopLevelInstruments)

IViTopLevelInstruments methods used:
  .Count                  → int
  .Item(name)             → IViInstrumentRoot
  .Add(type, name, x, y, w, h) → IViInstrumentRoot

IViInstrumentRoot properties / methods used:
  .Name                   → str  (read-only)
  .TypeString             → str  (instrument type string, read-only)
  .Position.X             → int  (read/write)
  .Position.Y             → int  (read/write)
  .Position.Width         → int  (read/write)
  .Position.Height        → int  (read/write)
  .MainVariable           → str  (read/write — for simple instruments)
  .Caption                → str  (read/write)
  .BackColor              → int  (read/write — RGB integer)
  .ForeColor              → int  (read/write — RGB integer)
  .ShowBorder             → bool (read/write)
  .Delete()               → void
  .SelectMulti()          → void (add to multi-selection)

IViPlotter2Instrument (Time Plotter) extension:
  .ActivePlot.YAxes.Add()                → IViYAxis
  .ActivePlot.YAxes.Item(i).Signals.Add() → IViSignal
  signal.MainVariable = path

IViVariableArrayInstrument (variable Array) extension:
  .Rows.Add()                            → IViRow
  row.MainVariable = path

IViTableEditorInstrument (Table Editor) extension:
  .SubInstruments.Add()                  → IViTableEditorInstrument
  sub_instrument.MainVariable = path

IViTopLevelSelection (via layout.Selection):
  .AlignTop(), .AlignBottom(), .AlignLeft(), .AlignRight()
  .CenterInViewHorizontally(), .CenterInViewVertically()
  .SpaceEvenlyAcross(), .SpaceEvenlyDown()
  .Group()    → IViGroupInstrument
  .Ungroup()  → void  (called on the group instrument itself)

Signal mode resolution (by instrument type string):
  "Time Plotter", "Index Plotter" → plotter_signal
  "XY Plotter"                   → unsupported
  "variable Array"              → array_row
  "Table Editor"                → sub_instrument
  all others                    → main_variable
"""

from __future__ import annotations

import sys
from typing import Any

from controldesk_mcp.com_bridge.dispatch_utils import prepare_dispatch_method
from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeError, BridgeOperationError, BridgePreconditionError

# ── Plotter signal COM interface helper ───────────────────────────────────────
# Some signal auto-dispatch classes do not expose MainVariable directly.
# Use IDispatch name lookup as a GUID-free fallback to read the property.
_UNRESOLVED_VARIABLE_PATH_SENTINEL = "<unresolved>"


def _get_main_variable(signal_obj: Any) -> Any:
    """Read MainVariable from a signal object, with IDispatch fallback."""
    try:
        return signal_obj.MainVariable
    except Exception as original_error:
        try:
            import pythoncom  # noqa: PLC0415

            dispid = signal_obj._oleobj_.GetIDsOfNames(0, "MainVariable")
            return signal_obj._oleobj_.Invoke(dispid, 0, pythoncom.INVOKE_PROPERTYGET, 1)
        except Exception as fallback_error:
            mapped = map_com_error(original_error, interface="IViConnectableInstrument", method="MainVariable")
            error = BridgeOperationError(
                "Cannot safely identify the current signal connection.",
                error_code="INSTRUMENT_SIGNAL_STATE_UNKNOWN",
                recovery_hint="Inspect the instrument's signal connections in ControlDesk before retrying.",
                hresult=mapped.hresult,
            )
            error.com_interface, error.com_method = mapped.com_interface, mapped.com_method
            raise error from fallback_error


def _set_main_variable(signal_obj: Any, value: str) -> None:
    """Use the documented property-putref invocation for untyped COM objects."""
    if sys.platform == "win32":
        import pythoncom  # noqa: PLC0415
        from win32com.client.dynamic import CDispatch  # noqa: PLC0415

        if isinstance(signal_obj, CDispatch):
            dispid = signal_obj._oleobj_.GetIDsOfNames(0, "MainVariable")
            signal_obj._oleobj_.Invoke(dispid, 0, pythoncom.INVOKE_PROPERTYPUTREF, 0, value)
            return
    signal_obj.MainVariable = value


def _disconnect_signal_path(main_variable: Any) -> str | None:
    """Return a known signal path, None for a known empty value, or fail closed."""
    if main_variable is None or (isinstance(main_variable, str) and not main_variable.strip()):
        return None

    path, _, unavailable_reason = _extract_variable_path(main_variable)
    if path:
        return path
    if unavailable_reason is None:
        return None
    raise BridgeOperationError(
        "Cannot safely identify the current signal connection.",
        error_code="INSTRUMENT_SIGNAL_STATE_UNKNOWN",
        recovery_hint="Inspect the instrument's signal connections in ControlDesk before retrying.",
    )


def _unknown_instrument_mutation_outcome(exc: Exception, *, operation: str) -> BridgeOperationError:
    method = f"{operation}_signal"
    mapped = map_com_error(exc, interface="IViConnectableInstrument", method=method)
    error = BridgeOperationError(
        f"Signal {method} did not return a confirmed result; the instrument state may have changed: {mapped}",
        error_code=f"INSTRUMENT_{operation.upper()}_OUTCOME_UNKNOWN",
        recovery_hint="Inspect the instrument's signal connections in ControlDesk before retrying.",
        hresult=mapped.hresult,
    )
    error.com_interface, error.com_method = mapped.com_interface, mapped.com_method
    return error


def _unknown_instrument_lifecycle_outcome(
    exc: Exception,
    *,
    operation: str,
    instrument_name: str,
    interface: str,
    method: str,
) -> BridgeOperationError:
    mapped = map_com_error(exc, interface=interface, method=method)
    error = BridgeOperationError(
        f"Instrument {operation} did not return a confirmed result; '{instrument_name}' may have changed: {mapped}",
        error_code=f"INSTRUMENT_{operation.upper()}_OUTCOME_UNKNOWN",
        recovery_hint="Inspect the active layout before retrying the operation.",
        hresult=exc.hresult if isinstance(exc, BridgeError) else mapped.hresult,
    )
    error.com_interface, error.com_method = mapped.com_interface, mapped.com_method
    return error


def _is_opaque_com_string(value: str | None) -> bool:
    if not value:
        return False
    return "<comobject" in value.lower()


def _extract_variable_path(main_variable: Any) -> tuple[str | None, str | None, str | None]:
    """Extract a variable path from a COM MainVariable object.

    Returns (path, source, unavailable_reason).
    """
    if main_variable is None:
        return None, None, None

    if isinstance(main_variable, str):
        raw_text = main_variable.strip()
        if not raw_text:
            return None, None, None
        if _is_opaque_com_string(raw_text):
            return None, None, "opaque_main_variable"
        return raw_text, "main_variable", None

    try:
        path = main_variable.Path
        if isinstance(path, str) and path.strip() and not _is_opaque_com_string(path):
            return path.strip(), "main_variable.path", None
    except Exception:
        pass

    try:
        path = main_variable.Connection.Variable.Path
        if isinstance(path, str) and path.strip() and not _is_opaque_com_string(path):
            return path.strip(), "connection.variable.path", None
    except Exception:
        pass

    try:
        opaque = _is_opaque_com_string(repr(main_variable))
    except Exception:
        opaque = False
    if opaque:
        return None, None, "opaque_main_variable"
    return None, None, "path_not_available"


def _build_signal_connection_entry(
    *,
    main_variable: Any,
    axis_index: int | None,
    signal_index: int | None,
    color: str | None,
) -> dict[str, Any] | None:
    path, source, unavailable_reason = _extract_variable_path(main_variable)
    if path:
        return {
            "axis_index": axis_index,
            "signal_index": signal_index,
            "variable_path": path,
            "color": color,
            "variable_path_source": source,
        }

    if unavailable_reason:
        return {
            "axis_index": axis_index,
            "signal_index": signal_index,
            "variable_path": _UNRESOLVED_VARIABLE_PATH_SENTINEL,
            "color": color,
            "variable_path_unavailable_reason": unavailable_reason,
        }
    return None


def _get_type_string(instr: Any) -> str:
    """Return instrument type string, trying TypeString then TypeName as fallback."""
    for attr in ("TypeString", "TypeName"):
        try:
            val = getattr(instr, attr, None)
            if val is not None:
                return str(val)
        except Exception:
            pass
    return "Unknown"


# ── Hardcoded instrument type catalogue ───────────────────────────────────────
# Returned by instrument_list_types; avoids COM library query when not needed.

_INSTRUMENT_TYPE_CATALOG: list[dict[str, Any]] = [
    {"type_string": "3-D Viewer", "category": "Data Displays", "signal_mode": "main_variable"},
    {
        "type_string": "AirspeedIndicator",
        "category": "Data Displays",
        "signal_mode": "main_variable",
    },
    {"type_string": "Altimeter", "category": "Data Displays", "signal_mode": "main_variable"},
    {
        "type_string": "ArtificialHorizon",
        "category": "Data Displays",
        "signal_mode": "main_variable",
    },
    {"type_string": "Diagnostics Instrument", "category": "Utility", "signal_mode": None},
    {"type_string": "Fault Memory Instrument", "category": "Utility", "signal_mode": None},
    {"type_string": "Index Plotter", "category": "Data Displays", "signal_mode": "plotter_signal"},
    {"type_string": "MultiSwitch", "category": "Utility", "signal_mode": None},
    {"type_string": "Time Plotter", "category": "Data Displays", "signal_mode": "plotter_signal"},
    {"type_string": "XY Plotter", "category": "Data Displays", "signal_mode": None},
    {"type_string": "Knob", "category": "Controls", "signal_mode": "main_variable"},
    {"type_string": "Slider", "category": "Controls", "signal_mode": "main_variable"},
    {"type_string": "Display", "category": "Data Displays", "signal_mode": "main_variable"},
    {"type_string": "Gauge", "category": "Data Displays", "signal_mode": "main_variable"},
    {"type_string": "Bar", "category": "Data Displays", "signal_mode": "main_variable"},
    {"type_string": "Animated Needle", "category": "Data Displays", "signal_mode": "main_variable"},
    {
        "type_string": "Multistate Display",
        "category": "Data Displays",
        "signal_mode": "main_variable",
    },
    {"type_string": "OnOff Button", "category": "Controls", "signal_mode": "main_variable"},
    {"type_string": "Push Button", "category": "Controls", "signal_mode": "main_variable"},
    {"type_string": "Numeric Input", "category": "Controls", "signal_mode": "main_variable"},
    {"type_string": "Check Button", "category": "Controls", "signal_mode": "main_variable"},
    {"type_string": "Radio Button", "category": "Controls", "signal_mode": "main_variable"},
    {"type_string": "Selectionbox", "category": "Controls", "signal_mode": "main_variable"},
    {"type_string": "variable Array", "category": "Data Displays", "signal_mode": "array_row"},
    {"type_string": "Table Editor", "category": "Calibration", "signal_mode": "sub_instrument"},
    {"type_string": "Frame", "category": "Decorations", "signal_mode": None},
    {"type_string": "Static Text", "category": "Decorations", "signal_mode": None},
    {"type_string": "Browser", "category": "Utility", "signal_mode": None},
    {"type_string": "SteeringController", "category": "Controls", "signal_mode": "main_variable"},
]

# Instrument types that use plotter signal connection mode
_PLOTTER_TYPES = {"Index Plotter", "Time Plotter"}
# Instrument types that use array row connection mode
_ARRAY_TYPES = {"variable array"}
# Instrument types that use sub-instrument connection mode
_SUBINSTRUMENT_TYPES = {"Table Editor"}


def _resolve_signal_mode(type_string: str) -> str:
    """Return the signal connection mode string for the given instrument type."""
    if type_string == "XY Plotter":
        return "xy_plotter"
    if type_string in _PLOTTER_TYPES:
        return "plotter_signal"
    if type_string.casefold() in _ARRAY_TYPES:
        return "array_row"
    if type_string in _SUBINSTRUMENT_TYPES:
        return "sub_instrument"
    return "main_variable"


def _require_supported_signal_mode(type_string: str) -> None:
    if type_string == "XY Plotter":
        raise BridgePreconditionError(
            "XY Plotter signal connections use a different X/Y curve interface and are not supported.",
            error_code="INSTRUMENT_XY_PLOTTER_UNSUPPORTED",
            recovery_hint="Inspect or configure the XY Plotter's curves in ControlDesk.",
        )


def _hex_to_rgb_int(hex_color: str) -> int:
    """Convert '#RRGGBB' hex string to a BGR integer (as used by Windows COM color)."""
    if (
        len(hex_color) != 7
        or not hex_color.startswith("#")
        or any(character not in "0123456789abcdefABCDEF" for character in hex_color[1:])
    ):
        raise BridgePreconditionError(
            f"Invalid color '{hex_color}'; expected '#RRGGBB'.",
            error_code="BRIDGE_BAD_INPUT",
            recovery_hint="Provide a six-digit RGB color such as '#0000FF'.",
        )
    hex_color = hex_color[1:]
    r = int(hex_color[0:2], 16)
    g = int(hex_color[2:4], 16)
    b = int(hex_color[4:6], 16)
    # COM BackColor / ForeColor uses OLE color: 0x00BBGGRR
    return (b << 16) | (g << 8) | r


# ── Precondition guards ───────────────────────────────────────────────────────


def _get_active_layout(app: Any) -> Any:
    """Return the active layout document; raises BridgePreconditionError if none open."""
    try:
        mgmt = app.LayoutManagement
        active = mgmt.ActiveLayout
    except Exception as exc:
        raise map_com_error(exc, interface="IXaLayoutManagement", method="ActiveLayout") from exc
    if active is None:
        raise BridgePreconditionError(
            "No active layout. Call controldesk_layout_manage with action='open' or controldesk_layout_manage "
            "with action='activate' first.",
            error_code="BRIDGE_NO_ACTIVE_LAYOUT",
            recovery_hint="Open and activate a layout before managing instruments.",
        )
    return active


def _get_instruments(app: Any) -> Any:
    """Return the IViTopLevelInstruments collection from the active layout."""
    active = _get_active_layout(app)
    try:
        return active.Instruments
    except Exception as exc:
        raise map_com_error(exc, interface="IXaLayoutDocument", method="Instruments") from exc


def _get_instrument_item(instruments: Any, name: str) -> Any:
    """Return the IViInstrumentRoot for *name*; raises BridgePreconditionError if not found."""
    try:
        return instruments.Item(name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Instrument '{name}' does not exist on the active layout. "
            "Call controldesk_instrument_list to see available instruments.",
            error_code="BRIDGE_INSTRUMENT_NOT_FOUND",
            recovery_hint=(
                "Use controldesk_instrument_list to enumerate instruments on the active layout. "
                "Instrument names are case-sensitive."
            ),
        ) from exc


# ── instrument_list ───────────────────────────────────────────────────────────


def instrument_list(app: Any) -> dict[str, Any]:
    """Return layout name and list of instruments on the active layout.

    Each instrument dict has: name, type, x, y, width, height, main_variable.
    """
    active = _get_active_layout(app)
    instruments = _get_instruments(app)

    try:
        layout_name = str(active.Name) if hasattr(active, "Name") else ""
        count = int(instruments.Count)
    except Exception as exc:
        raise map_com_error(exc, interface="IViTopLevelInstruments", method="Count") from exc

    result: list[dict[str, Any]] = []
    for i in range(count):
        try:
            instr = instruments.Item(i)
            name = str(instr.Name)
            type_string = _get_type_string(instr)
            pos = instr.Position
            x = int(pos.X)
            y = int(pos.Y)
            w = int(pos.Width)
            h = int(pos.Height)
            # Only attempt MainVariable for simple instruments
            main_var: str | None = None
            main_var_source: str | None = None
            main_var_unavailable_reason: str | None = None
            signal_mode = _resolve_signal_mode(type_string)
            if signal_mode == "main_variable":
                try:
                    main_var, main_var_source, main_var_unavailable_reason = _extract_variable_path(instr.MainVariable)
                except Exception:
                    main_var_unavailable_reason = "main_variable_read_failed"
            result.append(
                {
                    "name": name,
                    "type": type_string,
                    "x": x,
                    "y": y,
                    "width": w,
                    "height": h,
                    "main_variable": main_var,
                    "main_variable_source": main_var_source,
                    "main_variable_unavailable_reason": main_var_unavailable_reason,
                }
            )
        except Exception as exc:
            raise map_com_error(exc, interface="IViTopLevelInstruments", method="Item") from exc

    return {"layout_name": layout_name, "instruments": result}


# ── instrument_list_types ─────────────────────────────────────────────────────


def instrument_list_types() -> list[dict[str, Any]]:
    """Return the static instrument type catalogue.

    Returns the hardcoded catalog. In future, this could be replaced with a live
    query to app.LayoutManagement.InstrumentLibraries when available.
    """
    return _INSTRUMENT_TYPE_CATALOG


# ── instrument_add ─────────────────────────────────────────────────────────────


def instrument_add(
    app: Any,
    instrument_type: str,
    instrument_name: str,
    x: int,
    y: int,
    width: int,
    height: int,
) -> dict[str, Any]:
    """Add a new instrument to the active layout.

    Returns dict with: instrument_name, instrument_type, x, y, width, height.
    """
    instruments = _get_instruments(app)
    mutation_attempted = False
    try:
        prepare_dispatch_method(instruments, "Add")
        mutation_attempted = True
        instruments.Add(instrument_type, instrument_name, x, y, width, height)
        return {
            "instrument_name": instrument_name,
            "instrument_type": instrument_type,
            "x": x,
            "y": y,
            "width": width,
            "height": height,
        }
    except BridgeError:
        raise
    except Exception as exc:
        if mutation_attempted:
            raise _unknown_instrument_lifecycle_outcome(
                exc,
                operation="add",
                instrument_name=instrument_name,
                interface="IViTopLevelInstruments",
                method="Add",
            ) from exc
        raise map_com_error(exc, interface="IViTopLevelInstruments", method="Add") from exc


# ── instrument_remove ──────────────────────────────────────────────────────────


def instrument_remove(app: Any, instrument_name: str) -> dict[str, Any]:
    """Remove an instrument from the active layout by name.

    Returns dict with: instrument_name.
    """
    instruments = _get_instruments(app)
    instr = _get_instrument_item(instruments, instrument_name)
    mutation_attempted = False
    try:
        prepare_dispatch_method(instr, "Delete")
        mutation_attempted = True
        instr.Delete()
        return {"instrument_name": instrument_name}
    except BridgeError:
        raise
    except Exception as exc:
        if mutation_attempted:
            raise _unknown_instrument_lifecycle_outcome(
                exc,
                operation="remove",
                instrument_name=instrument_name,
                interface="IViInstrumentRoot",
                method="Delete",
            ) from exc
        raise map_com_error(exc, interface="IViInstrumentRoot", method="Delete") from exc


# ── instrument_get_info ────────────────────────────────────────────────────────


def instrument_get_info(app: Any, instrument_name: str) -> dict[str, Any]:
    """Return detailed metadata about an instrument including signal connections.

    Returns dict with: instrument_name, instrument_type, x, y, width, height,
    signal_connections (list).
    """
    instruments = _get_instruments(app)
    instr = _get_instrument_item(instruments, instrument_name)

    try:
        type_string = _get_type_string(instr)
        pos = instr.Position
        x = int(pos.X)
        y = int(pos.Y)
        w = int(pos.Width)
        h = int(pos.Height)
    except Exception as exc:
        raise map_com_error(exc, interface="IViInstrumentRoot", method="properties") from exc

    signal_mode = _resolve_signal_mode(type_string)
    _require_supported_signal_mode(type_string)
    connections: list[dict[str, Any]] = []

    try:
        if signal_mode == "main_variable":
            entry = _build_signal_connection_entry(
                main_variable=instr.MainVariable,
                axis_index=None,
                signal_index=None,
                color=None,
            )
            if entry:
                connections.append(entry)
        elif signal_mode == "plotter_signal":
            plot = instr.ActivePlot
            y_axes = plot.YAxes
            for ai in range(int(y_axes.Count)):
                axis = y_axes.Item(ai)
                sigs = axis.Signals
                for si in range(int(sigs.Count)):
                    sig = sigs.Item(si)
                    entry = _build_signal_connection_entry(
                        main_variable=_get_main_variable(sig),
                        axis_index=ai,
                        signal_index=si,
                        color=None,
                    )
                    if entry:
                        connections.append(entry)
        elif signal_mode == "array_row":
            rows = instr.Rows
            for ri in range(int(rows.Count)):
                row = rows.Item(ri)
                entry = _build_signal_connection_entry(
                    main_variable=row.MainVariable,
                    axis_index=None,
                    signal_index=ri,
                    color=None,
                )
                if entry:
                    connections.append(entry)
        elif signal_mode == "sub_instrument":
            sub_instruments = instr.SubInstruments
            for si in range(int(sub_instruments.Count)):
                entry = _build_signal_connection_entry(
                    main_variable=sub_instruments.Item(si).MainVariable,
                    axis_index=None,
                    signal_index=si,
                    color=None,
                )
                if entry:
                    connections.append(entry)
    except BridgeError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IViConnectableInstrument", method="signal_connections") from exc

    return {
        "instrument_name": instrument_name,
        "instrument_type": type_string,
        "x": x,
        "y": y,
        "width": w,
        "height": h,
        "signal_connections": connections,
    }


# ── instrument_move ────────────────────────────────────────────────────────────


def instrument_move(
    app: Any,
    instrument_name: str,
    x: int | None,
    y: int | None,
    width: int | None,
    height: int | None,
) -> dict[str, Any]:
    """Move and/or resize an instrument on the active layout.

    Only provided values are updated; others remain unchanged.
    Returns dict with: instrument_name, x, y, width, height.
    """
    instruments = _get_instruments(app)
    instr = _get_instrument_item(instruments, instrument_name)

    mutation_attempted = False
    try:
        pos = instr.Position
        new_x = x if x is not None else int(pos.X)
        new_y = y if y is not None else int(pos.Y)
        new_w = width if width is not None else int(pos.Width)
        new_h = height if height is not None else int(pos.Height)

        if x is not None:
            mutation_attempted = True
            pos.X = x
        if y is not None:
            mutation_attempted = True
            pos.Y = y
        if width is not None:
            mutation_attempted = True
            pos.Width = width
        if height is not None:
            mutation_attempted = True
            pos.Height = height

        return {
            "instrument_name": instrument_name,
            "x": new_x,
            "y": new_y,
            "width": new_w,
            "height": new_h,
        }
    except BridgeError as exc:
        if mutation_attempted:
            raise _unknown_instrument_lifecycle_outcome(
                exc,
                operation="move",
                instrument_name=instrument_name,
                interface="IViPosition",
                method="X/Y/Width/Height",
            ) from exc
        raise
    except Exception as exc:
        if mutation_attempted:
            raise _unknown_instrument_lifecycle_outcome(
                exc,
                operation="move",
                instrument_name=instrument_name,
                interface="IViPosition",
                method="X/Y/Width/Height",
            ) from exc
        raise map_com_error(exc, interface="IViPosition", method="X/Y/Width/Height") from exc


# ── instrument_configure ───────────────────────────────────────────────────────


def instrument_configure(
    app: Any,
    instrument_name: str,
    caption: str | None,
    back_color: str | None,
    fore_color: str | None,
    show_border: bool | None,
) -> dict[str, Any]:
    """Configure display properties of an instrument.

    Only provided values are updated.
    Returns dict with applied values.
    """
    instruments = _get_instruments(app)
    instr = _get_instrument_item(instruments, instrument_name)

    back_color_value = _hex_to_rgb_int(back_color) if back_color is not None else None
    fore_color_value = _hex_to_rgb_int(fore_color) if fore_color is not None else None
    mutation_attempted = False
    try:
        if caption is not None:
            mutation_attempted = True
            instr.Caption = caption
        if back_color is not None:
            mutation_attempted = True
            instr.BackColor = back_color_value
        if fore_color is not None:
            mutation_attempted = True
            instr.ForeColor = fore_color_value
        if show_border is not None:
            mutation_attempted = True
            instr.ShowBorder = show_border
        return {
            "instrument_name": instrument_name,
            "caption": caption,
            "back_color": back_color,
            "fore_color": fore_color,
            "show_border": show_border,
        }
    except BridgeError as exc:
        if mutation_attempted:
            raise _unknown_instrument_lifecycle_outcome(
                exc,
                operation="configure",
                instrument_name=instrument_name,
                interface="IViInstrumentRoot",
                method="Caption/BackColor/ForeColor/ShowBorder",
            ) from exc
        raise
    except Exception as exc:
        if mutation_attempted:
            raise _unknown_instrument_lifecycle_outcome(
                exc,
                operation="configure",
                instrument_name=instrument_name,
                interface="IViInstrumentRoot",
                method="Caption/BackColor/ForeColor/ShowBorder",
            ) from exc
        raise map_com_error(exc, interface="IViInstrumentRoot", method="configure") from exc


# ── instrument_connect_signal ──────────────────────────────────────────────────


def instrument_connect_signal(
    app: Any,
    instrument_name: str,
    variable_path: str,
    signal_color: str | None,
    axis_index: int | None,
) -> dict[str, Any]:
    """Connect a variable/signal to an instrument.

    Connection method depends on the instrument type:
    - main_variable: instrument.MainVariable = variable_path
    - plotter_signal: YAxes.Add() + Signals.Add() + signal.MainVariable
    - array_row: Rows.Add() + row.MainVariable
    - sub_instrument: SubInstruments.Add() + returned sub-instrument.MainVariable

    Returns dict with: instrument_name, instrument_type, variable_path, connection_mode.
    """
    instruments = _get_instruments(app)
    instr = _get_instrument_item(instruments, instrument_name)

    try:
        type_string = _get_type_string(instr)
    except Exception as exc:
        raise map_com_error(exc, interface="IViInstrumentRoot", method="TypeString") from exc

    signal_mode = _resolve_signal_mode(type_string)
    _require_supported_signal_mode(type_string)
    color: int | None = None
    if signal_mode == "plotter_signal" and signal_color is not None:
        if (
            len(signal_color) != 7
            or not signal_color.startswith("#")
            or any(character not in "0123456789abcdefABCDEF" for character in signal_color[1:])
        ):
            raise BridgePreconditionError(
                f"Invalid signal_color '{signal_color}'; expected '#RRGGBB'.",
                error_code="BRIDGE_BAD_INPUT",
                recovery_hint="Provide a six-digit RGB color such as '#0000FF'.",
            )
        color = _hex_to_rgb_int(signal_color)
    mutation_attempted = False

    try:
        if signal_mode == "main_variable":
            mutation_attempted = True
            _set_main_variable(instr, variable_path)
        elif signal_mode == "plotter_signal":
            plot = instr.ActivePlot
            y_axes = plot.YAxes
            if axis_index is None:
                prepare_dispatch_method(y_axes, "Add")
                mutation_attempted = True
                y_axis = y_axes.Add()
            else:
                axis_count = int(y_axes.Count)
                if not 0 <= axis_index < axis_count:
                    raise BridgePreconditionError(
                        f"Y-axis index {axis_index} is out of range; the plotter has {axis_count} Y-axis(es).",
                        error_code="BRIDGE_BAD_INPUT",
                        recovery_hint=(
                            "Omit axis_index to add a new Y-axis, or provide an existing zero-based Y-axis index."
                        ),
                    )
                y_axis = y_axes.Item(axis_index)
            signals = y_axis.Signals
            prepare_dispatch_method(signals, "Add")
            mutation_attempted = True
            sig = signals.Add()
            _set_main_variable(sig, variable_path)
            if color is not None:
                sig.Color = color
        elif signal_mode == "array_row":
            rows = instr.Rows
            prepare_dispatch_method(rows, "Add")
            mutation_attempted = True
            row = rows.Add()
            _set_main_variable(row, variable_path)
        elif signal_mode == "sub_instrument":
            sub_instruments = instr.SubInstruments
            prepare_dispatch_method(sub_instruments, "Add")
            mutation_attempted = True
            sub_instrument = sub_instruments.Add()
            _set_main_variable(sub_instrument, variable_path)

        return {
            "instrument_name": instrument_name,
            "instrument_type": type_string,
            "variable_path": variable_path,
            "connection_mode": signal_mode,
        }
    except BridgeError:
        raise
    except Exception as exc:
        if mutation_attempted:
            raise _unknown_instrument_mutation_outcome(exc, operation="connect") from exc
        raise map_com_error(exc, interface="IViConnectableInstrument", method="connect_signal") from exc


# ── instrument_disconnect_signal ───────────────────────────────────────────────


def instrument_disconnect_signal(
    app: Any,
    instrument_name: str,
    variable_path: str | None,
    axis_index: int,
) -> dict[str, Any]:
    """Disconnect a variable/signal from an instrument.

    If variable_path is None, all connections are cleared.
    Returns dict with: instrument_name, variable_path.
    """
    instruments = _get_instruments(app)
    instr = _get_instrument_item(instruments, instrument_name)

    try:
        type_string = _get_type_string(instr)
    except Exception as exc:
        raise map_com_error(exc, interface="IViInstrumentRoot", method="TypeString") from exc

    signal_mode = _resolve_signal_mode(type_string)
    _require_supported_signal_mode(type_string)
    mutation_attempted = False
    disconnected = False

    try:
        if signal_mode == "main_variable":
            if variable_path is None:
                mutation_attempted = True
                _set_main_variable(instr, "")
                disconnected = True
            elif _disconnect_signal_path(instr.MainVariable) == variable_path:
                mutation_attempted = True
                _set_main_variable(instr, "")
                disconnected = True
        elif signal_mode == "plotter_signal":
            plot = instr.ActivePlot
            y_axes = plot.YAxes
            if variable_path is None:
                # Clear all signals from all axes
                for ai in range(int(y_axes.Count)):
                    axis = y_axes.Item(ai)
                    sigs = axis.Signals
                    for _ in range(int(sigs.Count)):
                        sig = sigs.Item(0)
                        prepare_dispatch_method(sig, "Delete")
                        mutation_attempted = True
                        sig.Delete()
                        disconnected = True
            else:
                # Remove specific signal matching variable_path
                if int(y_axes.Count) > axis_index:
                    axis = y_axes.Item(axis_index)
                    sigs = axis.Signals
                    for si in range(int(sigs.Count)):
                        sig = sigs.Item(si)
                        current_main_variable = _get_main_variable(sig)
                        current_path = _disconnect_signal_path(current_main_variable)
                        if current_path == variable_path:
                            prepare_dispatch_method(sig, "Delete")
                            mutation_attempted = True
                            sig.Delete()
                            disconnected = True
                            break
        elif signal_mode == "array_row":
            rows = instr.Rows
            if variable_path is None:
                for _ in range(int(rows.Count)):
                    row = rows.Item(0)
                    prepare_dispatch_method(row, "Delete")
                    mutation_attempted = True
                    row.Delete()
                    disconnected = True
            else:
                for ri in range(int(rows.Count)):
                    row = rows.Item(ri)
                    current_path = _disconnect_signal_path(row.MainVariable)
                    if current_path == variable_path:
                        prepare_dispatch_method(row, "Delete")
                        mutation_attempted = True
                        row.Delete()
                        disconnected = True
                        break
        elif signal_mode == "sub_instrument":
            sub_instruments = instr.SubInstruments
            for si in range(int(sub_instruments.Count)):
                sub_instrument = sub_instruments.Item(si)
                if variable_path is None or _disconnect_signal_path(sub_instrument.MainVariable) == variable_path:
                    mutation_attempted = True
                    _set_main_variable(sub_instrument, "")
                    disconnected = True
                    if variable_path is not None:
                        break

        return {
            "instrument_name": instrument_name,
            "variable_path": variable_path,
            "disconnected": disconnected,
        }
    except BridgeError:
        raise
    except Exception as exc:
        if mutation_attempted:
            raise _unknown_instrument_mutation_outcome(exc, operation="disconnect") from exc
        raise map_com_error(exc, interface="IViConnectableInstrument", method="disconnect_signal") from exc


# ── instrument_arrange ─────────────────────────────────────────────────────────

_ARRANGE_METHOD_MAP: dict[str, str] = {
    "align_top": "AlignTop",
    "align_bottom": "AlignBottom",
    "align_left": "AlignLeft",
    "align_right": "AlignRight",
    "center_horizontally": "CenterInViewHorizontally",
    "center_vertically": "CenterInViewVertically",
    "space_evenly_horizontal": "SpaceEvenlyAcross",
    "space_evenly_vertical": "SpaceEvenlyDown",
}


def instrument_arrange(
    app: Any,
    instrument_names: list[str],
    action: str,
) -> dict[str, Any]:
    """Align, distribute, group, or ungroup instruments on the active layout.

    Returns dict with: action, instrument_names, group_name (for group action).
    """
    active = _get_active_layout(app)
    try:
        instruments = active.Instruments
    except Exception as exc:
        raise map_com_error(exc, interface="IXaLayoutDocument", method="Instruments") from exc

    group_name: str | None = None
    mutation_attempted = False
    interface = "IViTopLevelSelection"
    method = action

    try:
        if action == "ungroup":
            # For ungroup, the first name should be the group instrument
            if not instrument_names:
                raise BridgeOperationError(
                    "instrument_names must contain the group instrument name for action='ungroup'.",
                )
            group_instr = _get_instrument_item(instruments, instrument_names[0])
            interface = "IViInstrumentRoot"
            method = "Ungroup"
            prepare_dispatch_method(group_instr, method)
            mutation_attempted = True
            group_instr.Ungroup()
        else:
            method_name = "Group" if action == "group" else _ARRANGE_METHOD_MAP.get(action)
            if method_name is None:
                raise BridgeOperationError(
                    f"Unknown arrange action '{action}'. "
                    f"Valid values: {list(_ARRANGE_METHOD_MAP.keys()) + ['group', 'ungroup']}",
                )
            sel = active.Selection
            selected_instruments = [_get_instrument_item(instruments, name) for name in instrument_names]
            for instr in selected_instruments:
                interface = "IViInstrumentRoot"
                method = "SelectMulti"
                prepare_dispatch_method(instr, method)
                mutation_attempted = True
                instr.SelectMulti()
            interface = "IViTopLevelSelection"
            method = method_name
            prepare_dispatch_method(sel, method)
            mutation_attempted = True
            result = getattr(sel, method)()
            if action == "group":
                try:
                    group_name = str(result.Name)
                except Exception:
                    group_name = None

        return {
            "action": action,
            "instrument_names": instrument_names,
            "group_name": group_name,
        }
    except BridgeError as exc:
        if mutation_attempted:
            raise _unknown_instrument_lifecycle_outcome(
                exc,
                operation="arrange",
                instrument_name=", ".join(instrument_names),
                interface=interface,
                method=method,
            ) from exc
        raise
    except Exception as exc:
        if mutation_attempted:
            raise _unknown_instrument_lifecycle_outcome(
                exc,
                operation="arrange",
                instrument_name=", ".join(instrument_names),
                interface=interface,
                method=method,
            ) from exc
        raise map_com_error(exc, interface="IViTopLevelSelection", method=action) from exc
