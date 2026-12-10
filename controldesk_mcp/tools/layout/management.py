"""MCP tools for ControlDesk layout management.

Tools implemented (domain: layout management):

  MAIN (always loaded):
    layout_list    — Enumerate currently open layouts in the active experiment
    layout_manage  — Combined lifecycle operations: create, open, save, close, activate,
                     get_info, configure

  Additional operations:
    GROUP: LAYOUT_IO
      layout_io_manage — Export/import layouts and connection files

COM entry point: app.LayoutManagement (IXaLayoutManagement)
Prerequisite: controldesk_app_start_or_attach must have been called; experiment must be open.
Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations only.
All orchestration is delegated to controldesk_mcp.services.layout_service.
"""

from __future__ import annotations

from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.layout import (
    LayoutActivateResult,
    LayoutCloseResult,
    LayoutConfigureResult,
    LayoutCreateResult,
    LayoutExportConnectionFileResult,
    LayoutExportResult,
    LayoutGetInfoResult,
    LayoutImportConnectionFileResult,
    LayoutImportResult,
    LayoutIoManageAction,
    LayoutIoManageInput,
    LayoutListInput,
    LayoutListResult,
    LayoutManageAction,
    LayoutManageInput,
    LayoutOpenResult,
    LayoutQueryInput,
    LayoutSaveResult,
)
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import layout_service
from controldesk_mcp.utils.pagination import paginate

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — layout_list ──────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_layout_list",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Lists the layouts open in the active experiment with name, file path, active state and editing "
        "mode. The names are the exact values for controldesk_layout_manage, controldesk_layout_query and"
        " controldesk_layout_io_manage. Before calling: ControlDesk is attached and an experiment is "
        "open."
    ),
    annotations=AnnotationInfo(read_only=True),
    meta=MetaInfo(ToolDomain.LAYOUT, ToolGroup.LAYOUT_MANAGEMENT),
)
async def layout_list(params: LayoutListInput) -> LayoutListResult | ErrorEnvelope:
    result = await layout_service.layout_list()
    if isinstance(result, ErrorEnvelope):
        return result
    return LayoutListResult(**paginate(result.model_dump(), params.offset, params.limit, "layouts"))


# ── Tool 2 — layout_query ─────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_layout_query",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Reads one open layout's metadata: name, file_path, is_open, is_active and editing_mode (requires"
        " name); changes nothing. To list open layouts and their names, use controldesk_layout_list."
    ),
    annotations=AnnotationInfo(read_only=True),
    meta=MetaInfo(ToolDomain.LAYOUT, ToolGroup.LAYOUT_MANAGEMENT),
)
async def layout_query(params: LayoutQueryInput) -> LayoutGetInfoResult | ErrorEnvelope:
    if params.name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="name is required for action='get_info'.",
            recovery_hint="Set name to the layout name (use controldesk_layout_list to discover available names).",
        )
    return await layout_service.layout_get_info(params.name)


# ── Tool 3 — layout_manage ────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_layout_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Creates, opens, saves, closes, activates or sets the editing mode of a layout. Use "
        "controldesk_layout_list for names, controldesk_layout_query for metadata and "
        "controldesk_layout_io_manage to export or import. Actions (all require name): 'create' — new "
        "empty layout; 'open' — open and show a layout; 'save' — save to its .cdl file; 'close' — close "
        "it (save_before_close defaults to true); 'activate' — bring it to the foreground; 'configure' — "
        "set editing_mode to Design, Runtime or Hybrid. Not idempotent: repeating 'create' with the same "
        "name is not guaranteed safe, so check controldesk_layout_list before retrying."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.LAYOUT, ToolGroup.LAYOUT_MANAGEMENT),
)
async def layout_manage(
    params: LayoutManageInput,
) -> (
    LayoutCreateResult
    | LayoutOpenResult
    | LayoutSaveResult
    | LayoutCloseResult
    | LayoutActivateResult
    | LayoutGetInfoResult
    | LayoutConfigureResult
    | ErrorEnvelope
):
    action = params.action

    if (
        action
        in (
            LayoutManageAction.create,
            LayoutManageAction.open,
            LayoutManageAction.save,
            LayoutManageAction.close,
            LayoutManageAction.activate,
            LayoutManageAction.configure,
        )
        and params.name is None
    ):
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message=f"name is required for action='{action.value}'.",
            recovery_hint=("Set name to the layout name (use controldesk_layout_list to discover available names)."),
        )

    if action == LayoutManageAction.create:
        return await layout_service.layout_create(params.name)

    if action == LayoutManageAction.open:
        return await layout_service.layout_open(params.name)

    if action == LayoutManageAction.save:
        return await layout_service.layout_save(params.name)

    if action == LayoutManageAction.close:
        return await layout_service.layout_close(params.name, params.save_before_close)

    if action == LayoutManageAction.activate:
        return await layout_service.layout_activate(params.name)

    # configure
    if params.editing_mode is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="editing_mode is required for action='configure'.",
            recovery_hint="Set editing_mode to one of: Design, Runtime, Hybrid.",
        )
    return await layout_service.layout_configure(params.name, params.editing_mode.value)


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: LAYOUT_IO ──────────────────────────────────────────────────────────
# ── Tool 4 — layout_io_manage ─────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_layout_io_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Exports or imports layout files (.lax) and signal connection files (.cdx). Actions: 'export' — "
        "the active layout to a .lax file (requires export_path); 'import' — a .lax file into the active "
        "experiment (requires import_path); 'export_connection_file' — the active layout's signal "
        "connections to a .cdx file (requires connection_file_path); 'import_connection_file' — a .cdx "
        "file into the experiment (requires connection_file_path). To open or save layouts, use "
        "controldesk_layout_manage."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False, open_world=True),
    meta=MetaInfo(ToolDomain.LAYOUT, ToolGroup.LAYOUT_IO),
)
async def layout_io_manage(
    params: LayoutIoManageInput,
) -> (
    LayoutExportResult
    | LayoutImportResult
    | LayoutImportConnectionFileResult
    | LayoutExportConnectionFileResult
    | ErrorEnvelope
):
    action = params.action

    if action == LayoutIoManageAction.export:
        if params.export_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="export_path is required for action='export'.",
                recovery_hint="Provide the full file path for the .lax export file.",
            )
        return await layout_service.layout_export(params.export_path)

    if action == LayoutIoManageAction.import_:
        if params.import_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="import_path is required for action='import'.",
                recovery_hint="Provide the full file path of the .lax file to import.",
            )
        return await layout_service.layout_import(params.import_path)

    if action == LayoutIoManageAction.import_connection_file:
        if params.connection_file_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="connection_file_path is required for action='import_connection_file'.",
                recovery_hint="Provide the full file path of the .cdx connection file.",
            )
        return await layout_service.layout_import_connection_file(params.connection_file_path)

    # export_connection_file
    if params.connection_file_path is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="connection_file_path is required for action='export_connection_file'.",
            recovery_hint="Provide the full file path for the .cdx export file.",
        )
    return await layout_service.layout_export_connection_file(params.connection_file_path)
