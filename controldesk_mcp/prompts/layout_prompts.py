"""MCP prompts for ControlDesk layout management workflows.

Prompts registered:
  manage_layout_workflow — list, create/open, configure, and export/import layouts

All layout-domain tools are covered:
  controldesk_layout_list, controldesk_layout_manage, controldesk_layout_io_manage

Layer: MCP Prompt adapter — pure Python; no COM or service calls.
"""

from __future__ import annotations

from controldesk_mcp.prompts._templates import load_workflow_template
from controldesk_mcp.server.app import mcp

_WORKFLOW = load_workflow_template("manage_layout_workflow")

# ── Prompt — Manage Layout Workflow ───────────────────────────────────────────


@mcp.prompt(
    name="manage_layout_workflow",
    description=(
        "Guided workflow for managing ControlDesk layouts: "
        "enumerate layouts, create, open, configure, save, close, activate, "
        "and perform I/O operations (export/import layouts and connection files). "
        "Accepts an optional layout name to target a specific layout."
    ),
)
def manage_layout_workflow(
    layout_name: str = "",
) -> list[dict]:
    """Generate a layout management workflow prompt."""
    name_arg = f"name='{layout_name}'" if layout_name else "name='<your_layout>'"

    return [
        {
            "role": "user",
            "content": _WORKFLOW.substitute(
                layout_name=layout_name or "(not specified — list all first)",
                name_arg=name_arg,
            ),
        }
    ]
