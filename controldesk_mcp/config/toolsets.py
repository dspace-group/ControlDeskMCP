"""Toolsets: which tools the server lists, grouped by ControlDesk licence.

ControlDesk is sold as a Main version plus separately licensed modules. Tools
for a module the user has not licensed can only fail, and every listed tool
costs model context, so the server lists only the toolsets the user enables
with ``CONTROLDESK_TOOLSETS`` (default: ``core``).

| Toolset       | Licence                 | Tool domains                         |
| ------------- | ----------------------- | ------------------------------------ |
| core          | ControlDesk Main version| application, project, platform, ...  |
| ecu           | ECU Interface Module    | calibration                          |
| bus           | Bus Navigator           | bus_logging, bus_monitor, bus_replay |
| diagnostics   | ECU Diagnostics Module  | ecu_diagnostics                      |

The mapping is inferred from the tool code and still has to be checked
against the licensed ControlDesk documentation (open point O9).
"""

from __future__ import annotations

from typing import Any

from controldesk_mcp.models.tooldecorator.metainfo import ToolDomain

CORE = "core"
ALL = "all"
SETTING_NAME = "CONTROLDESK_TOOLSETS"

TOOLSET_DOMAINS: dict[str, frozenset[str]] = {
    CORE: frozenset(
        domain.value
        for domain in (
            ToolDomain.APPLICATION,
            ToolDomain.PROJECT,
            ToolDomain.PLATFORM,
            ToolDomain.VARIABLE,
            ToolDomain.MEASUREMENT,
            ToolDomain.RECORDER,
            ToolDomain.LAYOUT,
            ToolDomain.INSTRUMENT,
            ToolDomain.TOOL_WINDOW,
        )
    ),
    "ecu": frozenset({ToolDomain.CALIBRATION.value}),
    "bus": frozenset({ToolDomain.BUS_LOGGING.value, ToolDomain.BUS_MONITOR.value, ToolDomain.BUS_REPLAY.value}),
    "diagnostics": frozenset({ToolDomain.ECU_DIAGNOSTICS.value}),
}

TOOLSET_LICENCES: dict[str, str] = {
    CORE: "ControlDesk Main version",
    "ecu": "ECU Interface Module",
    "bus": "Bus Navigator",
    "diagnostics": "ECU Diagnostics Module",
}

ALL_TOOLSETS = frozenset(TOOLSET_DOMAINS)

_TOOLSET_OF_DOMAIN = {domain: name for name, domains in TOOLSET_DOMAINS.items() for domain in domains}

# Prompts that walk through a module's tools, listed only with that toolset.
# Every other prompt is core. tests/unit/test_prompts/test_prompt_toolsets.py
# checks that each prompt names only core tools and tools of its toolset.
PROMPT_TOOLSETS: dict[str, str] = {
    "configure_bus_logging": "bus",
    "run_bus_monitor": "bus",
    "replay_bus_data": "bus",
    "manage_bus_filters": "bus",
    "run_calibration_workflow": "ecu",
    "proposed_calibration_flow": "ecu",
    "manage_calibration_data_sets": "ecu",
    "ecu_diagnostics_setup_workflow": "diagnostics",
    "ecu_diagnostics_link_configuration": "diagnostics",
}


def parse_toolsets(value: str) -> frozenset[str]:
    """Parse a comma-separated toolset list, e.g. ``"core,bus"`` or ``"all"``.

    ``core`` is always included: without it there is no way to connect to
    ControlDesk. Raises ValueError for an unknown name.
    """
    names = {part.strip().lower() for part in value.split(",") if part.strip()}
    if ALL in names:
        return ALL_TOOLSETS
    unknown = sorted(names - ALL_TOOLSETS)
    if unknown:
        valid = ", ".join([*sorted(ALL_TOOLSETS), ALL])
        msg = f"Unknown toolset {', '.join(repr(n) for n in unknown)} in {SETTING_NAME}. Valid names: {valid}."
        raise ValueError(msg)
    return frozenset(names | {CORE})


def format_toolsets(toolsets: frozenset[str]) -> str:
    """Return *toolsets* as the canonical comma-separated setting value."""
    return ",".join(name for name in TOOLSET_DOMAINS if name in toolsets)


def toolset_of(meta: dict[str, Any] | None) -> str:
    """Return the toolset a tool belongs to, from its ``meta`` domain.

    Tools without a known domain belong to ``core`` so they are never lost.
    """
    domain = (meta or {}).get("domain")
    return _TOOLSET_OF_DOMAIN.get(domain, CORE)


def prompt_toolset(name: str) -> str:
    """Return the toolset a prompt belongs to (``core`` unless listed in PROMPT_TOOLSETS)."""
    return PROMPT_TOOLSETS.get(name, CORE)
