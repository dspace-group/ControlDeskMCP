"""COM wrappers for ControlDesk project and experiment management interfaces.

All functions must be called on the STA thread via com_bridge.dispatch().

COM entry points:
  - app.ProjectRoots               (IXaProjectRoots)
  - app.ActiveProjectRoot          (IXaProjectRoot)
  - app.ActiveProject              (IXaActiveProject)
  - app.ActiveExperiment           (IXaActiveExperiment)
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from controldesk_mcp.com_bridge.dispatch_utils import prepare_dispatch_method
from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeOperationError, BridgePreconditionError
from controldesk_mcp.utils.logger import get_logger

_log = get_logger(__name__)
_T = TypeVar("_T")


def _read_com_value(read: Callable[[], _T], interface: str, method: str) -> _T:
    try:
        return read()
    except Exception as exc:
        raise map_com_error(exc, interface=interface, method=method) from exc


# ── Precondition guards ───────────────────────────────────────────────────────


def _require_active_project(app: Any) -> Any:
    """Return app.ActiveProject or raise BridgePreconditionError."""
    try:
        project = app.ActiveProject
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="ActiveProject") from exc
    if project is None:
        raise BridgePreconditionError(
            "No active project open. Call controldesk_project_open or controldesk_project_manage with "
            "action='create' first.",
            error_code="BRIDGE_NO_PROJECT",
            recovery_hint="Open or create a project before calling project tools.",
        )
    return project


def _require_active_root(app: Any) -> Any:
    """Return app.ActiveProjectRoot or raise BridgePreconditionError."""
    try:
        root = app.ActiveProjectRoot
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="ActiveProjectRoot") from exc
    if root is None:
        raise BridgePreconditionError(
            "No active project root. Call controldesk_project_root_manage with action='add' and "
            "controldesk_project_root_manage with action='activate' first.",
            error_code="BRIDGE_NO_ROOT",
            recovery_hint="Add and activate a project root before calling project tools.",
        )
    return root


def _require_active_experiment(app: Any) -> Any:
    """Return app.ActiveExperiment or raise BridgePreconditionError."""
    try:
        exp = app.ActiveExperiment
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="ActiveExperiment") from exc
    if exp is None:
        raise BridgePreconditionError(
            "No active experiment open. Call controldesk_project_experiment_manage with action='activate' or "
            "controldesk_project_experiment_manage with action='create' first.",
            error_code="BRIDGE_NO_EXPERIMENT",
            recovery_hint="Activate or create an experiment before calling experiment tools.",
        )
    return exp


# ── project_root_add ──────────────────────────────────────────────────────────


def project_root_add(app: Any, path: str) -> dict[str, Any]:
    """Register *path* as a project root folder.

    If the path is already registered, the existing root is returned without
    raising an error (idempotent per ControlDesk COM behaviour).
    """
    try:
        app.ProjectRoots.Add(path)
        return {"path": path, "added": True}
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProjectRoots", method="Add") from exc


# ── project_root_activate ─────────────────────────────────────────────────────


def project_root_activate(app: Any, path: str) -> dict[str, Any]:
    """Activate the project root identified by *path*."""
    try:
        root = app.ProjectRoots.Item(path)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Project root '{path}' is not registered. Call controldesk_project_root_manage with action='add' first.",
            error_code="BRIDGE_ROOT_NOT_FOUND",
            recovery_hint="Register the root with controldesk_project_root_manage with action='add' before "
            "activating it.",
        ) from exc
    try:
        prepare_dispatch_method(root, "Activate")
        root.Activate()
        return {"activated": True, "path": path}
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProjectRoot", method="Activate") from exc


# ── project_root_list ─────────────────────────────────────────────────────────


def get_active_project_root_path(app: Any) -> str | None:
    """Read the active root from ControlDesk, or None if no root is active."""
    root = _read_com_value(lambda: app.ActiveProjectRoot, "IXaApplication", "ActiveProjectRoot")
    if root is None:
        return None
    return _read_com_value(lambda: str(root.PathName), "IXaProjectRoot", "PathName")


def project_root_list(app: Any) -> list[dict[str, Any]]:
    """Return a snapshot of all registered project roots."""
    try:
        roots_col = app.ProjectRoots
        count = int(roots_col.Count)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProjectRoots", method="Count") from exc

    result: list[dict[str, Any]] = []
    for i in range(0, count):
        try:
            root = roots_col.Item(i)
            entry: dict[str, Any] = {"path": str(root.PathName)}
        except Exception as exc:
            raise map_com_error(exc, interface="IXaProjectRoot", method="PathName") from exc
        try:
            entry["project_count"] = int(root.Projects.Count)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaProjects", method="Count") from exc
        result.append(entry)
    return result


# ── project_root_remove ───────────────────────────────────────────────────────


def project_root_remove(app: Any, path: str) -> dict[str, Any]:
    """Unregister the project root at *path* from ControlDesk."""
    try:
        root = app.ProjectRoots.Item(path)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Project root '{path}' not found.",
            error_code="BRIDGE_ROOT_NOT_FOUND",
            recovery_hint="Use controldesk_project_root_manage with action='list' to enumerate registered roots.",
        ) from exc
    try:
        prepare_dispatch_method(root, "Remove")
        root.Remove()
        return {"removed": True, "path": path}
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProjectRoot", method="Remove") from exc


# ── project_create ────────────────────────────────────────────────────────────


def project_create(app: Any, name: str) -> dict[str, Any]:
    """Create a new project under the active project root."""
    _require_active_root(app)
    try:
        project = app.ActiveProjectRoot.Projects.Add(name)
        # The project already exists here, so a failed path read must not hide the creation.
        path: str | None = None
        try:
            path = str(project.DirectoryName)
        except Exception:  # noqa: BLE001
            _log.warning("Project created, but IXaProject.DirectoryName could not be read.")
        return {"name": name, "path": path, "created": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProjects", method="Add") from exc


# ── project_open ──────────────────────────────────────────────────────────────


def project_open(app: Any, name: str) -> dict[str, Any]:
    """Open the named project from the active project root."""
    _require_active_root(app)
    try:
        project = app.ActiveProjectRoot.Projects.Item(name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Project '{name}' not found in the active root.",
            error_code="BRIDGE_PROJECT_NOT_FOUND",
            recovery_hint="Use controldesk_project_root_manage with action='list' or controldesk_project_manage "
            "with action='exists' to verify the "
            "project name.",
        ) from exc
    try:
        prepare_dispatch_method(project, "Open")
        active_project = project.Open(False)
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProject", method="Open") from exc
    try:
        exp_count = int(active_project.Experiments.Count)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiments", method="Count") from exc
    return {"name": name, "open": True, "experiment_count": exp_count}


# ── project_save ──────────────────────────────────────────────────────────────


def project_save(app: Any) -> dict[str, Any]:
    """Save all changes in the active project."""
    project = _require_active_project(app)
    try:
        prepare_dispatch_method(project, "Save")
        project.Save()
        return {"saved": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaActiveProject", method="Save") from exc


# ── project_close ─────────────────────────────────────────────────────────────


def project_close(app: Any, save: bool) -> dict[str, Any]:
    """Close the active project, optionally saving it first."""
    _require_active_project(app)
    try:
        app.ActiveProject.Close(save)
        return {"closed": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProject", method="Close") from exc


# ── project_remove ────────────────────────────────────────────────────────────


def project_remove(app: Any, name: str, delete_from_disk: bool) -> dict[str, Any]:
    """Remove the named project from the active root."""
    _require_active_root(app)
    try:
        project = app.ActiveProjectRoot.Projects.Item(name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Project '{name}' not found in the active root.",
            error_code="BRIDGE_PROJECT_NOT_FOUND",
            recovery_hint="Use controldesk_project_manage with action='exists' to verify the project name.",
        ) from exc
    try:
        project.Remove(delete_from_disk)
        return {"removed": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProject", method="Remove") from exc


# ── project_backup ────────────────────────────────────────────────────────────


def project_backup(app: Any, backup_path: str) -> dict[str, Any]:
    """Create a backup zip archive of the active project."""
    _require_active_project(app)
    try:
        app.ActiveProject.Backup(backup_path)
        return {"backup_path": backup_path, "success": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProject", method="Backup") from exc


# ── project_open_from_backup ──────────────────────────────────────────────────


def project_open_from_backup(app: Any, backup_path: str, project_name: str, overwrite: bool) -> dict[str, Any]:
    """Restore a project from a backup archive and open it."""
    if overwrite:
        raise BridgePreconditionError(
            "Overwriting a project during backup restore is not supported by the documented COM API.",
            error_code="PROJECT_OVERWRITE_UNSUPPORTED",
            recovery_hint="Set overwrite=False and choose a new project name.",
        )
    root = _require_active_root(app)
    try:
        project = root.Projects.OpenFromBackup(backup_path, project_name, False)
    except BridgeOperationError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProjects", method="OpenFromBackup") from exc
    try:
        return {"name": str(project.Name), "restored": True}
    except Exception as exc:
        raise map_com_error(exc, interface="IXaActiveProject", method="Name") from exc


# ── project_exists ────────────────────────────────────────────────────────────


def project_exists(app: Any, name: str) -> dict[str, Any]:
    """Check whether *name* exists in the active project root."""
    _require_active_root(app)
    try:
        exists = bool(app.ActiveProjectRoot.Projects.Contains(name))
        return {"name": name, "exists": exists}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProjects", method="Contains") from exc


# ── project_get_info ──────────────────────────────────────────────────────────


def project_get_info(app: Any) -> dict[str, Any]:
    """Return metadata about the active project."""
    project = _require_active_project(app)
    return {
        "name": _read_com_value(lambda: str(project.Name), "IXaProject", "Name"),
        "path": _read_com_value(lambda: str(project.DirectoryName), "IXaProject", "DirectoryName"),
        "is_modified": _read_com_value(lambda: bool(project.IsModified), "IXaProject", "IsModified"),
        "experiment_count": _read_com_value(lambda: int(project.Experiments.Count), "IXaExperiments", "Count"),
    }


# ── experiment_create ─────────────────────────────────────────────────────────


def experiment_create(app: Any, name: str, activate: bool) -> dict[str, Any]:
    """Create a new experiment in the active project."""
    if not activate:
        raise BridgePreconditionError(
            "ControlDesk always activates a newly created experiment.",
            error_code="EXPERIMENT_INACTIVE_CREATION_UNSUPPORTED",
            recovery_hint="Set activate=True. The previous experiment will not be automatically saved.",
        )
    _require_active_project(app)
    try:
        app.ActiveProject.Experiments.Add(name, False)
        return {"name": name, "created": True, "is_active": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiments", method="Add") from exc


# ── experiment_activate ───────────────────────────────────────────────────────


def experiment_activate(app: Any, name: str) -> dict[str, Any]:
    """Activate the named experiment in the active project."""
    _require_active_project(app)
    try:
        exp = app.ActiveProject.Experiments.Item(name)
    except Exception as exc:
        raise BridgePreconditionError(
            f"Experiment '{name}' not found in the active project.",
            error_code="BRIDGE_EXPERIMENT_NOT_FOUND",
            recovery_hint="Use controldesk_project_experiment_manage with action='list' to enumerate available "
            "experiments.",
        ) from exc
    try:
        prepare_dispatch_method(exp, "Activate")
        exp.Activate(False)
        return {"activated": True, "name": name}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiment", method="Activate") from exc


# ── experiment_list ───────────────────────────────────────────────────────────


def experiment_list(app: Any) -> list[dict[str, Any]]:
    """Return a snapshot of all experiments in the active project."""
    _require_active_project(app)
    try:
        exps = app.ActiveProject.Experiments
        count = int(exps.Count)
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiments", method="Count") from exc

    result: list[dict[str, Any]] = []
    for i in range(0, count):
        try:
            exp = exps.Item(i)
            entry: dict[str, Any] = {"name": str(exp.Name)}
            result.append(entry)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaExperiment", method="Name") from exc
    return result


# ── experiment_remove ─────────────────────────────────────────────────────────


def experiment_remove(app: Any, name: str, delete_from_disk: bool) -> dict[str, Any]:
    """Remove the named experiment from the active project.

    ``Remove`` lives on ``IXaExperiment`` (singular), not on the collection.
    Retrieve the experiment via ``Experiments.Item(name)`` first.

    ControlDesk raises ``COMException`` (E_FAIL) when the caller attempts to
    remove the currently active experiment.  We detect this upfront and raise
    a ``BridgePreconditionError`` so the LLM receives a clear, actionable
    message instead of a generic BRIDGE_OPERATION_FAILED.
    """
    _require_active_project(app)
    try:
        exp = app.ActiveProject.Experiments.Item(name)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiments", method="Item") from exc
    try:
        active = exp.Active
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiment", method="Active") from exc
    if not isinstance(active, (bool, int)) or active not in (0, 1, -1):
        raise BridgePreconditionError(
            f"Cannot remove experiment '{name}' because its active state is unknown.",
            error_code="EXPERIMENT_STATE_UNKNOWN",
            recovery_hint="Resolve the experiment active-state query before retrying removal.",
        )
    if active:
        raise BridgePreconditionError(
            f"Cannot remove experiment '{name}' because it is currently active. "
            "Activate a different experiment first, then retry."
        )
    try:
        exp.Remove(delete_from_disk)
        return {"removed": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiment", method="Remove") from exc


# ── experiment_get_info ───────────────────────────────────────────────────────


def experiment_get_info(app: Any) -> dict[str, Any]:
    """Return metadata about the active experiment."""
    exp = _require_active_experiment(app)
    return {
        "name": _read_com_value(lambda: str(exp.Name), "IXaExperiment", "Name"),
        "platform_count": _read_com_value(lambda: int(exp.Platforms.Count), "IXaPlatforms", "Count"),
    }


# ── experiment_export ─────────────────────────────────────────────────────────


def experiment_export(app: Any, export_path: str) -> dict[str, Any]:
    """Export the active experiment to a .DSA archive file."""
    exp = _require_active_experiment(app)
    try:
        exp.Export(export_path)
        return {"export_path": export_path, "success": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiment", method="Export") from exc


# ── experiment_import ─────────────────────────────────────────────────────────


def experiment_import(app: Any, import_path: str, new_experiment_name: str) -> dict[str, Any]:
    """Import a .DSA experiment archive into the active project.

    ``IXaExperiments.Import`` requires three positional arguments:
    ``ArchiveFullPath``, ``NewExperimentName``, and (optional) ``AutoSaveActiveExperiment``.
    """
    _require_active_project(app)
    try:
        exp = app.ActiveProject.Experiments.Import(import_path, new_experiment_name, False)
        # The import already happened here, so a failed name read must not hide it.
        name: str | None = None
        try:
            name = str(exp.Name)
        except Exception:  # noqa: BLE001
            _log.warning("Experiment imported, but IXaExperiment.Name could not be read.")
        return {"name": name, "imported": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiments", method="Import") from exc


# ── experiment_rename ─────────────────────────────────────────────────────────


def experiment_rename(app: Any, new_name: str) -> dict[str, Any]:
    """Rename the active experiment."""
    exp = _require_active_experiment(app)
    try:
        exp.Rename(new_name)
        return {"new_name": new_name, "renamed": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiment", method="Rename") from exc


# ── experiment_save_as ────────────────────────────────────────────────────────


def experiment_save_as(app: Any, new_name: str) -> dict[str, Any]:
    """Save the active experiment as a new copy with a different name."""
    exp = _require_active_experiment(app)
    try:
        exp.SaveAs(new_name)
        return {"new_name": new_name, "saved": True}
    except BridgePreconditionError:
        raise
    except Exception as exc:
        raise map_com_error(exc, interface="IXaExperiment", method="SaveAs") from exc


# ── project_configure_settings ────────────────────────────────────────────────


def project_configure_settings(
    app: Any,
    auto_save: bool | None,
    open_last_experiment_on_startup: bool | None,
) -> dict[str, Any]:
    """Reject settings without a verified project automation contract."""
    raise BridgePreconditionError(
        "Project general settings are not exposed by the verified COM interface.",
        error_code="PROJECT_SETTINGS_UNSUPPORTED",
        recovery_hint="Configure these settings manually in ControlDesk.",
    )


# ── project_list ──────────────────────────────────────────────────────────────


def project_list(app: Any) -> list[dict[str, Any]]:
    """Return all projects across every registered project root.

    Enumerates ``app.ProjectRoots`` and, for each root, enumerates
    ``root.Projects``.  No active-root precondition — safe to call immediately
    after ControlDesk starts.

    Each entry contains:
      ``root_path`` — ``IXaProjectRoot.PathName``
      ``name``      — ``IXaProject.Name``
      ``full_path`` — ``IXaProject.FullPath`` (CDP file path)
    """
    try:
        roots_col = app.ProjectRoots
        roots_count = int(roots_col.Count)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaProjectRoots", method="Count") from exc

    result: list[dict[str, Any]] = []
    for i in range(0, roots_count):
        try:
            root = roots_col.Item(i)
            root_path = str(root.PathName)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaProjectRoot", method="PathName") from exc
        try:
            projects_col = root.Projects
            project_count = int(projects_col.Count)
        except Exception as exc:
            raise map_com_error(exc, interface="IXaProjects", method="Count") from exc
        for j in range(0, project_count):
            try:
                project = projects_col.Item(j)
                entry: dict[str, Any] = {
                    "root_path": root_path,
                    "name": str(project.Name),
                }
            except Exception as exc:
                raise map_com_error(exc, interface="IXaProject", method="Name") from exc
            entry["full_path"] = _read_com_value(lambda: str(project.FullPath), "IXaProject", "FullPath")
            result.append(entry)
    return result
