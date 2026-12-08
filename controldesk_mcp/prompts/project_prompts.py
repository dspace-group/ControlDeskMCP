"""MCP prompts for ControlDesk project and experiment management workflows.

Prompts registered:
  manage_project_workflow — create or open a project, add platforms, create experiments
  export_experiment       — export an experiment to a .DSA archive for sharing or backup
  manage_project_roots    — register, activate, list, and remove project root folders
  manage_experiments      — full experiment lifecycle: create, rename, import, save-as, remove

All 25 project-domain tools are covered across these prompts:
  Project management: project_create, controldesk_project_open, project_save, project_close,
                      project_remove, project_get_info, project_exists,
                      project_backup, project_open_from_backup, project_configure_settings,
                      project_list, controldesk_project_list_recent
  Project roots:      project_root_add, project_root_activate, project_root_list,
                      project_root_remove
  Experiments:        experiment_create, experiment_activate, experiment_list,
                      experiment_get_info, experiment_export, experiment_import,
                      experiment_rename, experiment_save_as, experiment_remove

Layer: MCP Prompt adapter — pure Python; no COM or service calls.
"""

from __future__ import annotations

from controldesk_mcp.prompts._templates import load_workflow_template
from controldesk_mcp.server.app import mcp

_PROJECT_WORKFLOW = load_workflow_template("manage_project_workflow")
_EXPERIMENT_WORKFLOW = load_workflow_template("manage_experiments")

# ── Prompt — Manage Project Workflow ──────────────────────────────────────────


@mcp.prompt(
    name="manage_project_workflow",
    description=(
        "Step-by-step guide for creating or opening a ControlDesk project, "
        "adding a platform, and setting up an experiment. "
        "Accepts optional project path to distinguish new vs. existing projects."
    ),
)
def manage_project_workflow(
    project_path: str = "",
    project_name: str = "",
    platform_name: str = "",
) -> list[dict]:
    """Generate a project management workflow prompt."""
    name_arg = f", name='{project_name}'" if project_name else ""
    platform_arg = f", platform_name='{platform_name}'" if platform_name else ""

    open_or_create = (
        f"Call `controldesk_project_open` with name set to the project's name from '{project_path}' "
        f"to open the existing project."
        if project_path
        else f"Call `controldesk_project_manage` with action='create'{name_arg} to create a new project."
    )

    return [
        {
            "role": "user",
            "content": _PROJECT_WORKFLOW.substitute(
                project_path=project_path or "(create new)",
                project_name=project_name or "(required if creating new)",
                platform_name=platform_name or "(add manually if needed)",
                name_arg=name_arg,
                platform_arg=platform_arg,
                open_or_create=open_or_create,
            ),
        }
    ]


# ── Prompt — Export Experiment ────────────────────────────────────────────────


@mcp.prompt(
    name="export_experiment",
    description=(
        "Guided workflow for exporting a ControlDesk experiment to a .DSA archive: "
        "select the experiment, export it, and verify the output file. "
        "Accepts optional experiment name and output path."
    ),
)
def export_experiment(
    experiment_name: str = "",
    output_path: str = "",
) -> list[dict]:
    """Generate an experiment export workflow prompt."""
    exp_arg = f", name='{experiment_name}'" if experiment_name else ""
    path_arg = f", export_path='{output_path}'" if output_path else ", export_path set to the chosen .DSA path"

    return [
        {
            "role": "user",
            "content": (
                f"Export a ControlDesk experiment to a file.\n\n"
                f"**Parameters:**\n"
                f"- Experiment name: {experiment_name or '(use active experiment)'}\n"
                f"- Output path: {output_path or '(ask for an absolute .DSA destination)'}\n\n"
                f"**Steps — execute in order:**\n\n"
                f"1. Call `controldesk_project_experiment_manage` with action='list' to see available experiments.\n"
                "2. If a specific experiment was named: call `controldesk_project_experiment_manage` with "
                "action='activate'"
                f"{exp_arg} to make it active.\n"
                "3. Call `controldesk_project_experiment_manage` with action='get_info' to confirm the correct "
                "experiment is active "
                f"   and note its name and path.\n"
                f"4. Call `controldesk_project_experiment_io_manage` with action='export'{path_arg} to export the "
                "experiment archive.\n"
                f"5. Confirm the output file exists and report: experiment name, "
                f"   archive path, and file size."
            ),
        }
    ]


# ── Prompt — Manage Project Roots ─────────────────────────────────────────────


@mcp.prompt(
    name="manage_project_roots",
    description=(
        "Guided workflow for managing ControlDesk project root folders: "
        "register new root folders, set the active root, list all roots, "
        "and remove roots that are no longer needed. "
        "Project roots are file-system folders that ControlDesk searches for projects."
    ),
)
def manage_project_roots(
    root_path: str = "",
) -> list[dict]:
    """Generate a project root management workflow prompt."""
    path_arg = f", path='{root_path}'" if root_path else ""

    return [
        {
            "role": "user",
            "content": (
                f"Manage ControlDesk project root folders.\n\n"
                f"**Parameters:**\n"
                f"- Root path: {root_path or '(not specified)'}\n\n"
                f"**Steps — execute in order:**\n\n"
                "1. Call `controldesk_project_root_manage` with action='list' to see all currently registered root "
                "folders "
                f"   and which one is active.\n"
                f"2. To add a new root: call `controldesk_project_root_manage` with action='add'{path_arg} with the "
                f"   folder path. The folder will become visible in the ControlDesk project "
                f"   tree.\n"
                f"3. To set a root as active: call `controldesk_project_root_manage` with action='activate'{path_arg}. "
                "   The active root is where `controldesk_project_manage` with action='create' will create new "
                "projects.\n"
                "4. After activating a root, call `controldesk_project_root_manage` with action='list' again to "
                "confirm the "
                f"   active root changed correctly.\n"
                f"5. To remove a root that is no longer needed: call "
                f"   `controldesk_project_root_manage` with action='remove'{path_arg}. This does not delete the "
                "folder or "
                f"   its projects — only the registration is removed.\n"
                f"6. Report: registered roots, active root, and projects visible in each."
            ),
        }
    ]


# ── Prompt — Manage Experiments ───────────────────────────────────────────────


@mcp.prompt(
    name="manage_experiments",
    description=(
        "Guided workflow for the full experiment lifecycle in a ControlDesk project: "
        "create, rename, clone (save-as), import, and remove experiments. "
        "Use this when the project is already open and you need to manage its experiments."
    ),
)
def manage_experiments(
    experiment_name: str = "",
) -> list[dict]:
    """Generate an experiment lifecycle management workflow prompt."""
    exp_arg = f", name='{experiment_name}'" if experiment_name else ""

    return [
        {
            "role": "user",
            "content": _EXPERIMENT_WORKFLOW.substitute(
                experiment_name=experiment_name or "(not specified)",
                exp_arg=exp_arg,
            ),
        }
    ]
