"""MCP tools for ControlDesk main recorder management.

Tools implemented (domain: recorder):

  MAIN (always loaded):
    recorder_main_start  — Start main recorder (write MF4 file)
    recorder_main_stop   — Stop main recorder and finalize output file
    recorder_main_manage — Combined operations: configure, get_state, invoke_trigger

  Additional operations:
    GROUP: SIGNAL_MANAGEMENT
      recorder_signal_manage — Signal list operations: add_signal, remove_signal, list_signals
    GROUP: CONFIG_MANAGEMENT
      recorder_config_manage — Export/import recorder config: export, import_signals


Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.recorder_service.
"""

from __future__ import annotations

from controldesk_mcp.models.base import DryRunPreviewResult
from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.measurement import RecorderConditionSnapshot
from controldesk_mcp.models.recorder import (
    RecorderConfigManageAction,
    RecorderConfigManageInput,
    RecorderMainAddSignalInput,
    RecorderMainAddSignalResult,
    RecorderMainConfigureInput,
    RecorderMainConfigureResult,
    RecorderMainExportInput,
    RecorderMainExportResult,
    RecorderMainGetConfigResult,
    RecorderMainGetStateInput,
    RecorderMainGetStateResult,
    RecorderMainImportSignalsInput,
    RecorderMainImportSignalsResult,
    RecorderMainInvokeTriggerInput,
    RecorderMainInvokeTriggerResult,
    RecorderMainListSignalsInput,
    RecorderMainListSignalsResult,
    RecorderMainManageAction,
    RecorderMainManageInput,
    RecorderMainRemoveSignalInput,
    RecorderMainRemoveSignalResult,
    RecorderMainStartInput,
    RecorderMainStartResult,
    RecorderMainStopInput,
    RecorderMainStopResult,
    RecorderQueryAction,
    RecorderQueryInput,
    RecorderSignalManageAction,
    RecorderSignalManageInput,
)
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import recorder_service
from controldesk_mcp.tools.recorder.error_codes import error_code_declaration_metadata
from controldesk_mcp.utils.pagination import paginate

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — recorder_main_start ─────────────────────────────────────────────


@mcp.tool(
    name="controldesk_recorder_main_start",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Starts the main recorder, which records the signals in its signal list. Before calling: "
        "configure it (controldesk_recorder_main_manage with action='configure') and add signals "
        "(controldesk_recorder_signal_manage). with_trigger=true applies the configured start and stop "
        "conditions, trigger rules and time limit. overwrite_existing=false (default) "
        "refuses an existing file with RECORDER_START_REFUSED; it never appends. "
        "ControlDesk may also start measurement and online calibration; to control their timing, call "
        "controldesk_measurement_start first, then check each state. Not idempotent: do not call while "
        "recording or waiting for a trigger; check controldesk_recorder_query with action='get_state' "
        "before retrying. Unreadable metadata keeps started=true with warnings. dry_run=true "
        "checks state only. Error codes: resource "
        "controldesk://server/error-catalogue/controldesk_recorder_main_start."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(
        ToolDomain.RECORDER,
        ToolGroup.RECORDER_MANAGEMENT,
        error_code_declaration=error_code_declaration_metadata("controldesk_recorder_main_start"),
    ),
)
async def recorder_main_start(
    params: RecorderMainStartInput,
) -> RecorderMainStartResult | DryRunPreviewResult | ErrorEnvelope:
    if params.dry_run:
        return await recorder_service.dry_run_start_recorder(params)
    return await recorder_service.start_recorder(params)


# ── Tool 2 — recorder_main_stop ──────────────────────────────────────────────


@mcp.tool(
    name="controldesk_recorder_main_stop",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Stops the main recorder and returns the files it wrote. Call it before "
        "controldesk_measurement_stop so buffered data is written. output_files lists the files of this "
        "recording only when the recorder was running before the stop; it is null while the recorder "
        "was still waiting for a trigger or when the files cannot be read. elapsed_time_s reports the "
        "recording duration. If metadata cannot be read, stopped stays true with warnings. Not "
        "idempotent: check controldesk_recorder_query with action='get_state' before retrying. "
        "dry_run=true reports whether the recorder is running or waiting for a trigger, without "
        "stopping it. Error codes: resource "
        "controldesk://server/error-catalogue/controldesk_recorder_main_stop."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(
        ToolDomain.RECORDER,
        ToolGroup.RECORDER_MANAGEMENT,
        error_code_declaration=error_code_declaration_metadata("controldesk_recorder_main_stop"),
    ),
)
async def recorder_main_stop(
    params: RecorderMainStopInput,
) -> RecorderMainStopResult | DryRunPreviewResult | ErrorEnvelope:
    if params.dry_run:
        return await recorder_service.dry_run_stop_recorder(params)
    return await recorder_service.stop_recorder(params)


# ── Tool 3 — recorder_main_manage ────────────────────────────────────────────


@mcp.tool(
    name="controldesk_recorder_main_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Configures the main recorder's output, or fires its start trigger by hand. Use "
        "controldesk_recorder_query for state and settings, controldesk_recorder_signal_manage for signals "
        "and controldesk_recorder_config_manage to export or import its configuration. Actions: "
        "'configure' — output file name, sequential naming and integration settings (requires "
        "base_filename; before starting). Every setting is written, omitted fields at their defaults; "
        "the result's 'previous' holds the replaced settings for restoring. A failed write returns "
        "RECORDER_CONFIGURE_OUTCOME_UNKNOWN; compare controldesk_recorder_query with action='get_config' "
        "before retrying. 'invoke_trigger' — start recording now instead of waiting for the trigger "
        "(recorder must be in WaitingForTrigger). Error codes: resource "
        "controldesk://server/error-catalogue/controldesk_recorder_main_manage."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(
        ToolDomain.RECORDER,
        ToolGroup.RECORDER_MANAGEMENT,
        error_code_declaration=error_code_declaration_metadata("controldesk_recorder_main_manage"),
    ),
)
async def recorder_main_manage(
    params: RecorderMainManageInput,
) -> RecorderMainConfigureResult | RecorderMainInvokeTriggerResult | ErrorEnvelope:
    action = params.action

    if action == RecorderMainManageAction.configure:
        if params.base_filename is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="base_filename is required for configure.",
                recovery_hint=("Set base_filename to the output MF4 file name (e.g., 'Recording.mf4')."),
            )
        return await recorder_service.configure_main_recorder(
            RecorderMainConfigureInput(
                base_filename=params.base_filename,
                automatic_naming_enabled=params.automatic_naming_enabled,
                automatic_naming_start_index=params.automatic_naming_start_index,
                automatic_naming_minimum_digits=params.automatic_naming_minimum_digits,
                add_to_experiment_enabled=params.add_to_experiment_enabled,
                open_in_data_pool_enabled=params.open_in_data_pool_enabled,
                write_to_file_enabled=params.write_to_file_enabled,
                automatic_signal_configuration_enabled=params.automatic_signal_configuration_enabled,
                description=params.description,
            )
        )

    # invoke_trigger
    return await recorder_service.invoke_trigger(RecorderMainInvokeTriggerInput())


# ═══════════════════════════════════════════════════════════════════════════════
# Recorder query and additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: RECORDER_QUERY ───────────────────────────────────────────────────────────
# ── Tool 4 — recorder_query ───────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_recorder_query",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Reads the main recorder state, settings or start/stop conditions; changes nothing. 'get_state' returns "
        "Idling, WaitingForTrigger or Running, and the files of the most recent recording (not the configured "
        "output file name). 'get_config' returns the settings written by controldesk_recorder_main_manage "
        "with action='configure'. 'get_condition' returns stop-condition settings and start-condition enabled "
        "state, trigger rule, delay and recording cycles. To start or stop, use "
        "controldesk_recorder_main_start or controldesk_recorder_main_stop. Error codes: resource "
        "controldesk://server/error-catalogue/controldesk_recorder_query."
    ),
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(
        ToolDomain.RECORDER,
        ToolGroup.RECORDER_MANAGEMENT,
        error_code_declaration=error_code_declaration_metadata("controldesk_recorder_query"),
    ),
)
async def recorder_query(
    params: RecorderQueryInput,
) -> RecorderMainGetStateResult | RecorderMainGetConfigResult | RecorderConditionSnapshot | ErrorEnvelope:
    if params.action == RecorderQueryAction.get_config:
        return await recorder_service.get_config()
    if params.action == RecorderQueryAction.get_condition:
        return await recorder_service.get_stop_condition()
    return await recorder_service.get_state(RecorderMainGetStateInput())


# ── GROUP: SIGNAL_MANAGEMENT ───────────────────────────────────────────────────────
# ── Tool 5 — recorder_signal_manage ───────────────────────────────────────────────


@mcp.tool(
    name="controldesk_recorder_signal_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Adds, removes or lists the signals the main recorder records. Actions: 'add_signal' (requires "
        "connection_path); 'remove_signal' (requires connection_path); 'list_signals' — paginated. Adding"
        " and removing need the recorder stopped (controldesk_recorder_query with action='get_state'). To"
        " configure output, use controldesk_recorder_main_manage with action='configure'. Error codes: resource "
        "controldesk://server/error-catalogue/controldesk_recorder_signal_manage."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(
        ToolDomain.RECORDER,
        ToolGroup.RECORDER_MANAGEMENT,
        error_code_declaration=error_code_declaration_metadata("controldesk_recorder_signal_manage"),
    ),
)
async def recorder_signal_manage(
    params: RecorderSignalManageInput,
) -> RecorderMainAddSignalResult | RecorderMainRemoveSignalResult | RecorderMainListSignalsResult | ErrorEnvelope:
    action = params.action

    if action == RecorderSignalManageAction.add_signal:
        if params.connection_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="connection_path is required for add_signal.",
                recovery_hint="Set connection_path to the signal connection path.",
            )
        return await recorder_service.add_signal(RecorderMainAddSignalInput(connection_path=params.connection_path))

    if action == RecorderSignalManageAction.remove_signal:
        if params.connection_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="connection_path is required for remove_signal.",
                recovery_hint="Set connection_path to the signal connection path.",
            )
        return await recorder_service.remove_signal(
            RecorderMainRemoveSignalInput(connection_path=params.connection_path)
        )

    # list_signals
    result = await recorder_service.list_signals(RecorderMainListSignalsInput(offset=params.offset, limit=params.limit))
    if isinstance(result, ErrorEnvelope):
        return result
    return RecorderMainListSignalsResult(**paginate(result.model_dump(), params.offset, params.limit, "signals"))


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: CONFIG_MANAGEMENT ──────────────────────────────────────────────────
# ── Tool 5 — recorder_config_manage ──────────────────────────────────────────


@mcp.tool(
    name="controldesk_recorder_config_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Exports the recorder configuration to a file, or imports signals from such a file. Actions: "
        "'export' — signal list and settings (requires full_path); 'import_signals' — replace the current"
        " signal list with the one in the file (requires full_path). Both need the recorder stopped. To "
        "set output options, use controldesk_recorder_main_manage with action='configure'. Error codes: resource "
        "controldesk://server/error-catalogue/controldesk_recorder_config_manage."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False, open_world=True),
    meta=MetaInfo(
        ToolDomain.RECORDER,
        ToolGroup.RECORDER_MANAGEMENT,
        error_code_declaration=error_code_declaration_metadata("controldesk_recorder_config_manage"),
    ),
)
async def recorder_config_manage(
    params: RecorderConfigManageInput,
) -> RecorderMainExportResult | RecorderMainImportSignalsResult | ErrorEnvelope:
    if params.full_path is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="full_path is required for export and import_signals.",
            recovery_hint="Set full_path to the absolute path of the configuration file.",
        )

    if params.action == RecorderConfigManageAction.export:
        return await recorder_service.export_recorder(
            RecorderMainExportInput(
                full_path=params.full_path,
                overwrite_existing=params.overwrite_existing,
            )
        )
    # import_signals
    return await recorder_service.import_signals_from_file(RecorderMainImportSignalsInput(full_path=params.full_path))
