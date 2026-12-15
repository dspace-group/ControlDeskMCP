"""MCP resources exposing server metadata for the MCP Inspector and LLM context.

Resources registered (all read-only):
  controldesk://project/active-root      — live active project root (requires ControlDesk)
  controldesk://server/info              — version, tool surface, and COM settings
  controldesk://server/tool-catalog      — listed tools with descriptions
  controldesk://server/error-catalogue   — all error-code definitions and groups
  controldesk://server/error-catalogue/{tool_name} — URI template; one tool's error codes per action
  controldesk://server/connection-status — live COM bridge state (reads in-memory state only)

Annotations carry audience and priority only. lastModified is omitted: these
values are fixed at startup or reflect live in-memory state.

Layer: MCP Resource adapter — owns @mcp.resource annotations only.
All config access goes through controldesk_mcp.config.settings.
Bridge state queries use the com_bridge public API; live project reads use the project service.
"""

from __future__ import annotations

import json

from mcp.types import Annotations

import controldesk_mcp.com_bridge as com_bridge
from controldesk_mcp.config.settings import get_settings
from controldesk_mcp.config.toolsets import TOOLSET_DOMAINS
from controldesk_mcp.models.error_catalogue import (
    ERROR_CODE_CATALOGUE,
    ERROR_CODE_CATALOGUE_URI,
    ERROR_CODE_GROUPS,
    expand_error_code_declaration,
    tool_error_codes_uri,
)
from controldesk_mcp.server.app import mcp
from controldesk_mcp.services import project_service

# ── Resource 1 — Server Info ──────────────────────────────────────────────────


@mcp.resource(
    uri="controldesk://server/info",
    name="ServerInfo",
    title="Server Info",
    description=(
        "Server version, enabled toolsets, read-only mode, output schemas, transport and COM timeout "
        "settings. Always available — no ControlDesk connection required. "
        "Use this to verify which server instance is running and which tools it offers."
    ),
    mime_type="application/json",
    annotations=Annotations(audience=["user", "assistant"], priority=0.3),
)
def get_server_info() -> str:
    """Return server configuration as a JSON string.

    ``toolsets`` is the live set, including toolsets enabled during the session
    with ``controldesk_toolset_enable``, in canonical order.
    """
    cfg = get_settings()
    return json.dumps(
        {
            "server_version": cfg.server_version,
            "toolsets": [name for name in TOOLSET_DOMAINS if name in mcp.toolsets],
            "read_only": mcp.read_only,
            "output_schemas": mcp.output_schemas,
            "transport": cfg.mcp_transport,
            "host": cfg.mcp_host,
            "port": cfg.mcp_port,
            "controldesk_version_target": cfg.controldesk_version or "auto-detect",
            "com_timeout_ms": cfg.com_timeout_ms,
            "com_launch_timeout_ms": cfg.com_launch_timeout_ms,
            "com_state_change_timeout_ms": cfg.com_state_change_timeout_ms,
        }
    )


# ── Resource 2 — Tool Catalog ─────────────────────────────────────────────────


@mcp.resource(
    uri="controldesk://server/tool-catalog",
    name="ToolCatalog",
    title="Tool Catalog",
    description=(
        "Catalog of the MCP tools visible with the current toolsets and read-only setting, "
        "sorted alphabetically with each tool's name and description. "
        "Always available — no ControlDesk connection required. "
        "Use this to discover available automation capabilities before calling tools."
    ),
    mime_type="application/json",
    annotations=Annotations(audience=["assistant"], priority=0.6),
)
def get_tool_catalog() -> str:
    """Return visible tool names and descriptions as JSON.

    Lists the tools this configuration offers (enabled toolsets, read-only
    mode), the same set as ``tools/list``.
    """
    tools = [{"name": t.name, "description": t.description or ""} for t in mcp.listed_tools()]
    tools.sort(key=lambda t: t["name"])
    return json.dumps({"count": len(tools), "tools": tools})


# ── Resource 3 — Error Code Catalogue ────────────────────────────────────────


@mcp.resource(
    uri=ERROR_CODE_CATALOGUE_URI,
    name="ErrorCodeCatalogue",
    title="Error Code Catalogue",
    description=(
        "Authoritative error-code definitions with categories, retryability, summaries, and reusable groups. "
        "For the codes one tool declares per action, read controldesk://server/error-catalogue/{tool_name}. "
        "Always available — no ControlDesk connection required."
    ),
    mime_type="application/json",
    annotations=Annotations(audience=["assistant"], priority=0.6),
)
def get_error_code_catalogue() -> str:
    """Return all error-code definitions and reusable group memberships as JSON."""
    codes = {
        code: {
            "categories": list(definition.categories),
            "retryable": definition.retryable,
            "summary": definition.summary,
        }
        for code, definition in ERROR_CODE_CATALOGUE.items()
    }
    return json.dumps(
        {
            "count": len(codes),
            "groups": {group: list(group_codes) for group, group_codes in ERROR_CODE_GROUPS.items()},
            "codes": codes,
        }
    )


# ── Resource Template — Per-tool error codes ─────────────────────────────────


@mcp.resource(
    uri=tool_error_codes_uri("{tool_name}"),
    name="ToolErrorCodes",
    title="Tool Error Codes",
    description=(
        "Error codes one visible tool can return, per action, with category, retryability and summary. "
        "Each code's source is 'action' for codes specific to that action, otherwise the shared group name; "
        "action codes come first. Replace {tool_name} with a tool name, "
        "e.g. controldesk://server/error-catalogue/controldesk_recorder_main_start. "
        "Always available — no ControlDesk connection required."
    ),
    mime_type="application/json",
    annotations=Annotations(audience=["assistant"], priority=0.6),
)
def get_tool_error_codes(tool_name: str) -> str:
    """Return the expanded ``error_code_declaration`` metadata of one visible tool as JSON."""
    declared = {
        tool.name: (tool.meta or {})["error_code_declaration"]
        for tool in mcp.listed_tools()
        if "error_code_declaration" in (tool.meta or {})
    }
    if tool_name not in declared:
        return json.dumps(
            {
                "tool": tool_name,
                "actions": {},
                "hint": (
                    f"Tool '{tool_name}' is not visible or declares no error codes. "
                    f"Tools with declarations: {sorted(declared)}. "
                    f"For all definitions, read {ERROR_CODE_CATALOGUE_URI}."
                ),
            }
        )
    return json.dumps(
        {
            "tool": tool_name,
            "catalogue_resource_uri": ERROR_CODE_CATALOGUE_URI,
            "actions": expand_error_code_declaration(declared[tool_name]),
        }
    )


# ── Resource 4 — Connection Status ───────────────────────────────────────────


@mcp.resource(
    uri="controldesk://server/connection-status",
    name="ConnectionStatus",
    title="Connection Status",
    description=(
        "Current COM bridge connection state: whether a ControlDesk instance is attached, "
        "its version, and the connection health. "
        "Includes fixed_version and fixed_process_id when a process is configured. "
        "com_thread reports the COM call in progress, if any: its operation, running_ms, and abandoned "
        "(its caller timed out; new calls return COM_BUSY until it finishes). "
        "Reads in-memory bridge state only — makes no COM calls. "
        "Refresh after calling controldesk_app_start_or_attach or controldesk_app_stop."
    ),
    mime_type="application/json",
    annotations=Annotations(audience=["user", "assistant"], priority=0.8),
)
def get_connection_status() -> str:
    """Return the current COM bridge state as JSON."""
    try:
        conn = com_bridge.get_connection()
        return json.dumps({**conn.health(), "com_thread": com_bridge.com_thread_status()})
    except RuntimeError:
        return json.dumps(
            {
                "connected": False,
                "state": "NOT_STARTED",
                "message": (
                    "COM bridge not started. Call controldesk_app_start_or_attach to launch or attach to ControlDesk."
                ),
            }
        )


@mcp.resource(
    uri="controldesk://project/active-root",
    name="ActiveProjectRoot",
    title="Active Project Root",
    description=(
        "Current project root folder read from the attached ControlDesk instance. Returns active_root_path "
        "(null if no root is active) or a ControlDesk error envelope if the read fails. Available in read-only mode; "
        "does not attach, open a project, or switch roots."
    ),
    mime_type="application/json",
    annotations=Annotations(audience=["user", "assistant"], priority=0.6),
)
async def read_active_project_root() -> str:
    result = await project_service.get_active_project_root()
    return result.model_dump_json()
