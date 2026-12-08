"""MCP resources exposing per-domain and per-group tool catalogs via URI templates.

Resources registered:
  controldesk://server/domains              — list of all top-level tool domains
  controldesk://server/tool-groups          — full domain→group→[tool] hierarchy
  controldesk://tools/{domain}              — URI template; tools for a single domain
  controldesk://tools/{domain}/{group}      — URI template; tools for a domain sub-group

URI template resources let the MCP Inspector and LLM clients query a specific domain
or sub-group without downloading the entire tool catalog.  No COM connection is required.

Domain / group taxonomy (set via meta={"domain": X, "group": Y} in each @mcp.tool decorator):
  application   (lifecycle, window_management)
  bus_logging   (logger_management, filter_management)
  bus_monitor   (monitor_management)
  bus_replay    (replay_management)
  calibration   (online_calibration, proposed_calibration, page_management, data_logging)
  measurement   (recording, signal_management, raster_management, data_export,
                 bookmarks, triggers, data_logging)
  platform      (connectivity, configuration, hardware, variable_descriptions)
  project       (project_management, project_roots, experiment_management)
  recorder      (recorder_management)
  tool_window   (window_management)
  variable      (discovery, read, write, variable_descriptions)

Annotations carry audience and priority only. The catalogs follow the current
toolsets and read-only setting; they can change when a toolset is enabled.

Layer: MCP Resource adapter — owns @mcp.resource annotations only.
No COM calls; all data is read from ``mcp.listed_tools()``.
"""

from __future__ import annotations

import json

from mcp.types import Annotations

from controldesk_mcp.server.app import mcp


def _get_domain_group_catalog() -> dict[str, dict[str, list[str]]]:
    """Build domain→group→[tool_names] catalog from tool meta tags."""
    catalog: dict[str, dict[str, list[str]]] = {}
    for tool in mcp.listed_tools():
        meta = tool.meta or {}
        domain = meta.get("domain")
        group = meta.get("group")
        if domain and group:
            catalog.setdefault(domain, {}).setdefault(group, []).append(tool.name)
    for domain in catalog:
        for group in catalog[domain]:
            catalog[domain][group].sort()
    return catalog


# ── Resource domain → metadata filter mapping ────────────────────────────────
# Tool metadata is the ownership source of truth. The experiment catalog is a
# customer-facing view over the experiment-management group in the project domain.

_DOMAIN_FILTERS: dict[str, tuple[str, frozenset[str] | None, frozenset[str]]] = {
    "application": ("application", None, frozenset()),
    "bus_logging": ("bus_logging", None, frozenset()),
    "bus_monitor": ("bus_monitor", None, frozenset()),
    "bus_replay": ("bus_replay", None, frozenset()),
    "calibration": ("calibration", None, frozenset()),
    "ecu_diagnostics": ("ecu_diagnostics", None, frozenset()),
    "experiment": ("project", frozenset({"experiment_management"}), frozenset()),
    "instrument": ("instrument", None, frozenset()),
    "layout": ("layout", None, frozenset()),
    "measurement": ("measurement", None, frozenset()),
    "platform": ("platform", None, frozenset()),
    "project": ("project", None, frozenset({"experiment_management"})),
    "recorder": ("recorder", None, frozenset()),
    "tool_window": ("tool_window", None, frozenset()),
    "variable": ("variable", None, frozenset()),
}


def _known_domains() -> list[str]:
    """Return the domains that have tools in this configuration (enabled toolsets, read-only mode)."""
    return [domain for domain in sorted(_DOMAIN_FILTERS) if _tools_for_domain(domain)]


def _tools_for_domain(domain: str) -> list[dict]:
    """Return tool dicts for a given domain, or [] if domain is unknown."""
    domain_filter = _DOMAIN_FILTERS.get(domain)
    if domain_filter is None:
        return []
    target_domain, included_groups, excluded_groups = domain_filter
    all_tools = mcp.listed_tools()
    matched = [
        {"name": t.name, "description": t.description or ""}
        for t in all_tools
        if (meta := t.meta or {}).get("domain") == target_domain
        and (included_groups is None or meta.get("group") in included_groups)
        and meta.get("group") not in excluded_groups
    ]
    matched.sort(key=lambda t: t["name"])
    return matched


# ── Resource 1 — Domain list ──────────────────────────────────────────────────


@mcp.resource(
    uri="controldesk://server/domains",
    name="DomainList",
    title="Tool Domain List",
    description=(
        "List of domains with tools visible under the current toolsets and read-only setting. "
        "Use a domain name with the resource template "
        "`controldesk://tools/{domain}` to get tools for a specific domain. "
        "Always available — no ControlDesk connection required."
    ),
    mime_type="application/json",
    annotations=Annotations(audience=["assistant"], priority=0.5),
)
def get_domain_list() -> str:
    """Return a JSON list of the tool domains this configuration offers."""
    domains = _known_domains()
    return json.dumps(
        {
            "domains": domains,
            "count": len(domains),
            "uri_template": "controldesk://tools/{domain}",
        }
    )


# ── Resource Template — Per-domain tool catalog ───────────────────────────────


@mcp.resource(
    uri="controldesk://tools/{domain}",
    name="DomainToolCatalog",
    title="Domain Tool Catalog",
    description=(
        "Tool catalog for a single domain. "
        "Replace {domain} with one of the names from controldesk://server/domains "
        "(e.g., controldesk://tools/measurement). "
        "Returns visible tools selected by domain and group metadata, with descriptions. "
        "Always available — no ControlDesk connection required."
    ),
    mime_type="application/json",
    annotations=Annotations(audience=["assistant"], priority=0.5),
)
def get_domain_tools(domain: str) -> str:
    """Return tool catalog for a single domain as JSON.

    The ``domain`` parameter is extracted from the URI template by FastMCP.
    Unknown domain names return an empty tool list with an error hint.
    """
    tools = _tools_for_domain(domain)
    result: dict = {
        "domain": domain,
        "count": len(tools),
        "tools": tools,
    }
    if not tools:
        result["hint"] = f"Domain '{domain}' is unknown or has no visible tools. Available domains: {_known_domains()}"
    return json.dumps(result)


# ── Resource 3 — Tool-group hierarchy ────────────────────────────────────────


@mcp.resource(
    uri="controldesk://server/tool-groups",
    name="ToolGroupHierarchy",
    title="Tool Group Hierarchy",
    description=(
        "Domain → group → [tool names] hierarchy for tools visible with the current toolsets and read-only setting. "
        "Each tool carries domain and group metadata (set via meta field). "
        "Use this to understand how tools are organized into logical sub-groups "
        "within each domain. Always available — no ControlDesk connection required."
    ),
    mime_type="application/json",
    annotations=Annotations(audience=["assistant"], priority=0.4),
)
def get_tool_group_hierarchy() -> str:
    """Return the full domain→group→[tool] catalog as JSON."""
    catalog = _get_domain_group_catalog()
    # Enrich with per-group tool count
    enriched: dict = {}
    total = 0
    for domain, groups in catalog.items():
        enriched[domain] = {}
        for group, names in groups.items():
            enriched[domain][group] = {"tools": names, "count": len(names)}
            total += len(names)
    return json.dumps(
        {
            "total_tools": total,
            "domains": enriched,
            "hint": (
                "Use controldesk://tools/{domain}/{group} to fetch tools for a "
                "specific sub-group (e.g., controldesk://tools/project/experiment_management)."
            ),
        }
    )


# ── Resource Template — Per-group tool catalog ────────────────────────────────


@mcp.resource(
    uri="controldesk://tools/{domain}/{group}",
    name="GroupToolCatalog",
    title="Group Tool Catalog",
    description=(
        "Tool catalog for a single domain sub-group. "
        "Replace {domain} and {group} with values from controldesk://server/tool-groups. "
        "Example: controldesk://tools/project/experiment_management "
        "can list controldesk_project_experiment_manage when it is visible. "
        "Always available — no ControlDesk connection required."
    ),
    mime_type="application/json",
    annotations=Annotations(audience=["assistant"], priority=0.4),
)
def get_group_tools(domain: str, group: str) -> str:
    """Return tools for a specific domain/group combination as JSON."""
    all_tools = mcp.listed_tools()
    matched = [
        {"name": t.name, "description": t.description or ""}
        for t in all_tools
        if (t.meta or {}).get("domain") == domain and (t.meta or {}).get("group") == group
    ]
    matched.sort(key=lambda t: t["name"])
    result: dict = {
        "domain": domain,
        "group": group,
        "count": len(matched),
        "tools": matched,
    }
    if not matched:
        catalog = _get_domain_group_catalog()
        available_groups = list(catalog.get(domain, {}).keys())
        result["hint"] = (
            f"No tools found for domain='{domain}' group='{group}'. "
            f"Available groups in '{domain}': {available_groups}. "
            f"Known domains: {sorted(catalog.keys())}"
        )
    return json.dumps(result)
