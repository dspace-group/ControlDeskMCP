"""MCP prompts for ControlDesk instrument management workflows.

Prompts registered:
  manage_instrument_workflow — list, add, configure, connect signals, and arrange instruments

All instrument-domain tools are covered:
    controldesk_instrument_list, controldesk_instrument_manage, controldesk_instrument_signal_manage

Layer: MCP Prompt adapter — pure Python; no COM or service calls.
"""

from __future__ import annotations

from controldesk_mcp.prompts._templates import load_workflow_template
from controldesk_mcp.server.app import mcp

_WORKFLOW = load_workflow_template("manage_instrument_workflow")

# ── Prompt — Manage Instrument Workflow ───────────────────────────────────────


@mcp.prompt(
    name="manage_instrument_workflow",
    description=(
        "Guided workflow for managing instruments on a ControlDesk layout: "
        "enumerate instruments and types, add, configure, move, arrange, "
        "and connect/disconnect signals. "
        "Accepts optional layout and instrument name parameters."
    ),
)
def manage_instrument_workflow(
    layout_name: str = "",
    instrument_name: str = "",
) -> list[dict]:
    """Generate an instrument management workflow prompt."""
    layout_hint = (
        f"Ensure layout '{layout_name}' is active first."
        if layout_name
        else "Ensure a layout is active first (use controldesk_layout_manage with action='activate')."
    )
    instr_arg = f"instrument_name='{instrument_name}'" if instrument_name else "instrument_name='<your_instrument>'"

    return [
        {
            "role": "user",
            "content": _WORKFLOW.substitute(
                layout_name=layout_name or "(not specified)",
                instrument_name=instrument_name or "(not specified — list all first)",
                layout_hint=layout_hint,
                instr_arg=instr_arg,
            ),
        }
    ]
