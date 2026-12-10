"""COM wrappers for ControlDesk ECU Diagnostics (Diagnostic2) platform interfaces.

All functions must be called on the STA thread via com_bridge.dispatch().

COM entry points:
  app.ActiveExperiment.Platforms.Item(platform_name)
    └─ .GeneralSettings.DisplayStatusInformation       (bool — suppress UI dialogs)
    └─ .ActiveDiagnosticsDatabase                      (IXaECUDiagnosticsDatabase)
         ├─ .Name                                       (read/write — rename)
         ├─ .OptimizeDatabaseEnabled                   (bool)
         ├─ .Update()
         ├─ .DatabaseFiles                             (IXaECUDiagnosticsDatabaseFiles)
         │    ├─ .AddFilesFromDirectory(path)
         │    ├─ .Add(filepath)
         │    └─ .Count / .Item(i)
         └─ .VehicleSelection
              ├─ .Vehicles.Count
              ├─ .Vehicles.Item(index_or_shortname)
              │    ├─ .ShortName / .LongName / .Description / .IsSelected
              │    └─ .Select()
              └─ .selectedVehicle.logicalLinkSelection
                   ├─ .LogicalLinks.Count
                   ├─ .LogicalLinks.Item(index_or_shortname)
                   │    ├─ .ShortName / .LongName / .DisplayName / .Description / .IsSelected
                   │    ├─ .Select()
                   │    ├─ .Protocol  (ECUDiagnosticsProtocol enum int)
                   │    ├─ .PhysicalConnection  (ECUDiagnosticsPhysicalConnection enum int)
                   │    └─ .InterfaceSelection
                   │         └─ .Vendors.Item(name)
                   │              └─ .AvailableInterfaces.Item(name)
                   │                   └─ .Channels.Item(index).Select()
                   ├─ .CreateVariableDescriptionForSelectedLogicalLinks (bool)
                   └─ .Update()
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from controldesk_mcp.com_bridge.dispatch_utils import prepare_dispatch_method
from controldesk_mcp.com_bridge.domains.platform_com import _read_connection_state
from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeError, BridgeOperationError, BridgePreconditionError


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# ── Protocol / PhysicalConnection integer maps ────────────────────────────────
# Source: ControlDesk 2026-A Automation API enum references.
_PROTOCOL_INT: dict[str, int] = {
    "ISO_14229_UDS": 2,
    "KWP2000": 1,
    "ISO_14230": 1,
}

_PHYSICAL_CONNECTION_INT: dict[str, int] = {
    "CAN": 1,
    "K_Line": 2,
    "Ethernet": 4,
}

# Diagnostic2 platform type integer (from _PLATFORM_TYPE_INT in platform_com.py)
_DIAGNOSTIC2_TYPE_INT = 27


# ── Internal helpers ──────────────────────────────────────────────────────────


def _get_platform(app: Any, platform_name: str) -> Any:
    """Return the IXaExperimentPlatform COM object for *platform_name*."""
    try:
        return app.ActiveExperiment.Platforms.Item(platform_name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Platform '{platform_name}' not found in the active experiment.",
            error_code="BRIDGE_DIAG_PLATFORM_NOT_FOUND",
            recovery_hint="Call controldesk_platform_query with action='list' to enumerate valid platform names.",
        ) from exc


def _require_diagnostic_platform(app: Any, platform_name: str) -> Any:
    """Return the Diagnostic2 platform object, raising if wrong type.

    1. Looks up the platform by name.
    2. Verifies that int(plat.Type) == 27 (Diagnostic2).
    3. Raises BridgePreconditionError with BRIDGE_DIAG_WRONG_TYPE if the type
       does not match.
    """
    plat = _get_platform(app, platform_name)
    try:
        plat_type = int(plat.Type)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperimentPlatform", method="Type") from exc
    if plat_type != _DIAGNOSTIC2_TYPE_INT:
        raise BridgePreconditionError(
            f"Platform '{platform_name}' is not a Diagnostic2 platform (type={plat_type}). "
            "Use controldesk_platform_manage with action='add', platform_type='Diagnostic2' to create one.",
            error_code="BRIDGE_DIAG_WRONG_TYPE",
            recovery_hint="Add a Diagnostic2 platform or supply the correct platform name.",
        )
    return plat


def _get_active_db(plat: Any, platform_name: str) -> Any:
    """Return ActiveDiagnosticsDatabase, raising if not accessible."""
    try:
        db = plat.ActiveDiagnosticsDatabase
        if db is None:
            raise ValueError("ActiveDiagnosticsDatabase is None")
        return db
    except Exception as exc:
        raise BridgePreconditionError(
            f"Platform '{platform_name}' has no active diagnostics database. "
            "Call controldesk_ecu_diagnostics_setup with action='add_odx_directory' to load one.",
            error_code="BRIDGE_DIAG_NO_DATABASE",
            recovery_hint="Load an ODX database directory before accessing vehicle/link settings.",
        ) from exc


def _get_logical_link_selection(plat: Any, platform_name: str) -> Any:
    """Return the LogicalLinkSelection object.

    Tries the top-level path first, then falls back to the vehicle-scoped path.
    """
    # Prefer top-level path
    try:
        lls = plat.LogicalLinkSelection
        if lls is not None:
            return lls
    except Exception:  # noqa: BLE001
        pass

    # Fallback: vehicle-scoped path
    try:
        db = _get_active_db(plat, platform_name)
        lls = db.VehicleSelection.selectedVehicle.logicalLinkSelection
        if lls is None:
            raise ValueError("logicalLinkSelection is None")
        return lls
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise BridgePreconditionError(
            f"Could not access LogicalLinkSelection on platform '{platform_name}'. "
            "Ensure a vehicle has been selected before accessing logical links.",
            error_code="BRIDGE_DIAG_NO_DATABASE",
            recovery_hint="Select a vehicle first using controldesk_ecu_diagnostics_vehicle_manage with "
            "action='select_vehicle'.",
        ) from exc


def _require_disconnected_platform(plat: Any, platform_name: str) -> None:
    if _read_connection_state(plat, platform_name) != "Disconnected":
        raise BridgePreconditionError(
            f"Diagnostic platform '{platform_name}' must be disconnected before selecting or configuring a link.",
            error_code="BRIDGE_DIAG_PLATFORM_CONNECTED",
            recovery_hint=(
                "Stop measurement and calibration, then explicitly disconnect the diagnostic platform before retrying."
            ),
        )


def _read_selection_state(obj: Any, interface: str) -> bool:
    try:
        selected = obj.IsSelected
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method="IsSelected") from exc
    if isinstance(selected, bool):
        return selected
    if type(selected) is int and selected in (0, 1, -1):
        return selected != 0
    error = BridgeOperationError(
        "Cannot determine the diagnostic selection state; IsSelected did not return a Boolean.",
        error_code="DIAG_SELECTION_STATE_UNKNOWN",
        recovery_hint="Inspect the selection in ControlDesk before performing dependent operations.",
    )
    error.com_interface, error.com_method = interface, "IsSelected"
    raise error


def _prepare_diagnostic_method(obj: Any, interface: str, method: str) -> None:
    try:
        prepare_dispatch_method(obj, method)
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method=method) from exc


def _unknown_diagnostic_mutation_outcome(
    exc: Exception,
    *,
    operation: str,
    error_code: str,
    interface: str,
    method: str,
    recovery_hint: str,
) -> BridgeOperationError:
    mapped = map_com_error(exc, interface=interface, method=method)
    error = BridgeOperationError(
        f"{operation} did not complete with a confirmed result: {mapped}",
        error_code=error_code,
        recovery_hint=recovery_hint,
        hresult=mapped.hresult,
    )
    error.com_interface, error.com_method = mapped.com_interface, mapped.com_method
    return error


# ── add_odx_files_from_directory ──────────────────────────────────────────────


def add_odx_files_from_directory(
    app: Any,
    platform_name: str,
    directory_path: str,
    db_name: str = "",
    optimize: bool = False,
) -> dict[str, Any]:
    """Add all ODX files from *directory_path* to the active diagnostics database.

    Temporarily suppresses UI dialogs and restores the original setting afterward.

    Returns a dict with keys: platform_name, directory_path, db_name, optimized,
    timestamp, and warnings.
    """
    plat = _require_diagnostic_platform(app, platform_name)

    try:
        general_settings = plat.GeneralSettings
        original_display_status_information = general_settings.DisplayStatusInformation
    except Exception as exc:
        raise map_com_error(
            exc,
            interface="IXaExperimentPlatform.GeneralSettings",
            method="DisplayStatusInformation",
        ) from exc
    if not isinstance(original_display_status_information, bool):
        raise BridgePreconditionError(
            "Could not safely preserve GeneralSettings.DisplayStatusInformation; its current value is not Boolean.",
            error_code="BRIDGE_DIAG_STATUS_SETTING_UNKNOWN",
            recovery_hint="Verify the Diagnostic2 platform setting manually before retrying ODX setup.",
        )

    operation_error: BridgeError | None = None
    restore_error: BridgeError | None = None
    mutation_started = False
    result: dict[str, Any] | None = None
    try:
        general_settings.DisplayStatusInformation = False
        db = _get_active_db(plat, platform_name)
        try:
            files = db.DatabaseFiles
        except Exception as exc:
            raise map_com_error(exc, interface="IPmECUDiagnostics2Database", method="DatabaseFiles") from exc
        _prepare_diagnostic_method(files, "IPmECUDiagnostics2DatabaseFiles", "AddFilesFromDirectory")
        _prepare_diagnostic_method(db, "IPmECUDiagnostics2Database", "Update")

        mutation_started = True
        try:
            files.AddFilesFromDirectory(directory_path)
        except Exception as exc:
            raise map_com_error(
                exc,
                interface="IPmECUDiagnostics2DatabaseFiles",
                method="AddFilesFromDirectory",
            ) from exc

        if db_name:
            try:
                db.Name = db_name
            except Exception as exc:
                raise map_com_error(exc, interface="IXaECUDiagnosticsDatabase", method="Name") from exc

        try:
            db.OptimizeDatabaseEnabled = optimize
        except Exception as exc:
            raise map_com_error(exc, interface="IPmECUDiagnostics2Database", method="OptimizeDatabaseEnabled") from exc
        try:
            db.Update()
        except Exception as exc:
            raise map_com_error(exc, interface="IPmECUDiagnostics2Database", method="Update") from exc

        warnings = ["ControlDesk does not report the number of files added by this import."]
        try:
            database_file_count = int(files.Count)
            if database_file_count < 0:
                raise ValueError(f"Invalid database file count: {database_file_count}")
        except Exception as exc:
            database_file_count = None
            mapped = map_com_error(exc, interface="IPmECUDiagnostics2DatabaseFiles", method="Count")
            warnings.append(f"The total database file count could not be read ({mapped.error_code}).")

        result = {
            "platform_name": platform_name,
            "directory_path": directory_path,
            "db_name": db_name or "",
            "files_added": None,
            "database_file_count": database_file_count,
            "optimized": optimize,
            "timestamp": _utc_now(),
            "warnings": warnings,
        }
    except Exception as exc:
        operation_error = exc if isinstance(exc, BridgeError) else map_com_error(exc)
    finally:
        try:
            general_settings.DisplayStatusInformation = original_display_status_information
        except Exception as exc:
            restore_error = map_com_error(
                exc,
                interface="IXaExperimentPlatform.GeneralSettings",
                method="DisplayStatusInformation",
            )

    if operation_error is not None:
        failure_message = str(operation_error)
        operation_error.retryable = operation_error.retryable and not mutation_started and restore_error is None
        if restore_error is not None:
            failure_message += (
                f" Restoring the original DisplayStatusInformation setting also failed "
                f"({restore_error.error_code}): {restore_error}."
            )
        operation_error.args = (failure_message,)
        if mutation_started:
            operation_error.recovery_hint = (
                "Check the loaded ODX file list before retrying because the database may have changed."
            )
        else:
            operation_error.recovery_hint = "ODX import was not started; verify the platform setting before retrying."
        operation_error.recovery_hint += (
            " Verify GeneralSettings.DisplayStatusInformation is restored to its original value."
        )
        if restore_error is not None:
            operation_error.recovery_hint += " The setting may still be False; restore it manually before continuing."
        raise operation_error

    if result is None:
        raise BridgeError(
            "ODX setup completed without a result.",
            error_code="ECU_DIAG_SETUP_RESULT_MISSING",
            retryable=False,
            recovery_hint="Query the ODX file list and verify the platform setting before retrying.",
        )
    if restore_error is not None:
        result["warnings"].append(
            "ODX files were added, but restoring GeneralSettings.DisplayStatusInformation failed "
            f"({restore_error.error_code}); the setting may remain False. Restore it manually."
        )
    return result


# ── add_odx_file ──────────────────────────────────────────────────────────────


def add_odx_file(app: Any, platform_name: str, file_path: str) -> dict[str, Any]:
    """Add a single ODX file to the active diagnostics database.

    Returns a dict with keys: platform_name, file_path, timestamp.
    """
    plat = _require_diagnostic_platform(app, platform_name)
    db = _get_active_db(plat, platform_name)

    try:
        files = db.DatabaseFiles
    except Exception as exc:
        raise map_com_error(exc, interface="IPmECUDiagnostics2Database", method="DatabaseFiles") from exc
    _prepare_diagnostic_method(files, "IPmECUDiagnostics2DatabaseFiles", "Add")
    _prepare_diagnostic_method(db, "IPmECUDiagnostics2Database", "Update")

    interface = "IPmECUDiagnostics2DatabaseFiles"
    method = "Add"
    try:
        files.Add(file_path)
        interface, method = "IPmECUDiagnostics2Database", "Update"
        db.Update()
    except Exception as exc:
        raise _unknown_diagnostic_mutation_outcome(
            exc,
            operation="ODX file import",
            error_code="DIAG_ODX_FILE_OUTCOME_UNKNOWN",
            interface=interface,
            method=method,
            recovery_hint="The database may have changed. Inspect its files and activation state before retrying.",
        ) from exc

    return {
        "platform_name": platform_name,
        "file_path": file_path,
        "timestamp": _utc_now(),
    }


# ── list_odx_files ────────────────────────────────────────────────────────────


def list_odx_files(app: Any, platform_name: str) -> dict[str, Any]:
    """Return the recorded source paths of files in the active diagnostics database.

    Returns a dict with keys: platform_name, files (list[str]), count.
    """
    plat = _require_diagnostic_platform(app, platform_name)
    db = _get_active_db(plat, platform_name)

    try:
        db_files = db.DatabaseFiles
        count = int(db_files.Count)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaECUDiagnosticsDatabaseFiles", method="Count") from exc

    files: list[str] = []
    for i in range(count):
        try:
            item = db_files.Item(i)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaECUDiagnosticsDatabaseFiles", method="Item") from exc
        try:
            path = item if isinstance(item, str) else item.SourcePath
        except Exception as exc:
            raise map_com_error(exc, interface="IPmECUDiagnostics2DatabaseFile", method="SourcePath") from exc
        if not isinstance(path, str) or not path:
            error = BridgeOperationError(
                f"ODX database file {i} has no readable source path.",
                error_code="DIAG_DATABASE_FILE_SOURCE_PATH_INVALID",
                recovery_hint="Inspect the file's source path in the ControlDesk diagnostics database.",
            )
            error.com_interface, error.com_method = "IPmECUDiagnostics2DatabaseFile", "SourcePath"
            raise error
        files.append(path)

    return {
        "platform_name": platform_name,
        "files": files,
        "count": count,
    }


# ── list_vehicles ─────────────────────────────────────────────────────────────


def list_vehicles(app: Any, platform_name: str) -> dict[str, Any]:
    """Return all vehicles from VehicleSelection.Vehicles.

    Returns a dict with keys: platform_name, vehicles (list[dict]), count.
    Each vehicle dict has: short_name, long_name, description, is_selected.
    """
    plat = _require_diagnostic_platform(app, platform_name)
    db = _get_active_db(plat, platform_name)

    try:
        vehicles_col = db.VehicleSelection.Vehicles
        count = int(vehicles_col.Count)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaECUDiagnosticsVehicleSelection", method="Vehicles.Count") from exc

    vehicles: list[dict] = []
    for i in range(count):
        try:
            v = vehicles_col.Item(i)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaECUDiagnosticsVehicles", method="Item") from exc

        def _safe(attr: str, default: str = "") -> str:
            try:
                return str(getattr(v, attr))
            except Exception:  # noqa: BLE001
                return default

        vehicles.append(
            {
                "short_name": _safe("ShortName"),
                "long_name": _safe("LongName"),
                "description": _safe("Description"),
                "is_selected": _read_selection_state(v, "IPmECUDiagnostics2Vehicle"),
            }
        )

    return {
        "platform_name": platform_name,
        "vehicles": vehicles,
        "count": count,
    }


# ── select_vehicle ────────────────────────────────────────────────────────────


def select_vehicle(app: Any, platform_name: str, vehicle_name: str) -> dict[str, Any]:
    """Select a vehicle by short name and call Update() to persist the selection.

    Returns a dict with keys: platform_name, vehicle_name, timestamp.
    """
    plat = _require_diagnostic_platform(app, platform_name)
    db = _get_active_db(plat, platform_name)

    try:
        vehicle = db.VehicleSelection.Vehicles.Item(vehicle_name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Vehicle '{vehicle_name}' not found on platform '{platform_name}'.",
            error_code="BRIDGE_DIAG_VEHICLE_NOT_FOUND",
            recovery_hint=(
                "Call controldesk_ecu_diagnostics_vehicle_manage with action='list_vehicles' to see available "
                "vehicle short names."
            ),
        ) from exc

    _prepare_diagnostic_method(vehicle, "IPmECUDiagnostics2Vehicle", "Select")
    _prepare_diagnostic_method(db, "IPmECUDiagnostics2Database", "Update")

    interface, method = "IPmECUDiagnostics2Vehicle", "Select"
    try:
        vehicle.Select()
        interface, method = "IPmECUDiagnostics2Database", "Update"
        db.Update()
    except Exception as exc:
        raise _unknown_diagnostic_mutation_outcome(
            exc,
            operation="Vehicle selection",
            error_code="DIAG_VEHICLE_SELECTION_OUTCOME_UNKNOWN",
            interface=interface,
            method=method,
            recovery_hint=(
                "The vehicle or database state may have changed. Inspect them in ControlDesk before retrying."
            ),
        ) from exc

    return {
        "platform_name": platform_name,
        "vehicle_name": vehicle_name,
        "timestamp": _utc_now(),
    }


# ── list_logical_links ────────────────────────────────────────────────────────


def list_logical_links(app: Any, platform_name: str) -> dict[str, Any]:
    """Return all logical links from LogicalLinkSelection.LogicalLinks.

    Returns a dict with keys: platform_name, logical_links (list[dict]), count.
    Each link dict has: short_name, long_name, display_name, description, is_selected.
    """
    plat = _require_diagnostic_platform(app, platform_name)
    lls = _get_logical_link_selection(plat, platform_name)

    try:
        links_col = lls.LogicalLinks
        count = int(links_col.Count)
    except Exception as exc:
        raise map_com_error(
            exc, interface="IXaECUDiagnosticsLogicalLinkSelection", method="LogicalLinks.Count"
        ) from exc

    links: list[dict] = []
    for i in range(count):
        try:
            lnk = links_col.Item(i)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaECUDiagnosticsLogicalLinks", method="Item") from exc

        def _safe(attr: str, default: str = "") -> str:
            try:
                return str(getattr(lnk, attr))
            except Exception:  # noqa: BLE001
                return default

        links.append(
            {
                "short_name": _safe("ShortName"),
                "long_name": _safe("LongName"),
                "display_name": _safe("DisplayName"),
                "description": _safe("Description"),
                "is_selected": _read_selection_state(lnk, "IPmECUDiagnostics2LogicalLink"),
            }
        )

    return {
        "platform_name": platform_name,
        "logical_links": links,
        "count": count,
    }


# ── get_logical_link_configuration ──────────────────────────────────────────


def get_logical_link_configuration(app: Any, platform_name: str, link_name: str) -> dict[str, Any]:
    """Read a named link's configuration without selecting it or updating the platform."""
    plat = _require_diagnostic_platform(app, platform_name)
    selection = _get_logical_link_selection(plat, platform_name)
    interface, member = "IPmECUDiagnostics2LogicalLinkSelection", "LogicalLinks"
    try:
        links = selection.LogicalLinks
        interface, member = "IPmECUDiagnostics2LogicalLinks", "Item"
        link = links.Item(link_name)
        interface, member = "IPmECUDiagnostics2LogicalLink", "Protocol"
        protocol_code = link.Protocol
        if type(protocol_code) is not int:
            raise ValueError("Expected an integer diagnostic protocol code.")
        member = "PhysicalConnection"
        connection_code = link.PhysicalConnection
        if type(connection_code) is not int:
            raise ValueError("Expected an integer diagnostic physical connection code.")
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method=member) from exc

    return {
        "platform_name": platform_name,
        "link_name": link_name,
        # KWP2000 is the canonical read-back name; ISO_14230 is an input alias.
        "protocol": next((name for name, code in _PROTOCOL_INT.items() if code == protocol_code), None),
        "protocol_code": protocol_code,
        "physical_connection": next(
            (name for name, code in _PHYSICAL_CONNECTION_INT.items() if code == connection_code), None
        ),
        "physical_connection_code": connection_code,
    }


# ── select_logical_link ───────────────────────────────────────────────────────


def select_logical_link(app: Any, platform_name: str, link_name: str) -> dict[str, Any]:
    """Select a logical link by short name and call Update().

    Returns a dict with keys: platform_name, link_name, timestamp.
    """
    plat = _require_diagnostic_platform(app, platform_name)
    _require_disconnected_platform(plat, platform_name)
    lls = _get_logical_link_selection(plat, platform_name)

    try:
        lnk = lls.LogicalLinks.Item(link_name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Logical link '{link_name}' not found on platform '{platform_name}'.",
            error_code="BRIDGE_DIAG_LINK_NOT_FOUND",
            recovery_hint=(
                "Call controldesk_ecu_diagnostics_link_manage with action='list_links' to see "
                "available logical link short names."
            ),
        ) from exc

    _prepare_diagnostic_method(lnk, "IPmECUDiagnostics2LogicalLink", "Select")
    _prepare_diagnostic_method(lls, "IPmECUDiagnostics2LogicalLinkSelection", "Update")

    interface, method = "IPmECUDiagnostics2LogicalLink", "Select"
    try:
        lnk.Select()
        interface, method = "IPmECUDiagnostics2LogicalLinkSelection", "Update"
        lls.Update()
    except Exception as exc:
        raise _unknown_diagnostic_mutation_outcome(
            exc,
            operation="Logical link selection",
            error_code="DIAG_LINK_SELECTION_OUTCOME_UNKNOWN",
            interface=interface,
            method=method,
            recovery_hint=(
                "The link selection may have changed. Inspect its configuration in ControlDesk before retrying."
            ),
        ) from exc

    return {
        "platform_name": platform_name,
        "link_name": link_name,
        "timestamp": _utc_now(),
    }


# ── configure_logical_link ────────────────────────────────────────────────────


def validate_logical_link_configuration(
    protocol: str,
    physical_connection: str,
) -> tuple[int, int]:
    """Validate configuration inputs without accessing ControlDesk."""
    protocol_int = _PROTOCOL_INT.get(protocol)
    if protocol_int is None:
        raise BridgePreconditionError(
            f"Unknown protocol '{protocol}'. Valid values: {list(_PROTOCOL_INT.keys())}",
            error_code="BRIDGE_DIAG_INVALID_PROTOCOL",
            recovery_hint=f"Use one of: {list(_PROTOCOL_INT.keys())}",
        )

    phys_int = _PHYSICAL_CONNECTION_INT.get(physical_connection)
    if phys_int is None:
        raise BridgePreconditionError(
            f"Unsupported physical connection '{physical_connection}'. "
            f"Valid values: {list(_PHYSICAL_CONNECTION_INT.keys())}",
            error_code="BRIDGE_DIAG_INVALID_PHYSICAL_CONNECTION",
            recovery_hint=f"Use one of: {list(_PHYSICAL_CONNECTION_INT.keys())}",
        )

    return protocol_int, phys_int


def configure_logical_link(
    app: Any,
    platform_name: str,
    link_name: str,
    protocol: str,
    physical_connection: str,
) -> dict[str, Any]:
    """Set protocol and physical connection on a logical link and call Update()."""
    protocol_int, phys_int = validate_logical_link_configuration(protocol, physical_connection)
    plat = _require_diagnostic_platform(app, platform_name)
    _require_disconnected_platform(plat, platform_name)
    lls = _get_logical_link_selection(plat, platform_name)

    try:
        lnk = lls.LogicalLinks.Item(link_name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Logical link '{link_name}' not found on platform '{platform_name}'.",
            error_code="BRIDGE_DIAG_LINK_NOT_FOUND",
            recovery_hint=(
                "Call controldesk_ecu_diagnostics_link_manage with action='list_links' to "
                "see available logical link short names."
            ),
        ) from exc

    _prepare_diagnostic_method(lnk, "IPmECUDiagnostics2LogicalLink", "Select")
    _prepare_diagnostic_method(lls, "IPmECUDiagnostics2LogicalLinkSelection", "Update")

    method = "Select"
    interface = "IPmECUDiagnostics2LogicalLink"
    try:
        lnk.Select()
        method = "Protocol"
        lnk.Protocol = protocol_int
        method = "PhysicalConnection"
        lnk.PhysicalConnection = phys_int
        interface = "IPmECUDiagnostics2LogicalLinkSelection"
        method = "Update"
        lls.Update()
    except Exception as exc:
        raise _unknown_diagnostic_mutation_outcome(
            exc,
            operation="Logical link configuration",
            error_code="DIAG_LINK_CONFIGURATION_OUTCOME_UNKNOWN",
            interface=interface,
            method=method,
            recovery_hint=(
                "The link selection or configuration may have changed. Check the logical link's selection, "
                "protocol, and physical connection in ControlDesk before retrying."
            ),
        ) from exc

    return {
        "platform_name": platform_name,
        "link_name": link_name,
        "protocol": protocol,
        "physical_connection": physical_connection,
        "timestamp": _utc_now(),
    }


# ── list_interfaces ───────────────────────────────────────────────────────────


def list_interfaces(app: Any, platform_name: str, link_name: str) -> dict[str, Any]:
    """List available CAN/interface vendors and their interfaces for a logical link.

    Returns a dict with keys: platform_name, link_name, vendors (list[dict]).
    Each vendor dict has: vendor_name, interfaces (list[str]).
    """
    plat = _require_diagnostic_platform(app, platform_name)
    lls = _get_logical_link_selection(plat, platform_name)

    try:
        lnk = lls.LogicalLinks.Item(link_name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Logical link '{link_name}' not found on platform '{platform_name}'.",
            error_code="BRIDGE_DIAG_LINK_NOT_FOUND",
            recovery_hint="Call controldesk_ecu_diagnostics_link_manage with action='list_links' first.",
        ) from exc

    try:
        interface_sel = lnk.InterfaceSelection
        vendors_col = interface_sel.Vendors
        vendor_count = int(vendors_col.Count)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaECUDiagnosticsInterfaceSelection", method="Vendors.Count") from exc

    vendors: list[dict] = []
    for vi in range(vendor_count):
        try:
            vendor = vendors_col.Item(vi)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaECUDiagnosticsVendors", method="Item") from exc

        try:
            vendor_name = str(vendor.Name)
        except Exception:  # noqa: BLE001
            vendor_name = str(vi)

        interfaces: list[str] = []
        try:
            avail = vendor.AvailableInterfaces
            iface_count = int(avail.Count)
            for ii in range(iface_count):
                try:
                    iface = avail.Item(ii)
                    interfaces.append(str(iface.Name))
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass

        vendors.append({"vendor_name": vendor_name, "interfaces": interfaces})

    return {
        "platform_name": platform_name,
        "link_name": link_name,
        "vendors": vendors,
    }


# ── select_interface_channel ──────────────────────────────────────────────────


def select_interface_channel(
    app: Any,
    platform_name: str,
    link_name: str,
    vendor_name: str,
    interface_name: str,
    channel_index: int = 0,
) -> dict[str, Any]:
    """Select a vendor / interface / channel for a logical link and call Update().

    Also sets CreateVariableDescriptionForSelectedLogicalLinks = False to avoid
    unnecessary variable description generation during automation.

    Returns a dict with keys:
      platform_name, link_name, vendor_name, interface_name, channel_index, timestamp.
    """
    plat = _require_diagnostic_platform(app, platform_name)
    lls = _get_logical_link_selection(plat, platform_name)

    try:
        lnk = lls.LogicalLinks.Item(link_name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Logical link '{link_name}' not found on platform '{platform_name}'.",
            error_code="BRIDGE_DIAG_LINK_NOT_FOUND",
            recovery_hint="Call controldesk_ecu_diagnostics_link_manage with action='list_links' first.",
        ) from exc

    try:
        interface_sel = lnk.InterfaceSelection
        vendor = interface_sel.Vendors.Item(vendor_name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Vendor '{vendor_name}' not found for link '{link_name}' on platform '{platform_name}'.",
            error_code="BRIDGE_DIAG_INTERFACE_NOT_FOUND",
            recovery_hint=(
                "Call controldesk_ecu_diagnostics_link_manage with action='list_interfaces' to see available "
                "vendors and interfaces."
            ),
        ) from exc

    try:
        iface = vendor.AvailableInterfaces.Item(interface_name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Interface '{interface_name}' not found for vendor '{vendor_name}' on link '{link_name}'.",
            error_code="BRIDGE_DIAG_INTERFACE_NOT_FOUND",
            recovery_hint=(
                "Call controldesk_ecu_diagnostics_link_manage with action='list_interfaces' to see "
                "available interfaces for this vendor."
            ),
        ) from exc

    try:
        channel = iface.Channels.Item(channel_index)
    except Exception as exc:
        raise map_com_error(exc, interface="IPmCANInterface or IPmKLineInterface", method="Channels.Item") from exc
    _prepare_diagnostic_method(channel, "IPmCANChannel or IPmKLineChannel", "Select")
    _prepare_diagnostic_method(lls, "IPmECUDiagnostics2LogicalLinkSelection", "Update")

    interface, method = "IPmCANChannel or IPmKLineChannel", "Select"
    try:
        channel.Select()
        interface, method = "IPmECUDiagnostics2LogicalLinkSelection", "CreateVariableDescriptionForSelectedLogicalLinks"
        lls.CreateVariableDescriptionForSelectedLogicalLinks = False
        method = "Update"
        lls.Update()
    except Exception as exc:
        raise _unknown_diagnostic_mutation_outcome(
            exc,
            operation="Interface selection",
            error_code="DIAG_INTERFACE_SELECTION_OUTCOME_UNKNOWN",
            interface=interface,
            method=method,
            recovery_hint=(
                "The channel selection or variable-description setting may have changed. "
                "Inspect them in ControlDesk before retrying."
            ),
        ) from exc

    return {
        "platform_name": platform_name,
        "link_name": link_name,
        "vendor_name": vendor_name,
        "interface_name": interface_name,
        "channel_index": channel_index,
        "timestamp": _utc_now(),
    }
