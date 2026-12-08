"""MCP tools for ControlDesk project and experiment lifecycle management.

Tools implemented (domain: project & experiment management):

  MAIN (always loaded):
    project_list_recent    — List recently used projects; primary discovery entry point
    project_open           — Open an existing project from the active root
    project_root_manage    — Register, activate, list, or remove project roots
    experiment_manage      — Manage experiments in the active project

  Additional operations:
    GROUP: PROJECT_MANAGEMENT
      project_manage       — Core project lifecycle operations
                             (actions: create, save, close, remove, exists, get_info, configure, list)
      project_backup_manage — Backup and restore operations
                             (actions: backup, restore)
    GROUP: EXPERIMENT_MANAGEMENT
      experiment_io_manage — Experiment I/O and copy operations
                             (actions: export, import, rename, save_as)


Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.project_service.
"""

from __future__ import annotations

from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.project import (
    ExperimentActivateInput,
    ExperimentActivateResult,
    ExperimentCreateInput,
    ExperimentCreateResult,
    ExperimentExportInput,
    ExperimentExportResult,
    ExperimentGetInfoResult,
    ExperimentImportInput,
    ExperimentImportResult,
    ExperimentIoManageAction,
    ExperimentIoManageInput,
    ExperimentListResult,
    ExperimentManageAction,
    ExperimentManageInput,
    ExperimentRemoveInput,
    ExperimentRemoveResult,
    ExperimentRenameInput,
    ExperimentRenameResult,
    ExperimentSaveAsInput,
    ExperimentSaveAsResult,
    ProjectBackupInput,
    ProjectBackupManageAction,
    ProjectBackupManageInput,
    ProjectBackupResult,
    ProjectCloseInput,
    ProjectCloseResult,
    ProjectConfigureSettingsInput,
    ProjectConfigureSettingsResult,
    ProjectCreateInput,
    ProjectCreateResult,
    ProjectExistsInput,
    ProjectExistsResult,
    ProjectGetInfoResult,
    ProjectListRecentInput,
    ProjectListRecentResult,
    ProjectListResult,
    ProjectManageAction,
    ProjectManageInput,
    ProjectOpenFromBackupInput,
    ProjectOpenFromBackupResult,
    ProjectOpenInput,
    ProjectOpenResult,
    ProjectRemoveInput,
    ProjectRemoveResult,
    ProjectRootActivateInput,
    ProjectRootActivateResult,
    ProjectRootAddInput,
    ProjectRootAddResult,
    ProjectRootListResult,
    ProjectRootManageAction,
    ProjectRootManageInput,
    ProjectRootRemoveInput,
    ProjectRootRemoveResult,
    ProjectSaveResult,
)
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import project_service
from controldesk_mcp.utils.pagination import paginate

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — project_list_recent ─────────────────────────────────────────────


@mcp.tool(
    name="controldesk_project_list_recent",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Lists the most recently modified projects across all project roots, newest first, like "
        "ControlDesk's Recent list. Use it to find a project to open with controldesk_project_open. Each "
        "entry has root_path, name, full_path, last_modified_utc and the experiment names found on disk. "
        "limit sets how many (default 10). Needs only a running ControlDesk."
    ),
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(ToolDomain.PROJECT, ToolGroup.PROJECT_MANAGEMENT),
)
async def project_list_recent(
    params: ProjectListRecentInput,
) -> ProjectListRecentResult | ErrorEnvelope:
    result = await project_service.project_list_recent(params)
    if isinstance(result, ErrorEnvelope):
        return result
    return ProjectListRecentResult(**paginate(result.model_dump(), params.offset, params.limit, "projects"))


# ── Tool 2 — project_open ─────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_project_open",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Opens a project by name from the active project root and makes it the active project. Find names"
        " with controldesk_project_list_recent. Before calling: at least one project root is registered "
        "(controldesk_project_root_manage)."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.PROJECT, ToolGroup.PROJECT_MANAGEMENT),
)
async def project_open(params: ProjectOpenInput) -> ProjectOpenResult | ErrorEnvelope:
    return await project_service.project_open(params)


# ═══════════════════════════════════════════════════════════════════════════════
# Project management tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── GROUP: PROJECT_ROOTS ──────────────────────────────────────────────────────
# ── Tool 3 — project_root_manage ─────────────────────────────────────────────


@mcp.tool(
    name="controldesk_project_root_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Registers, activates, lists or unregisters project root folders, where ControlDesk keeps "
        "projects. Actions: 'add' — register a folder (requires path); 'activate' — make a registered "
        "root active (requires path); 'list' — roots with path and project count; 'remove' — unregister a"
        " root; its files stay on disk (requires path)."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.PROJECT, ToolGroup.PROJECT_ROOTS),
)
async def project_root_manage(
    params: ProjectRootManageInput,
) -> ProjectRootAddResult | ProjectRootActivateResult | ProjectRootListResult | ProjectRootRemoveResult | ErrorEnvelope:
    if params.action == ProjectRootManageAction.add:
        if params.path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="path is required when action='add'.",
                recovery_hint="Set path to the absolute folder path to register as a project root.",
            )
        return await project_service.project_root_add(ProjectRootAddInput(path=params.path))
    if params.action == ProjectRootManageAction.activate:
        if params.path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="path is required when action='activate'.",
                recovery_hint="Set path to the absolute path of an already-registered project root.",
            )
        return await project_service.project_root_activate(ProjectRootActivateInput(path=params.path))
    if params.action == ProjectRootManageAction.list:
        result = await project_service.project_root_list()
        if isinstance(result, ErrorEnvelope):
            return result
        return ProjectRootListResult(**paginate(result.model_dump(), params.offset, params.limit, "roots"))
    # remove
    if params.path is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="path is required when action='remove'.",
            recovery_hint="Set path to the absolute path of the project root to unregister.",
        )
    return await project_service.project_root_remove(ProjectRootRemoveInput(path=params.path))


# ── GROUP: PROJECT_MANAGEMENT ─────────────────────────────────────────────────
# ── Tool 4 — project_manage ───────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_project_manage",
    tool_category=MCPToolCategory.ADD_ON,
    description=(
        "Creates, saves, closes, removes, checks and lists projects in the project roots. To open a "
        "project use controldesk_project_open; for backups, controldesk_project_backup_manage. Actions: "
        "'create' — new project in the active root (requires name); 'save' — save the active project; "
        "'close' — close the active project (optional save); 'remove' — remove a project from the active "
        "root (requires name; delete_from_disk optional); 'exists' (requires name); 'get_info' — name, "
        "path and experiment count of the active project; 'list' — projects of every root, paginated; "
        "'configure' — not supported, change project settings in ControlDesk."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.PROJECT, ToolGroup.PROJECT_MANAGEMENT),
    lazy_loading=True,
)
async def project_manage(
    params: ProjectManageInput,
) -> (
    ProjectCreateResult
    | ProjectSaveResult
    | ProjectCloseResult
    | ProjectRemoveResult
    | ProjectExistsResult
    | ProjectGetInfoResult
    | ProjectConfigureSettingsResult
    | ProjectListResult
    | ErrorEnvelope
):
    if params.action == ProjectManageAction.create:
        if params.name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="name is required when action='create'.",
                recovery_hint="Set name to the desired project name.",
            )
        return await project_service.project_create(ProjectCreateInput(name=params.name))
    if params.action == ProjectManageAction.save:
        return await project_service.project_save()
    if params.action == ProjectManageAction.close:
        return await project_service.project_close(ProjectCloseInput(save=params.save))
    if params.action == ProjectManageAction.remove:
        if params.name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="name is required when action='remove'.",
                recovery_hint="Set name to the name of the project to remove.",
            )
        return await project_service.project_remove(
            ProjectRemoveInput(name=params.name, delete_from_disk=params.delete_from_disk)
        )
    if params.action == ProjectManageAction.exists:
        if params.name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="name is required when action='exists'.",
                recovery_hint="Set name to the project name to check.",
            )
        return await project_service.project_exists(ProjectExistsInput(name=params.name))
    if params.action == ProjectManageAction.get_info:
        return await project_service.project_get_info()
    if params.action == ProjectManageAction.configure:
        return await project_service.project_configure_settings(
            ProjectConfigureSettingsInput(
                auto_save=params.auto_save,
                open_last_experiment_on_startup=params.open_last_experiment_on_startup,
            )
        )
    # list
    result = await project_service.project_list()
    if isinstance(result, ErrorEnvelope):
        return result
    return ProjectListResult(**paginate(result.model_dump(), params.offset, params.limit, "projects"))


# ── Tool 5 — project_backup_manage ───────────────────────────────────────────


@mcp.tool(
    name="controldesk_project_backup_manage",
    tool_category=MCPToolCategory.ADD_ON,
    description=(
        "Backs up the active project to a zip archive or restores a project from one. Actions: 'backup' "
        "(requires backup_path); 'restore' — restore and open the project in the active root without "
        "autosaving the current project (requires backup_path; project_name optional; overwrite must be "
        "false). Save the current project first with controldesk_project_manage if needed."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.PROJECT, ToolGroup.PROJECT_MANAGEMENT),
    lazy_loading=True,
)
async def project_backup_manage(
    params: ProjectBackupManageInput,
) -> ProjectBackupResult | ProjectOpenFromBackupResult | ErrorEnvelope:
    if params.action == ProjectBackupManageAction.backup:
        if params.backup_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="backup_path is required when action='backup'.",
                recovery_hint="Set backup_path to the absolute destination path for the zip archive.",
            )
        return await project_service.project_backup(ProjectBackupInput(backup_path=params.backup_path))
    # restore
    if params.backup_path is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="backup_path is required when action='restore'.",
            recovery_hint="Set backup_path to the absolute path of the backup zip archive.",
        )
    return await project_service.project_open_from_backup(
        ProjectOpenFromBackupInput(
            backup_path=params.backup_path,
            project_name=params.project_name,
            overwrite=params.overwrite,
        )
    )


# ── GROUP: EXPERIMENT_MANAGEMENT ─────────────────────────────────────────────
# ── Tool 6 — experiment_manage ────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_project_experiment_manage",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Creates, activates, lists, removes or describes experiments in the active project. For export, "
        "import, rename and save-as, use controldesk_project_experiment_io_manage. Actions: 'create' — "
        "create and activate a new experiment without autosaving the previous one (requires name; "
        "activate must be true); 'activate' (requires name); 'list' — paginated; 'remove' (requires name;"
        " delete_from_disk optional); 'get_info' — name and platform count of the active experiment."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.PROJECT, ToolGroup.EXPERIMENT_MANAGEMENT),
)
async def experiment_manage(
    params: ExperimentManageInput,
) -> (
    ExperimentCreateResult
    | ExperimentActivateResult
    | ExperimentListResult
    | ExperimentRemoveResult
    | ExperimentGetInfoResult
    | ErrorEnvelope
):
    if params.action == ExperimentManageAction.create:
        if params.name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="name is required when action='create'.",
                recovery_hint="Set name to the desired experiment name.",
            )
        if not params.activate:
            return ErrorEnvelope(
                error_code="EXPERIMENT_INACTIVE_CREATION_UNSUPPORTED",
                category="INPUT_VALIDATION",
                message="ControlDesk always activates a newly created experiment.",
                recovery_hint="Set activate=True. The previous experiment will not be automatically saved.",
            )
        return await project_service.experiment_create(
            ExperimentCreateInput(name=params.name, activate=params.activate)
        )
    if params.action == ExperimentManageAction.activate:
        if params.name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="name is required when action='activate'.",
                recovery_hint="Set name to the experiment name to activate.",
            )
        return await project_service.experiment_activate(ExperimentActivateInput(name=params.name))
    if params.action == ExperimentManageAction.list:
        result = await project_service.experiment_list()
        if isinstance(result, ErrorEnvelope):
            return result
        return ExperimentListResult(**paginate(result.model_dump(), params.offset, params.limit, "experiments"))
    if params.action == ExperimentManageAction.remove:
        if params.name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="name is required when action='remove'.",
                recovery_hint="Set name to the experiment name to remove.",
            )
        return await project_service.experiment_remove(
            ExperimentRemoveInput(name=params.name, delete_from_disk=params.delete_from_disk)
        )
    # get_info
    return await project_service.experiment_get_info()


# ── Tool 7 — experiment_io_manage ────────────────────────────────────────────


@mcp.tool(
    name="controldesk_project_experiment_io_manage",
    tool_category=MCPToolCategory.ADD_ON,
    description=(
        "Exports, imports, renames or copies the active experiment. To create, activate, list or remove "
        "experiments, use controldesk_project_experiment_manage. Actions: 'export' — write a .DSA archive"
        " (requires export_path); 'import' — add a .DSA archive to the active project (requires "
        "import_path; new_experiment_name optional); 'rename' (requires new_name); 'save_as' — save a "
        "copy under a new name (requires new_name)."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.PROJECT, ToolGroup.EXPERIMENT_MANAGEMENT),
    lazy_loading=True,
)
async def experiment_io_manage(
    params: ExperimentIoManageInput,
) -> ExperimentExportResult | ExperimentImportResult | ExperimentRenameResult | ExperimentSaveAsResult | ErrorEnvelope:
    if params.action == ExperimentIoManageAction.export:
        if params.export_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="export_path is required when action='export'.",
                recovery_hint="Set export_path to the absolute destination path for the .DSA file.",
            )
        return await project_service.experiment_export(ExperimentExportInput(export_path=params.export_path))
    if params.action == ExperimentIoManageAction.import_:
        if params.import_path is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="import_path is required when action='import'.",
                recovery_hint="Set import_path to the absolute path of the .DSA archive to import.",
            )
        return await project_service.experiment_import(
            ExperimentImportInput(
                import_path=params.import_path,
                new_experiment_name=params.new_experiment_name,
            )
        )
    if params.action == ExperimentIoManageAction.rename:
        if params.new_name is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="new_name is required when action='rename'.",
                recovery_hint="Set new_name to the desired new experiment name.",
            )
        return await project_service.experiment_rename(ExperimentRenameInput(new_name=params.new_name))
    # save_as
    if params.new_name is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="new_name is required when action='save_as'.",
            recovery_hint="Set new_name to the name for the new experiment copy.",
        )
    return await project_service.experiment_save_as(ExperimentSaveAsInput(new_name=params.new_name))
