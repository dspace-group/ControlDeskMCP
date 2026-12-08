"""MCP tools for ControlDesk ECU Diagnostics (Diagnostic2) platform.

Tools implemented (domain: ecu_diagnostics):

  MAIN (always loaded, ≤ 3):
    controldesk_ecu_diagnostics_setup      — ODX database setup actions:
                                             add_odx_directory, list_odx_files
    controldesk_ecu_diagnostics_link_setup — Vehicle + logical-link + interface setup:
                                             list_vehicles, select_vehicle,
                                             list_logical_links, select_logical_link,
                                             configure_logical_link, list_interfaces,
                                             select_interface

  Additional operations:
    GROUP: DATABASE_MANAGEMENT
      controldesk_ecu_diagnostics_db_manage      — add_file, list_files

    GROUP: VEHICLE_MANAGEMENT
      controldesk_ecu_diagnostics_vehicle_manage — list_vehicles, select_vehicle

    GROUP: LINK_MANAGEMENT
      controldesk_ecu_diagnostics_link_manage    — list_links, select_link,
                                                   configure_link, list_interfaces,
                                                   select_interface

Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.ecu_diagnostics_service.
"""

from __future__ import annotations

from controldesk_mcp.models.base import DeprecationNotice
from controldesk_mcp.models.ecu_diagnostics import (
    DiagAddOdxDirectoryInput,
    DiagAddOdxDirectoryResult,
    DiagAddOdxFileInput,
    DiagAddOdxFileResult,
    DiagConfigureLogicalLinkInput,
    DiagConfigureLogicalLinkResult,
    DiagDbManageAction,
    DiagDbManageInput,
    DiagGetLogicalLinkInput,
    DiagGetLogicalLinkResult,
    DiagLinkManageAction,
    DiagLinkManageInput,
    DiagLinkSetupAction,
    DiagLinkSetupConfigureLogicalLinkResult,
    DiagLinkSetupInput,
    DiagLinkSetupListInterfacesResult,
    DiagLinkSetupListLogicalLinksResult,
    DiagLinkSetupListVehiclesResult,
    DiagLinkSetupSelectInterfaceResult,
    DiagLinkSetupSelectLogicalLinkResult,
    DiagLinkSetupSelectVehicleResult,
    DiagListInterfacesInput,
    DiagListInterfacesResult,
    DiagListLogicalLinksInput,
    DiagListLogicalLinksResult,
    DiagListOdxFilesInput,
    DiagListOdxFilesResult,
    DiagListVehiclesInput,
    DiagListVehiclesResult,
    DiagSelectInterfaceInput,
    DiagSelectInterfaceResult,
    DiagSelectLogicalLinkInput,
    DiagSelectLogicalLinkResult,
    DiagSelectVehicleInput,
    DiagSelectVehicleResult,
    DiagSetupAction,
    DiagSetupInput,
    DiagVehicleManageAction,
    DiagVehicleManageInput,
)
from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import ecu_diagnostics_service

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — controldesk_ecu_diagnostics_setup ────────────────────────────────


@mcp.tool(
    name="controldesk_ecu_diagnostics_setup",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Loads an ODX diagnostic database into a Diagnostic2 platform from a directory, or lists its "
        "files. Before calling: the platform exists (controldesk_platform_manage with action='add', "
        "platform_type='Diagnostic2'). Actions: 'add_odx_directory' — add every ODX file in a directory "
        "(requires platform_name, directory_path; db_name and optimize optional; may also update the "
        "database name and optimization); 'list_odx_files' — recorded source paths, which may no longer "
        "exist (requires platform_name). To suppress blocking dialogs it sets "
        "DisplayStatusInformation=False for the import and restores it. files_added is null; "
        "database_file_count is the observed total. If an import fails after starting, inspect the "
        "database before retrying. Next: controldesk_ecu_diagnostics_vehicle_manage."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False, open_world=True),
    meta=MetaInfo(ToolDomain.ECU_DIAGNOSTICS, ToolGroup.DATABASE_MANAGEMENT),
)
async def ecu_diagnostics_setup(
    params: DiagSetupInput,
) -> DiagAddOdxDirectoryResult | DiagListOdxFilesResult | ErrorEnvelope:
    if params.action == DiagSetupAction.add_odx_directory:
        if not params.directory_path:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="directory_path is required for action='add_odx_directory'.",
                recovery_hint="Set directory_path to the absolute path of the ODX folder.",
            )
        return await ecu_diagnostics_service.add_odx_from_directory(
            DiagAddOdxDirectoryInput(
                platform_name=params.platform_name,
                directory_path=params.directory_path,
                db_name=params.db_name or "",
                optimize=params.optimize,
            )
        )
    # list_odx_files
    return await ecu_diagnostics_service.list_odx_files(
        DiagListOdxFilesInput(platform_name=params.platform_name, offset=params.offset, limit=params.limit)
    )


# ── Tool 2 — controldesk_ecu_diagnostics_link_setup ──────────────────────────


@mcp.tool(
    name="controldesk_ecu_diagnostics_link_setup",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Runs one vehicle, logical-link or interface action per call on a Diagnostic2 platform. "
        "Deprecated: use controldesk_ecu_diagnostics_vehicle_manage for vehicles, "
        "controldesk_ecu_diagnostics_link_manage for links and interfaces, and the "
        "ecu_diagnostics_setup_workflow prompt for the full sequence. "
        "All actions require platform_name: 'list_vehicles'; 'select_vehicle' "
        "(vehicle_name); 'list_logical_links'; 'select_logical_link' (link_name); "
        "'configure_logical_link' (link_name, protocol, physical_connection; CAN, K_Line or Ethernet); "
        "'list_interfaces' (link_name); 'select_interface' (link_name, vendor_name, interface_name; "
        "channel_index optional). Successful results carry deprecation (code TOOL_DEPRECATED, "
        "replacement_tool, replacement_action). Selecting or configuring a link needs the platform "
        "disconnected. A failed selection may have changed state; inspect ControlDesk before retrying."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.ECU_DIAGNOSTICS, ToolGroup.LINK_MANAGEMENT),
)
async def ecu_diagnostics_link_setup(
    params: DiagLinkSetupInput,
) -> (
    DiagLinkSetupListVehiclesResult
    | DiagLinkSetupSelectVehicleResult
    | DiagLinkSetupListLogicalLinksResult
    | DiagLinkSetupSelectLogicalLinkResult
    | DiagLinkSetupConfigureLogicalLinkResult
    | DiagLinkSetupListInterfacesResult
    | DiagLinkSetupSelectInterfaceResult
    | ErrorEnvelope
):
    result = await _run_link_setup(params)
    if isinstance(result, ErrorEnvelope):
        return result
    tool, action = _LINK_SETUP_REPLACEMENTS[params.action]
    notice = DeprecationNotice(
        replacement_tool=tool,
        replacement_action=action,
        message=f"controldesk_ecu_diagnostics_link_setup is deprecated; use {tool} with action='{action}'.",
    )
    return _LINK_SETUP_RESULTS[type(result)](**result.model_dump(), deprecation=notice)


_VEHICLE_TOOL = "controldesk_ecu_diagnostics_vehicle_manage"
_LINK_TOOL = "controldesk_ecu_diagnostics_link_manage"
_LINK_SETUP_REPLACEMENTS = {
    DiagLinkSetupAction.list_vehicles: (_VEHICLE_TOOL, DiagVehicleManageAction.list_vehicles.value),
    DiagLinkSetupAction.select_vehicle: (_VEHICLE_TOOL, DiagVehicleManageAction.select_vehicle.value),
    DiagLinkSetupAction.list_logical_links: (_LINK_TOOL, DiagLinkManageAction.list_links.value),
    DiagLinkSetupAction.select_logical_link: (_LINK_TOOL, DiagLinkManageAction.select_link.value),
    DiagLinkSetupAction.configure_logical_link: (_LINK_TOOL, DiagLinkManageAction.configure_link.value),
    DiagLinkSetupAction.list_interfaces: (_LINK_TOOL, DiagLinkManageAction.list_interfaces.value),
    DiagLinkSetupAction.select_interface: (_LINK_TOOL, DiagLinkManageAction.select_interface.value),
}
_LINK_SETUP_RESULTS = {
    DiagListVehiclesResult: DiagLinkSetupListVehiclesResult,
    DiagSelectVehicleResult: DiagLinkSetupSelectVehicleResult,
    DiagListLogicalLinksResult: DiagLinkSetupListLogicalLinksResult,
    DiagSelectLogicalLinkResult: DiagLinkSetupSelectLogicalLinkResult,
    DiagConfigureLogicalLinkResult: DiagLinkSetupConfigureLogicalLinkResult,
    DiagListInterfacesResult: DiagLinkSetupListInterfacesResult,
    DiagSelectInterfaceResult: DiagLinkSetupSelectInterfaceResult,
}


async def _run_link_setup(
    params: DiagLinkSetupInput,
) -> (
    DiagListVehiclesResult
    | DiagSelectVehicleResult
    | DiagListLogicalLinksResult
    | DiagSelectLogicalLinkResult
    | DiagConfigureLogicalLinkResult
    | DiagListInterfacesResult
    | DiagSelectInterfaceResult
    | ErrorEnvelope
):
    if params.action == DiagLinkSetupAction.list_vehicles:
        return await ecu_diagnostics_service.list_vehicles(
            DiagListVehiclesInput(platform_name=params.platform_name, offset=params.offset, limit=params.limit)
        )

    if params.action == DiagLinkSetupAction.select_vehicle:
        if not params.vehicle_name:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="vehicle_name is required for action='select_vehicle'.",
                recovery_hint="Set vehicle_name to a short name from list_vehicles.",
            )
        return await ecu_diagnostics_service.select_vehicle(
            DiagSelectVehicleInput(
                platform_name=params.platform_name,
                vehicle_name=params.vehicle_name,
            )
        )

    if params.action == DiagLinkSetupAction.list_logical_links:
        return await ecu_diagnostics_service.list_logical_links(
            DiagListLogicalLinksInput(platform_name=params.platform_name, offset=params.offset, limit=params.limit)
        )

    if params.action == DiagLinkSetupAction.select_logical_link:
        if not params.link_name:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="link_name is required for action='select_logical_link'.",
                recovery_hint="Set link_name to a short name from list_logical_links.",
            )
        return await ecu_diagnostics_service.select_logical_link(
            DiagSelectLogicalLinkInput(
                platform_name=params.platform_name,
                link_name=params.link_name,
            )
        )

    if params.action == DiagLinkSetupAction.configure_logical_link:
        if not params.link_name or params.protocol is None or params.physical_connection is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message=(
                    "link_name, protocol, and physical_connection are required for action='configure_logical_link'."
                ),
                recovery_hint=(
                    "Provide link_name (from list_logical_links), protocol "
                    "(ISO_14229_UDS/KWP2000/ISO_14230), and physical_connection "
                    "(CAN/K_Line/Ethernet)."
                ),
            )
        return await ecu_diagnostics_service.configure_logical_link(
            DiagConfigureLogicalLinkInput(
                platform_name=params.platform_name,
                link_name=params.link_name,
                protocol=params.protocol,
                physical_connection=params.physical_connection,
            )
        )

    if params.action == DiagLinkSetupAction.list_interfaces:
        if not params.link_name:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="link_name is required for action='list_interfaces'.",
                recovery_hint="Set link_name to a short name from list_logical_links.",
            )
        return await ecu_diagnostics_service.list_interfaces(
            DiagListInterfacesInput(
                platform_name=params.platform_name,
                link_name=params.link_name,
            )
        )

    # select_interface
    if not params.link_name or not params.vendor_name or not params.interface_name:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message=("link_name, vendor_name, and interface_name are required for action='select_interface'."),
            recovery_hint=("Call list_interfaces first to discover available vendors and interfaces."),
        )
    return await ecu_diagnostics_service.select_interface_channel(
        DiagSelectInterfaceInput(
            platform_name=params.platform_name,
            link_name=params.link_name,
            vendor_name=params.vendor_name,
            interface_name=params.interface_name,
            channel_index=params.channel_index,
        )
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: DATABASE_MANAGEMENT ────────────────────────────────────────────────
# ── Tool 4 — controldesk_ecu_diagnostics_db_manage ───────────────────────────


@mcp.tool(
    name="controldesk_ecu_diagnostics_db_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Adds one ODX file to a Diagnostic2 platform's database, or lists the database files. To add a "
        "whole directory, use controldesk_ecu_diagnostics_setup. Actions: 'add_file' (requires "
        "platform_name, file_path); 'list_files' — recorded source paths, which may no longer exist "
        "(requires platform_name). DIAG_ODX_FILE_OUTCOME_UNKNOWN means the database may have changed; "
        "inspect it before retrying."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False, open_world=True),
    meta=MetaInfo(ToolDomain.ECU_DIAGNOSTICS, ToolGroup.DATABASE_MANAGEMENT),
)
async def ecu_diagnostics_db_manage(
    params: DiagDbManageInput,
) -> DiagAddOdxFileResult | DiagListOdxFilesResult | ErrorEnvelope:
    if params.action == DiagDbManageAction.add_file:
        if not params.file_path:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="file_path is required for action='add_file'.",
                recovery_hint="Set file_path to the absolute path of the ODX file to add.",
            )
        return await ecu_diagnostics_service.add_odx_file(
            DiagAddOdxFileInput(
                platform_name=params.platform_name,
                file_path=params.file_path,
            )
        )
    # list_files
    return await ecu_diagnostics_service.list_odx_files(
        DiagListOdxFilesInput(platform_name=params.platform_name, offset=params.offset, limit=params.limit)
    )


# ── GROUP: VEHICLE_MANAGEMENT ─────────────────────────────────────────────────
# ── Tool 5 — controldesk_ecu_diagnostics_vehicle_manage ──────────────────────


@mcp.tool(
    name="controldesk_ecu_diagnostics_vehicle_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Lists the vehicles of a Diagnostic2 platform's ODX database or selects one (requires "
        "platform_name). Actions: 'list_vehicles'; 'select_vehicle' (requires vehicle_name, a short name "
        "from the list). Listing fails if the current selection cannot be read. "
        "DIAG_VEHICLE_SELECTION_OUTCOME_UNKNOWN means the selection or database may have changed; inspect"
        " ControlDesk before retrying. Next: controldesk_ecu_diagnostics_link_manage."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.ECU_DIAGNOSTICS, ToolGroup.VEHICLE_MANAGEMENT),
)
async def ecu_diagnostics_vehicle_manage(
    params: DiagVehicleManageInput,
) -> DiagListVehiclesResult | DiagSelectVehicleResult | ErrorEnvelope:
    if params.action == DiagVehicleManageAction.list_vehicles:
        return await ecu_diagnostics_service.list_vehicles(
            DiagListVehiclesInput(platform_name=params.platform_name, offset=params.offset, limit=params.limit)
        )
    # select_vehicle
    if not params.vehicle_name:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="vehicle_name is required for action='select_vehicle'.",
            recovery_hint="Set vehicle_name to a short name from list_vehicles.",
        )
    return await ecu_diagnostics_service.select_vehicle(
        DiagSelectVehicleInput(
            platform_name=params.platform_name,
            vehicle_name=params.vehicle_name,
        )
    )


# ── GROUP: LINK_MANAGEMENT ────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_ecu_diagnostics_link_query",
    tool_category=MCPToolCategory.ADD_ON,
    description=(
        "Reads a logical link's configured diagnostic protocol and physical connection type, not its "
        "runtime connection state (requires platform_name and link_name). Does not select or update "
        "the link and can run while connected. Returns raw ControlDesk codes even when their names are "
        "unknown. Find link names with controldesk_ecu_diagnostics_link_manage with action='list_links'; "
        "check runtime connectivity with controldesk_platform_query with action='get_connection_state'."
    ),
    annotations=AnnotationInfo(read_only=True),
    meta=MetaInfo(ToolDomain.ECU_DIAGNOSTICS, ToolGroup.LINK_MANAGEMENT),
)
async def ecu_diagnostics_link_query(params: DiagGetLogicalLinkInput) -> DiagGetLogicalLinkResult | ErrorEnvelope:
    return await ecu_diagnostics_service.get_logical_link_configuration(params)


# ── Tool 6 — controldesk_ecu_diagnostics_link_manage ─────────────────────────


@mcp.tool(
    name="controldesk_ecu_diagnostics_link_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Lists, selects and configures the logical links of a Diagnostic2 platform and chooses their "
        "interface (requires platform_name). Actions: 'list_links'; 'select_link' (link_name); "
        "'configure_link' (link_name, protocol, physical_connection; CAN, K_Line or Ethernet, not LIN, "
        "FlexRay or DoIP); 'list_interfaces' (link_name); 'select_interface' (link_name, vendor_name, "
        "interface_name; channel_index optional; sets "
        "CreateVariableDescriptionForSelectedLogicalLinks=False). Selecting or configuring a link needs "
        "the platform disconnected. A failed selection may still have changed state; inspect ControlDesk "
        "before retrying."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.ECU_DIAGNOSTICS, ToolGroup.LINK_MANAGEMENT),
)
async def ecu_diagnostics_link_manage(
    params: DiagLinkManageInput,
) -> (
    DiagListLogicalLinksResult
    | DiagSelectLogicalLinkResult
    | DiagConfigureLogicalLinkResult
    | DiagListInterfacesResult
    | DiagSelectInterfaceResult
    | ErrorEnvelope
):
    if params.action == DiagLinkManageAction.list_links:
        return await ecu_diagnostics_service.list_logical_links(
            DiagListLogicalLinksInput(platform_name=params.platform_name, offset=params.offset, limit=params.limit)
        )

    if params.action == DiagLinkManageAction.select_link:
        if not params.link_name:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="link_name is required for action='select_link'.",
                recovery_hint="Set link_name to a short name from list_links.",
            )
        return await ecu_diagnostics_service.select_logical_link(
            DiagSelectLogicalLinkInput(
                platform_name=params.platform_name,
                link_name=params.link_name,
            )
        )

    if params.action == DiagLinkManageAction.configure_link:
        if not params.link_name or params.protocol is None or params.physical_connection is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message=("link_name, protocol, and physical_connection are required for action='configure_link'."),
                recovery_hint=("Provide link_name (from list_links), protocol, and physical_connection."),
            )
        return await ecu_diagnostics_service.configure_logical_link(
            DiagConfigureLogicalLinkInput(
                platform_name=params.platform_name,
                link_name=params.link_name,
                protocol=params.protocol,
                physical_connection=params.physical_connection,
            )
        )

    if params.action == DiagLinkManageAction.list_interfaces:
        if not params.link_name:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="link_name is required for action='list_interfaces'.",
                recovery_hint="Set link_name to a short name from list_links.",
            )
        return await ecu_diagnostics_service.list_interfaces(
            DiagListInterfacesInput(
                platform_name=params.platform_name,
                link_name=params.link_name,
            )
        )

    # select_interface
    if not params.link_name or not params.vendor_name or not params.interface_name:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message=("link_name, vendor_name, and interface_name are required for action='select_interface'."),
            recovery_hint=("Call list_interfaces first to discover available vendors and interfaces."),
        )
    return await ecu_diagnostics_service.select_interface_channel(
        DiagSelectInterfaceInput(
            platform_name=params.platform_name,
            link_name=params.link_name,
            vendor_name=params.vendor_name,
            interface_name=params.interface_name,
            channel_index=params.channel_index,
        )
    )
