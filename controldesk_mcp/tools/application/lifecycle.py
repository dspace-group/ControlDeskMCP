"""MCP tools for ControlDesk application lifecycle.

Tools implemented (domain: application lifecycle):

  MAIN (always loaded):
    start_controldesk — Launch or attach to ControlDesk (entry point for all automation)
    stop_controldesk            — Gracefully shut down ControlDesk
        app_get_logs        — Return available ControlDesk application log file paths

  Additional operations:
    GROUP: WINDOW_MANAGEMENT
      app_window_manage — Window visibility, state, position, and fullscreen operations
                          (actions: set_visible, get_visibility, set_state, get_state,
                                    set_position, set_fullscreen)


Layer: MCP Tool (thin adapter) — owns @mcp.tool annotations and parameter declarations only.
All orchestration is delegated to controldesk_mcp.services.application_service.
"""

from __future__ import annotations

from controldesk_mcp.models.application import (
    AppGetLogsInput,
    AppGetLogsResult,
    AppGetWindowStateResult,
    AppGetWindowVisibilityResult,
    AppQuitInput,
    AppQuitResult,
    AppSetFullscreenInput,
    AppSetFullscreenResult,
    AppSetWindowPositionInput,
    AppSetWindowPositionResult,
    AppSetWindowStateInput,
    AppSetWindowStateResult,
    AppSetWindowVisibleInput,
    AppSetWindowVisibleResult,
    AppStartOrAttachInput,
    AppStartOrAttachResult,
    AppVersionConfirmationRequired,
    AppWindowManageAction,
    AppWindowManageInput,
)
from controldesk_mcp.models.base import DryRunPreviewResult
from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPToolCategory
from controldesk_mcp.services import application_service


def _to_dict(data):
    """Normalize service return (BaseModel or dict) to a plain dict."""
    if hasattr(data, "model_dump"):
        return data.model_dump()
    return data


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN tools — always loaded, ≤ 3 per domain
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 1 — start_controldesk ─────────────────────────────────────────────


@mcp.tool(
    name="controldesk_app_start_or_attach",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Connects this server to ControlDesk: attaches to a running instance of the requested or "
        "configured version, or launches it. Call it before any other ControlDesk tool. attach_only=true "
        "never launches or quits ControlDesk (not combinable with force_version_switch); without "
        "controldesk_version it attaches to the running instance, preferring the configured "
        "version. WARNING: "
        "force_version_switch=true quits a connected instance of another version, discarding unsaved "
        "work, before starting the requested one. Without it, a detected instance is not quit, but "
        "starting another version may still affect it. Behaviour depends on COM registration and other "
        "running versions. make_visible=false leaves the window as it is. Returns the observed window "
        "visibility and state, or null with warnings. dry_run=true previews the action without launching "
        "or quitting."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.APPLICATION, ToolGroup.LIFECYCLE),
)
async def start_controldesk(
    params: AppStartOrAttachInput,
) -> AppStartOrAttachResult | AppVersionConfirmationRequired | DryRunPreviewResult | ErrorEnvelope:
    if params.dry_run:
        data = await application_service.dry_run_start_or_attach(params)
        data_dict = _to_dict(data)
        if "error_code" in data_dict:
            return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
        return DryRunPreviewResult(**data_dict)
    data = await application_service.start_or_attach(params)
    data_dict = _to_dict(data)
    if "error_code" in data_dict:
        return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
    if data_dict.get("status") == "confirmation_required":
        return AppVersionConfirmationRequired(**data_dict)
    return AppStartOrAttachResult(**data_dict)


# ── Tool 2 — stop_controldesk ────────────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_app_stop",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Shuts ControlDesk down: closes every window, releases COM objects and ends the process. "
        "save_all_projects=true saves all open projects first. To disconnect a single platform instead, "
        "use controldesk_platform_disconnect. dry_run=true reports whether the active project has unsaved"
        " changes and what save_all_projects would do, without quitting."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.APPLICATION, ToolGroup.LIFECYCLE),
)
async def stop_controldesk(
    params: AppQuitInput,
) -> AppQuitResult | DryRunPreviewResult | ErrorEnvelope:
    if params.dry_run:
        data = await application_service.dry_run_quit_application(params)
        data_dict = _to_dict(data)
        if "error_code" in data_dict:
            return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
        return DryRunPreviewResult(**data_dict)
    data = await application_service.quit_application(params)
    data_dict = _to_dict(data)
    if "error_code" in data_dict:
        return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
    return AppQuitResult(**data_dict)


# ── Tool 3 — app_get_logs ───────────────────────────────────────────────────


@mcp.tool(
    name="controldesk_app_get_logs",
    tool_category=MCPToolCategory.MAIN,
    description=(
        "Lists ControlDesk's own application log files for diagnosis after a failed or timed-out call or "
        "a crash. Searches the ControlDesk log folders under LOCALAPPDATA for ControlDesk*.log by default"
        " and returns their paths, paginated. Reads files only; needs no connection to ControlDesk."
    ),
    annotations=AnnotationInfo(read_only=True, destructive=False, idempotent=True),
    meta=MetaInfo(ToolDomain.APPLICATION, ToolGroup.LIFECYCLE),
)
async def app_get_logs(params: AppGetLogsInput) -> AppGetLogsResult | ErrorEnvelope:
    data = await application_service.get_logs(params)
    data_dict = _to_dict(data)
    if "error_code" in data_dict:
        return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
    return AppGetLogsResult(**data_dict)


# ═══════════════════════════════════════════════════════════════════════════════
# Additional tools
# ═══════════════════════════════════════════════════════════════════════════════

# ── Tool 4 — app_window_manage ───────────────────────────────────────────────


@mcp.tool(
    name="controldesk_app_window_manage",
    tool_category=MCPToolCategory.ADD_ON,
    lazy_loading=True,
    description=(
        "Shows, hides, positions or reads the state of the ControlDesk main window. For panels inside the"
        " window, use controldesk_tool_window_manage. Actions: 'set_visible' (requires visible); "
        "'get_visibility'; 'set_state' — Normal, Maximized, Minimized or Hidden (requires window_state); "
        "'get_state'; 'set_position' — position and size in pixels (requires left, top, width, height); "
        "'set_fullscreen' (requires enabled). Full screen removes the window frame; Maximized keeps it."
    ),
    annotations=AnnotationInfo(read_only=False, destructive=True, idempotent=False),
    meta=MetaInfo(ToolDomain.APPLICATION, ToolGroup.WINDOW_MANAGEMENT),
)
async def app_window_manage(
    params: AppWindowManageInput,
) -> (
    AppSetWindowVisibleResult
    | AppGetWindowVisibilityResult
    | AppSetWindowStateResult
    | AppGetWindowStateResult
    | AppSetWindowPositionResult
    | AppSetFullscreenResult
    | ErrorEnvelope
):
    if params.action == AppWindowManageAction.set_visible:
        if params.visible is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="visible is required when action='set_visible'.",
                recovery_hint="Set visible=True to show the window or visible=False to hide it.",
            )
        data = await application_service.set_window_visible(AppSetWindowVisibleInput(visible=params.visible))
        data_dict = _to_dict(data)
        if "error_code" in data_dict:
            return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
        return AppSetWindowVisibleResult(**data_dict)

    if params.action == AppWindowManageAction.get_visibility:
        data = await application_service.get_window_visibility()
        data_dict = _to_dict(data)
        if "error_code" in data_dict:
            return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
        return AppGetWindowVisibilityResult(**data_dict)

    if params.action == AppWindowManageAction.set_state:
        if params.window_state is None:
            return ErrorEnvelope(
                error_code="MISSING_PARAM",
                category="INPUT_VALIDATION",
                message="window_state is required when action='set_state'.",
                recovery_hint="Set window_state to one of: Normal, Maximized, Minimized, Hidden.",
            )
        data = await application_service.set_window_state(AppSetWindowStateInput(window_state=params.window_state))
        data_dict = _to_dict(data)
        if "error_code" in data_dict:
            return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
        return AppSetWindowStateResult(**data_dict)

    if params.action == AppWindowManageAction.get_state:
        data = await application_service.get_window_state()
        data_dict = _to_dict(data)
        if "error_code" in data_dict:
            return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
        return AppGetWindowStateResult(**data_dict)

    if params.action == AppWindowManageAction.set_position:
        for field_name in ("left", "top", "width", "height"):
            if getattr(params, field_name) is None:
                return ErrorEnvelope(
                    error_code="MISSING_PARAM",
                    category="INPUT_VALIDATION",
                    message=f"{field_name} is required when action='set_position'.",
                    recovery_hint=f"Set {field_name} to the desired pixel value.",
                )
        data = await application_service.set_window_position(
            AppSetWindowPositionInput(
                left=params.left,
                top=params.top,
                width=params.width,
                height=params.height,
            )
        )
        data_dict = _to_dict(data)
        if "error_code" in data_dict:
            return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
        return AppSetWindowPositionResult(**data_dict)

    # set_fullscreen
    if params.enabled is None:
        return ErrorEnvelope(
            error_code="MISSING_PARAM",
            category="INPUT_VALIDATION",
            message="enabled is required when action='set_fullscreen'.",
            recovery_hint="Set enabled=True to enable full-screen or enabled=False to disable.",
        )
    data = await application_service.set_fullscreen(AppSetFullscreenInput(enabled=params.enabled))
    data_dict = _to_dict(data)
    if "error_code" in data_dict:
        return ErrorEnvelope(**{k: v for k, v in data_dict.items() if k != "markdown"})
    return AppSetFullscreenResult(**data_dict)
