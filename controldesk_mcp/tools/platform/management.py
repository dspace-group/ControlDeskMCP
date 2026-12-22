"""MCP tools for ControlDesk platform management.

Tools implemented (domain: platform management):

  MAIN (always loaded):
    platform_connect    — Establish the ECU communication link
    platform_disconnect — Release the ECU communication link
    platform_manage     — All platform configuration/query operations (14 actions)

  Additional operations:
    GROUP: ADMIN
      platform_admin_manage — Admin operations: remove, rename, set_enabled

    GROUP: HARDWARE
      platform_hardware_manage — Hardware registry operations: register_hardware,
                                  clear_registered, list_registered_hardware,
                                  get_registered_info, refresh_configuration,
                                  refresh_interface_connections


Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.platform_service.
"""

from __future__ import annotations

from controldesk_mcp.models.base import ImpactPreviewResult
from controldesk_mcp.models.errors import ErrorEnvelope, preview_args_rejected
from controldesk_mcp.models.platform import (
    PlatformAddInput,
    PlatformAddRegisteredInput,
    PlatformAddRegisteredResult,
    PlatformAddResult,
    PlatformAddVariableDescriptionInput,
    PlatformAddVariableDescriptionResult,
    PlatformAdminManageAction,
    PlatformAdminManageInput,
    PlatformClearRegisteredAborted,
    PlatformClearRegisteredInput,
    PlatformClearRegisteredResult,
    PlatformConfigureCalibrationBehaviorInput,
    PlatformConfigureCalibrationBehaviorResult,
    PlatformConfigureInput,
    PlatformConfigureResult,
    PlatformConfigureTransportInput,
    PlatformConfigureTransportResult,
    PlatformConnectInput,
    PlatformConnectResult,
    PlatformDisconnectInput,
    PlatformDisconnectResult,
    PlatformGetConnectionStateInput,
    PlatformGetConnectionStateResult,
    PlatformGetInfoInput,
    PlatformGetInfoResult,
    PlatformGetRegisteredInfoResult,
    PlatformHardwareManageAction,
    PlatformHardwareManageInput,
    PlatformListHardwareTypesResult,
    PlatformListInterfacesInput,
    PlatformListInterfacesResult,
    PlatformListRegisteredHardwareResult,
    PlatformListResult,
    PlatformListTypesResult,
    PlatformManageAction,
    PlatformManageInput,
    PlatformQueryAction,
    PlatformQueryInput,
    PlatformRefreshConfigurationInput,
    PlatformRefreshConfigurationResult,
    PlatformRefreshInterfaceConnectionsAborted,
    PlatformRefreshInterfaceConnectionsInput,
    PlatformRefreshInterfaceConnectionsResult,
    PlatformRegisterHardwareInput,
    PlatformRegisterHardwareResult,
    PlatformRemoveInput,
    PlatformRemoveResult,
    PlatformRenameInput,
    PlatformRenameResult,
    PlatformSelectInterfaceManualInput,
    PlatformSelectInterfaceManualResult,
    PlatformSetApiVersionInput,
    PlatformSetApiVersionResult,
    PlatformSetEnabledInput,
    PlatformSetEnabledResult,
)
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import platform_service
from controldesk_mcp.utils.pagination import paginate

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — platform_connect ─────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_platform_connect",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Connects ControlDesk to a platform of the active experiment before calibration or measurement. "
        "Use controldesk_platform_disconnect to release it. Before calling: XCPonCAN and CCP need an interface "
        "(controldesk_platform_manage with action='select_interface_manual' or 'configure'); "
        "CAN, LIN and FlexRay monitoring on virtual CAN"
        " needs can_interface='Virtual' set with action='configure'; SCALEXIO, DS1202, DS1203, DS1403 and"
        " MABX need a loaded variable description and powered hardware; VEOS needs a running VEOS "
        "(default 127.0.0.1) and a variable description; XCPonEthernet needs "
        "action='configure_transport'. An already connected platform is a no-op; unknown states are refused. "
        "Do not retry automatically: names can resolve differently if the active experiment changes. "
        "Verify the target and check controldesk_platform_query with action='get_connection_state' first."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.PLATFORM, ToolGroup.CONNECTIVITY),
)
async def platform_connect(params: PlatformConnectInput) -> PlatformConnectResult | ErrorEnvelope:
    return await platform_service.connect_platform(params)


# ── Tool 2 — platform_disconnect ──────────────────────────────────────────────


@mcp.tool(
    name="controldesk_platform_disconnect",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Disconnects ControlDesk from one platform of the active experiment, which can interrupt calibration "
        "or measurement on it. Before calling: stop online calibration (controldesk_calibration_stop) and measurement "
        "(controldesk_measurement_stop) for the platform; an unknown state is refused. State checks are "
        "snapshots; an already disconnected platform is a no-op. Do not retry automatically: the same name can "
        "refer to a different platform if the active experiment changes. Verify the target and check "
        "controldesk_platform_query with action='get_connection_state' first."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.PLATFORM, ToolGroup.CONNECTIVITY),
)
async def platform_disconnect(
    params: PlatformDisconnectInput,
) -> PlatformDisconnectResult | ErrorEnvelope:
    return await platform_service.disconnect_platform(params)


# ── Tool 3 — platform_manage ──────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_platform_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Adds platforms to the active experiment and configures them: interface, transport, calibration "
        "start-up, API version and variable descriptions. Use controldesk_platform_query to read, "
        "controldesk_platform_admin_manage to remove, rename or disable, and "
        "controldesk_platform_hardware_manage for registered hardware. Actions: 'add' (requires "
        "platform_type); 'activate_registered' — attach registered hardware (requires unique_name); "
        "'configure' — CAN interface or hardware assignment (requires platform_name); "
        "'configure_calibration_behavior' (requires platform_name, calibration_behavior, initial_page); "
        "'configure_transport' — CAN baud rate or Ethernet adapter (requires platform_name); "
        "'set_api_version' (requires version); 'select_interface_manual' — CAN vendor, interface and "
        "channel (requires platform_name, vendor_name, interface_name, channel_index); "
        "'add_variable_description' — load an A2L, SDF, DBC or LDF file (requires platform_name, "
        "file_path). Not idempotent: 'add' again can create a duplicate, so check action='list' of "
        "controldesk_platform_query first."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False, open_world=True),
    meta=MetaInfo(ToolDomain.PLATFORM, ToolGroup.CONFIGURATION),
)
async def platform_manage(
    params: PlatformManageInput,
) -> (
    PlatformAddResult
    | PlatformAddRegisteredResult
    | PlatformConfigureResult
    | PlatformConfigureCalibrationBehaviorResult
    | PlatformConfigureTransportResult
    | PlatformSetApiVersionResult
    | PlatformSelectInterfaceManualResult
    | PlatformAddVariableDescriptionResult
    | ErrorEnvelope
):
    action = params.action

    if action == PlatformManageAction.add:
        if params.platform_type is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="platform_type is required for add.",
                recovery_hint="Set platform_type to the type of platform to add.",
            )
        return await platform_service.add_platform(PlatformAddInput(platform_type=params.platform_type))

    if action == PlatformManageAction.activate_registered:
        if params.unique_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="unique_name is required for activate_registered.",
                recovery_hint="Set unique_name returned by controldesk_platform_hardware_manage with "
                "action='register_hardware'.",
            )
        return await platform_service.add_registered_platform(
            PlatformAddRegisteredInput(unique_name=params.unique_name)
        )

    if action == PlatformManageAction.configure:
        if params.platform_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="platform_name is required for configure.",
                recovery_hint="Set platform_name to the name of the platform to configure.",
            )
        return await platform_service.configure_platform(
            PlatformConfigureInput(
                platform_name=params.platform_name,
                can_interface=params.can_interface,
                ip_address=params.ip_address,
                mac_address=params.mac_address,
                board_name=params.board_name,
                assignment_mode=params.assignment_mode,
                calibration_behavior=params.calibration_behavior,
            )
        )

    if action == PlatformManageAction.configure_calibration_behavior:
        if params.platform_name is None or params.calibration_behavior is None or params.initial_page is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message=(
                    "platform_name, calibration_behavior, and initial_page are required "
                    "for configure_calibration_behavior."
                ),
                recovery_hint="Set all three required fields.",
            )
        from controldesk_mcp.models.platform import OnlineCalibrationBehavior

        return await platform_service.configure_calibration_behavior(
            PlatformConfigureCalibrationBehaviorInput(
                platform_name=params.platform_name,
                calibration_behavior=OnlineCalibrationBehavior(params.calibration_behavior),
                initial_page=params.initial_page,
            )
        )

    if action == PlatformManageAction.configure_transport:
        if params.platform_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="platform_name is required for configure_transport.",
                recovery_hint="Set platform_name to the name of the platform to configure.",
            )
        return await platform_service.configure_transport(
            PlatformConfigureTransportInput(
                platform_name=params.platform_name,
                baud_rate=params.baud_rate,
                ethernet_protocol=params.ethernet_protocol,
                automatic_adapter=params.automatic_adapter,
                adapter_name=params.adapter_name,
            )
        )

    if action == PlatformManageAction.set_api_version:
        if params.version is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="version is required for set_api_version.",
                recovery_hint="Set version to 'APIVersion1' or 'APIVersion2'.",
            )
        return await platform_service.set_api_version(PlatformSetApiVersionInput(version=params.version))

    if action == PlatformManageAction.select_interface_manual:
        if (
            params.platform_name is None
            or params.vendor_name is None
            or params.interface_name is None
            or params.channel_index is None
        ):
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message=(
                    "platform_name, vendor_name, interface_name, and channel_index "
                    "are required for select_interface_manual."
                ),
                recovery_hint="Set all four required fields.",
            )
        return await platform_service.select_interface_manual(
            PlatformSelectInterfaceManualInput(
                platform_name=params.platform_name,
                vendor_name=params.vendor_name,
                interface_name=params.interface_name,
                channel_index=params.channel_index,
            )
        )

    if action == PlatformManageAction.add_variable_description:
        if params.platform_name is None or params.file_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="platform_name and file_path are required for add_variable_description.",
                recovery_hint="Set platform_name and file_path to the variable description file.",
            )
        return await platform_service.add_variable_description(
            PlatformAddVariableDescriptionInput(platform_name=params.platform_name, file_path=params.file_path)
        )

    return ErrorEnvelope(
        error_code="INVALID_ACTION",
        category="INPUT_VALIDATION",
        message=f"Unknown action '{params.action}' for controldesk_platform_manage.",
        recovery_hint=(
            "Valid mutating actions: add, activate_registered, configure, "
            "configure_calibration_behavior, configure_transport, set_api_version, "
            "select_interface_manual, add_variable_description."
        ),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: PLATFORM_QUERY ───────────────────────────────────────────────────────────
# ── Tool 4 — platform_query ─────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_platform_query",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Reads platforms of the active experiment and the platform types and CAN interfaces available; "
        "changes nothing. To change platforms use controldesk_platform_manage. Actions: 'list' — "
        "platforms in the active experiment, paginated; 'get_info' — details of a platform (requires "
        "platform_name); 'get_connection_state' — whether a platform is connected (requires "
        "platform_name); 'list_interfaces' — CAN vendors, interfaces and channels for a platform "
        "(requires platform_name); 'list_types' — every supported platform type name; "
        "'list_hardware_types' — hardware types and how each is registered."
    ),
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(ToolDomain.PLATFORM, ToolGroup.CONFIGURATION),
)
async def platform_query(
    params: PlatformQueryInput,
) -> (
    PlatformListResult
    | PlatformGetInfoResult
    | PlatformGetConnectionStateResult
    | PlatformListInterfacesResult
    | PlatformListTypesResult
    | PlatformListHardwareTypesResult
    | ErrorEnvelope
):
    action = params.action

    if action == PlatformQueryAction.list:
        result = await platform_service.list_platforms()
        if isinstance(result, ErrorEnvelope):
            return result
        return PlatformListResult(**paginate(result.model_dump(), params.offset, params.limit, "platforms"))

    if action == PlatformQueryAction.get_info:
        if params.platform_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="platform_name is required for get_info.",
                recovery_hint="Set platform_name to the name of the platform to query.",
            )
        return await platform_service.get_platform_info(PlatformGetInfoInput(platform_name=params.platform_name))

    if action == PlatformQueryAction.get_connection_state:
        if params.platform_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="platform_name is required for get_connection_state.",
                recovery_hint="Set platform_name to the name of the platform to query.",
            )
        return await platform_service.get_connection_state(
            PlatformGetConnectionStateInput(platform_name=params.platform_name)
        )

    if action == PlatformQueryAction.list_interfaces:
        if params.platform_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="platform_name is required for list_interfaces.",
                recovery_hint="Set platform_name to enumerate its available interfaces.",
            )
        return await platform_service.list_interfaces(PlatformListInterfacesInput(platform_name=params.platform_name))

    if action == PlatformQueryAction.list_types:
        return await platform_service.list_platform_types()

    # list_hardware_types
    return await platform_service.list_hardware_types()


# ── GROUP: ADMIN ─────────────────────────────────────────────────────────────────
# ── Tool 5 — platform_admin_manage ───────────────────────────────────────────────


@mcp.tool(
    name="controldesk_platform_admin_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Removes, renames, enables or disables a platform in the active experiment. To connect or "
        "disconnect, use controldesk_platform_connect or controldesk_platform_disconnect; to configure, "
        "controldesk_platform_manage. Actions: 'remove' (requires platform_name; disconnect the platform "
        "first); 'rename' (requires platform_name, new_name; the name must be unique in the experiment); "
        "'set_enabled' (requires platform_name, enabled; disabling does not disconnect a connected "
        "platform)."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.PLATFORM, ToolGroup.CONFIGURATION),
)
async def platform_admin_manage(
    params: PlatformAdminManageInput,
) -> PlatformRemoveResult | PlatformRenameResult | PlatformSetEnabledResult | ErrorEnvelope:
    if params.action == PlatformAdminManageAction.remove:
        if params.platform_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="platform_name is required for remove.",
                recovery_hint="Set platform_name to the name of the platform to remove.",
            )
        return await platform_service.remove_platform(PlatformRemoveInput(platform_name=params.platform_name))

    if params.action == PlatformAdminManageAction.rename:
        if params.platform_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="platform_name is required for rename.",
                recovery_hint="Set platform_name to the current name of the platform.",
            )
        if params.new_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="new_name is required for rename.",
                recovery_hint="Set new_name to the desired new name for the platform.",
            )
        return await platform_service.rename_platform(
            PlatformRenameInput(platform_name=params.platform_name, new_name=params.new_name)
        )

    # set_enabled
    if params.platform_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="platform_name is required for set_enabled.",
            recovery_hint="Set platform_name to the name of the platform.",
        )
    if params.enabled is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="enabled is required for set_enabled.",
            recovery_hint="Set enabled=true to enable or enabled=false to disable the platform.",
        )
    return await platform_service.set_platform_enabled(
        PlatformSetEnabledInput(platform_name=params.platform_name, enabled=params.enabled)
    )


_PREVIEW_ACTIONS = (
    PlatformHardwareManageAction.clear_registered,
    PlatformHardwareManageAction.refresh_interface_connections,
)


# ── GROUP: HARDWARE ───────────────────────────────────────────────────────────
# ── Tool 5 — platform_hardware_manage ────────────────────────────────────────


@mcp.tool(
    name="controldesk_platform_hardware_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Registers IP-addressable hardware and maintains ControlDesk's register of hardware platforms. To"
        " attach registered hardware to the experiment, use controldesk_platform_manage with "
        "action='activate_registered'. Actions: 'register_hardware' (requires platform_type, ip_address; "
        "SCALEXIO, DS1202, DS1203, DS1403, MABX or remote VEOS); 'list_registered_hardware' — paginated; "
        "'get_registered_info' (requires index); 'refresh_configuration' — re-read the configuration, "
        "which can connect or disconnect platforms; 'clear_registered' — remove every registered platform"
        " (requires confirm=true); 'refresh_interface_connections' — delete platforms, clear the device "
        "driver and re-register them (set confirm=true). The last two are destructive and fail while other "
        "applications use the driver unless force_driver_reset=true; dry_run=true lists the platforms and "
        "returns a preview_token instead."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.PLATFORM, ToolGroup.HARDWARE),
)
async def platform_hardware_manage(
    params: PlatformHardwareManageInput,
) -> (
    PlatformRegisterHardwareResult
    | PlatformClearRegisteredResult
    | PlatformClearRegisteredAborted
    | PlatformListRegisteredHardwareResult
    | PlatformGetRegisteredInfoResult
    | PlatformRefreshConfigurationResult
    | PlatformRefreshInterfaceConnectionsResult
    | PlatformRefreshInterfaceConnectionsAborted
    | ImpactPreviewResult
    | ErrorEnvelope
):
    action = params.action
    if action in _PREVIEW_ACTIONS:
        if params.dry_run:
            return await platform_service.preview_registered_platforms(action.value, params.force_driver_reset)
    elif params.dry_run or params.preview_token is not None:
        return preview_args_rejected(action.value, *(preview.value for preview in _PREVIEW_ACTIONS))

    if action == PlatformHardwareManageAction.register_hardware:
        if params.platform_type is None or params.ip_address is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="platform_type and ip_address are required for register_hardware.",
                recovery_hint="Set platform_type (e.g., 'SCALEXIO') and ip_address.",
            )
        return await platform_service.register_hardware_platform(
            PlatformRegisterHardwareInput(platform_type=params.platform_type, ip_address=params.ip_address)
        )

    if action == PlatformHardwareManageAction.clear_registered:
        if params.confirm is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="confirm is required for clear_registered.",
                recovery_hint="Set confirm=true to proceed or confirm=false to get a warning.",
            )
        return await platform_service.clear_registered_platforms(
            PlatformClearRegisteredInput(
                confirm=params.confirm,
                force_driver_reset=params.force_driver_reset,
                preview_token=params.preview_token,
            )
        )

    if action == PlatformHardwareManageAction.list_registered_hardware:
        result = await platform_service.list_registered_hardware()
        if isinstance(result, ErrorEnvelope):
            return result
        return PlatformListRegisteredHardwareResult(
            **paginate(result.model_dump(), params.offset, params.limit, "registered_platforms")
        )

    if action == PlatformHardwareManageAction.get_registered_info:
        if params.index is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="index is required for get_registered_info.",
                recovery_hint="Set index to the zero-based registry index.",
            )
        return await platform_service.get_registered_info(params.index)

    if action == PlatformHardwareManageAction.refresh_configuration:
        return await platform_service.refresh_platform_configuration(PlatformRefreshConfigurationInput())

    # refresh_interface_connections
    return await platform_service.refresh_interface_connections(
        PlatformRefreshInterfaceConnectionsInput(
            confirm=params.confirm,
            force_driver_reset=params.force_driver_reset,
            preview_token=params.preview_token,
        )
    )
