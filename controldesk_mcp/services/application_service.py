"""Service facade for ControlDesk application lifecycle operations.

Owns: orchestration of multi-step app startup, window management, and teardown.
Calls: com_bridge.dispatch() exclusively — never imports win32com/comtypes.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from controldesk_mcp import com_bridge
from controldesk_mcp.com_bridge.errors import (
    BridgeConnectionError,
    BridgeError,
    BridgeNotInstalledError,
    BridgePreconditionError,
)
from controldesk_mcp.config.settings import get_settings
from controldesk_mcp.models.application import (
    AppGetLogsInput,
    AppGetLogsResult,
    AppGetWindowStateResult,
    AppGetWindowVisibilityResult,
    AppLogFileEntry,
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
)
from controldesk_mcp.models.base import DryRunPreviewResult
from controldesk_mcp.models.envelope_builder import build_envelope
from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.utils.logger import get_logger

_log = get_logger(__name__)


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _to_utc_timestamp(epoch_seconds: float) -> str:
    return (
        datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )


def _validate_attach_only(params: AppStartOrAttachInput) -> None:
    if params.attach_only and params.force_version_switch:
        raise BridgePreconditionError(
            "attach_only=True cannot be combined with force_version_switch=True.",
            error_code="APP_ATTACH_ONLY_SWITCH_UNSUPPORTED",
            recovery_hint="Set force_version_switch=False to attach without launching or quitting ControlDesk.",
        )


def _validate_fixed_target(params: AppStartOrAttachInput, fixed_version: str) -> None:
    requested = params.controldesk_version.strip().upper()
    if params.force_version_switch or (requested and requested != fixed_version):
        raise BridgePreconditionError(
            f"This server is pinned to ControlDesk {fixed_version} and cannot switch instances.",
            error_code="APP_FIXED_TARGET_CONFLICT",
            recovery_hint="Omit controldesk_version and force_version_switch to attach to the configured instance.",
        )


def _disallow_fixed_quit() -> None:
    if get_settings().controldesk_process_id is not None:
        raise BridgePreconditionError(
            "This attach-only server cannot quit the pinned ControlDesk process.",
            error_code="APP_FIXED_TARGET_CONFLICT",
            recovery_hint="Close ControlDesk manually if you intend to end this process.",
        )


def _discover_candidate_log_folders() -> list[Path]:
    """Return candidate ControlDesk log folders under LOCALAPPDATA.

    ControlDesk stores logs under a user settings path + "Log". The exact user
    settings path can vary by installation/profile, so this function uses a
    bounded search under LOCALAPPDATA\\dSPACE and prioritizes common paths.
    """
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return []

    root = Path(local_app_data)
    dspace_root = root / "dSPACE"
    seen: set[str] = set()
    results: list[Path] = []

    def _add(path: Path) -> None:
        key = str(path)
        if key not in seen:
            seen.add(key)
            results.append(path)

    # Common direct locations.
    _add(dspace_root / "ControlDesk" / "Log")
    _add(dspace_root / "ControlDeskNG" / "Log")

    # Bounded recursive search only under dSPACE to avoid scanning full AppData.
    if dspace_root.exists():
        for log_dir in dspace_root.rglob("Log"):
            if not log_dir.is_dir():
                continue
            if any("controldesk" in part.lower() for part in log_dir.parts):
                _add(log_dir)

    return results


def _collect_log_files(log_folders: list[Path]) -> tuple[list[Path], list[dict[str, object]]]:
    """Collect ControlDesk*.log files from existing folders."""
    existing_folders: list[Path] = []
    rows: list[dict[str, object]] = []

    for folder in log_folders:
        if not folder.exists() or not folder.is_dir():
            continue
        existing_folders.append(folder)
        for file_path in folder.glob("ControlDesk*.log"):
            if not file_path.is_file():
                continue
            stat = file_path.stat()
            rows.append(
                {
                    "path": file_path,
                    "name": file_path.name,
                    "size_bytes": int(stat.st_size),
                    "mtime": float(stat.st_mtime),
                }
            )

    return existing_folders, rows


def _attach_only_target(configured: str, running: list[str]) -> tuple[str, str | None]:
    """Pick the running version to attach to when no version was passed explicitly.

    The configured version wins when it is running; otherwise the newest running
    version is used and a warning names the configured version that was skipped.
    """
    if configured and configured.upper() in running:
        return configured.upper(), None
    if not running:
        return configured, None
    warning = (
        f"Configured CONTROLDESK_VERSION {configured} is not running; attached to the running "
        f"ControlDesk {running[0]} instead."
        if configured
        else None
    )
    return running[0], warning


def _no_running_instance_error(requested: str, running: list[str]) -> BridgeConnectionError:
    if running:
        message = f"ControlDesk {requested} is not running. Running version(s): {', '.join(running)}."
        hint = (
            f"Retry with controldesk_version='{running[0]}', or omit controldesk_version to attach to a running "
            "instance. No instance was launched."
        )
    else:
        message = "No running ControlDesk instance was found among the registered versions."
        hint = (
            "ControlDesk is not running. To launch it, ask the user, then call controldesk_app_start_or_attach "
            "with attach_only=False; or start ControlDesk manually and retry with attach_only=True. "
            "No instance was launched."
        )
    error = BridgeConnectionError(
        message, error_code="COM_ACTIVE_OBJECT_UNAVAILABLE", retryable=False, recovery_hint=hint
    )
    error.com_interface, error.com_method = "IApplication", "GetActiveObject"
    return error


async def _running_versions_or_empty() -> list[str]:
    try:
        return await com_bridge.dispatch(com_bridge.domains.application_com.get_running_versions)
    except BridgeError:
        return []


async def start_or_attach(
    params: AppStartOrAttachInput,
) -> AppVersionConfirmationRequired | AppStartOrAttachResult | ErrorEnvelope:
    """Launch or attach to a ControlDesk instance."""
    cfg = get_settings()
    fixed = cfg.controldesk_process_id is not None
    version = params.controldesk_version or cfg.controldesk_version
    attach_warning: str | None = None
    version_is_running = False
    try:
        if fixed:
            _validate_fixed_target(params, cfg.controldesk_version)
        else:
            _validate_attach_only(params)
        if version and not fixed:
            version = com_bridge.normalize_user_version(version)

        if not fixed and not params.controldesk_version:
            connected_version = com_bridge.get_connected_version()
            if connected_version:
                version, version_is_running = connected_version, True
            else:
                running = await com_bridge.dispatch(com_bridge.domains.application_com.get_running_versions)
                if params.attach_only and not running:
                    raise _no_running_instance_error(version, running)
                if running:
                    version, attach_warning = _attach_only_target(version, running)
                    version_is_running = True

        if version and not fixed:
            # A running instance proves the version is registered; skip the install lookup.
            if not version_is_running and not com_bridge.is_version_installed(version):
                raise BridgeNotInstalledError(
                    f"ControlDesk version '{version}' is not installed on this machine. "
                    "Install the requested version or omit controldesk_version to "
                    "auto-detect the latest installed version.",
                    recovery_hint=(
                        f"Install ControlDesk {version}, or leave controldesk_version "
                        "empty to use the latest available version."
                    ),
                )

            running_version = com_bridge.get_connected_version()
            if running_version and running_version.upper() != version.upper():
                if params.attach_only:
                    raise BridgePreconditionError(
                        f"The MCP server is connected to ControlDesk {running_version}, not {version}. "
                        "Attach-only cannot quit or switch the connected instance.",
                        error_code="APP_ATTACH_ONLY_VERSION_CONFLICT",
                        recovery_hint="Reload only the MCP server to release its connection, then retry attach-only.",
                    )
                if not params.force_version_switch:
                    return AppVersionConfirmationRequired(
                        running_version=running_version,
                        requested_version=version,
                        message=(
                            f"ControlDesk {running_version} is currently running. "
                            f"To switch to version {version}, ControlDesk "
                            f"{running_version} must be closed first. "
                            "Set force_version_switch=True to confirm the switch."
                        ),
                        timestamp_utc=_now_utc(),
                    )

                _log.info("Version switch confirmed: %s → %s", running_version, version)
                conn = com_bridge.get_connection()
                app = await com_bridge.dispatch(conn.get_app)
                await com_bridge.dispatch(com_bridge.domains.application_com.quit_application, app)
                await com_bridge.disconnect_for_switch()

        if fixed:
            await com_bridge.dispatch(com_bridge.get_connection().attach_fixed_process)
            is_new = False
        else:
            try:
                is_new = await com_bridge.ensure_connected(version, attach_only=params.attach_only)
            except BridgeError as exc:
                if params.attach_only and exc.error_code == "COM_ACTIVE_OBJECT_UNAVAILABLE" and version:
                    raise _no_running_instance_error(version, await _running_versions_or_empty()) from exc
                raise
        launched_at: str | None = _now_utc() if is_new else None
        warnings: list[str] = [attach_warning] if attach_warning else []
        app = None
        cd_version: str | None = None
        window_visible: bool | None = None
        window_state: str | None = None

        def record_post_connect_failure(step: str, exc: BridgeError) -> None:
            _log.warning("Start/attach completed, but %s failed (error_code=%s)", step, exc.error_code)
            warnings.append(
                f"ControlDesk was {action_word} successfully, but {step} failed ({exc.error_code}). "
                "Check the current ControlDesk state before retrying; do not retry start/attach blindly."
            )

        action_word = "launched" if is_new else "attached"
        try:
            conn = com_bridge.get_connection()
            app = await com_bridge.dispatch(conn.get_app)
        except BridgeError as exc:
            record_post_connect_failure("retrieving the application object", exc)

        if app is not None:
            if params.make_visible:
                launch_timeout_s = cfg.com_launch_timeout_ms / 1000.0
                try:
                    await com_bridge.dispatch(
                        com_bridge.domains.application_com.show_window,
                        app,
                        launch_timeout_s,
                        timeout_ms=cfg.com_launch_timeout_ms + 5_000,
                    )
                except BridgeError as exc:
                    record_post_connect_failure("making the ControlDesk window visible", exc)

                if params.initial_window_state.value != "Normal":
                    try:
                        await com_bridge.dispatch(
                            com_bridge.domains.application_com.set_window_state,
                            app,
                            params.initial_window_state.value,
                        )
                    except BridgeError as exc:
                        record_post_connect_failure("setting the requested window state", exc)

            try:
                cd_version = await com_bridge.dispatch(com_bridge.domains.application_com.get_version, app)
            except BridgeError as exc:
                record_post_connect_failure("reading the ControlDesk version", exc)

            try:
                window_visible = await com_bridge.dispatch(com_bridge.domains.application_com.get_window_visible, app)
            except BridgeError as exc:
                record_post_connect_failure("reading window visibility", exc)

            try:
                window_state = await com_bridge.dispatch(com_bridge.domains.application_com.get_window_state, app)
            except BridgeError as exc:
                record_post_connect_failure("reading window state", exc)

        return AppStartOrAttachResult(
            action=action_word,
            is_new_instance=is_new,
            controldesk_version=cd_version,
            controldesk_release=com_bridge.get_connected_version() or None,
            window_visible=window_visible,
            window_state=window_state,
            warnings=warnings,
            launched_at_utc=launched_at,
            timestamp_utc=_now_utc(),
        )
    except BridgeError as exc:
        return build_envelope(exc)


async def dry_run_start_or_attach(
    params: AppStartOrAttachInput,
) -> DryRunPreviewResult | ErrorEnvelope:
    """Preview start_controldesk without changing the running instance."""
    from controldesk_mcp.services import project_service

    cfg = get_settings()
    version = params.controldesk_version or cfg.controldesk_version

    try:
        if cfg.controldesk_process_id is not None:
            _validate_fixed_target(params, cfg.controldesk_version)
            await com_bridge.dispatch(com_bridge.get_connection().attach_fixed_process, True)
            return DryRunPreviewResult(
                tool="controldesk_app_start_or_attach",
                action="start_or_attach",
                target=f"ControlDesk {cfg.controldesk_version} (PID {cfg.controldesk_process_id})",
                would_execute=True,
                current_state={
                    "attach_only": True,
                    "fixed_process_id": cfg.controldesk_process_id,
                    "make_visible": params.make_visible,
                    "initial_window_state": params.initial_window_state.value,
                },
                message="Would attach to the verified running process without launching or quitting ControlDesk."
                + (" The window may be made visible." if params.make_visible else ""),
            )
        _validate_attach_only(params)
        connected_version = com_bridge.get_connected_version()
        running_version: str | None = connected_version
        running_versions: list[str] | None = None
        selection_warning: str | None = None
        if not connected_version:
            if params.attach_only or not params.controldesk_version:
                running_versions = await com_bridge.dispatch(com_bridge.domains.application_com.get_running_versions)
                running_version = running_versions[0] if running_versions else None
                if not params.controldesk_version and running_versions:
                    version, selection_warning = _attach_only_target(version, running_versions)
            else:
                running_version = await com_bridge.dispatch(com_bridge.domains.application_com.get_running_version)
        elif not params.controldesk_version:
            version = connected_version

        if version:
            version = com_bridge.normalize_user_version(version)

        if version and not com_bridge.is_version_installed(version):
            raise BridgeNotInstalledError(
                f"ControlDesk version '{version}' is not installed on this machine. "
                "Install the requested version or omit controldesk_version to "
                "auto-detect the latest installed version.",
                recovery_hint=(
                    f"Install ControlDesk {version}, or leave controldesk_version "
                    "empty to use the latest available version."
                ),
            )
        version_switch_required = bool(version and connected_version and connected_version.upper() != version.upper())

        current_state: dict[str, object] = {
            "requested_version": version or "",
            "running_version": running_version if params.attach_only else running_version or "",
            "connected_version": connected_version or "",
            "version_switch_required": version_switch_required,
            "attach_only": params.attach_only,
            "force_version_switch": params.force_version_switch,
            "make_visible": params.make_visible,
            "initial_window_state": params.initial_window_state.value,
        }
        if running_versions is not None:
            current_state["running_versions"] = running_versions

        if params.attach_only:
            target_not_running = running_versions is not None and (
                not running_versions or (bool(version) and version.upper() not in running_versions)
            )
            if version_switch_required:
                message = (
                    f"The MCP server is connected to ControlDesk {connected_version}, not {version}. "
                    "Attach-only cannot quit or switch the connected instance; reload only the MCP server "
                    "to release its connection before trying the requested version."
                )
            elif connected_version:
                message = f"ControlDesk {connected_version} is already connected; no launch or quit would be attempted."
            elif target_not_running:
                message = (
                    f"ControlDesk {version} is not running (running: {', '.join(running_versions)}); "
                    if running_versions
                    else "No running ControlDesk instance was detected; "
                ) + "attach-only would fail without launching or quitting anything."
            else:
                message = (
                    f"Attach-only would attach to the running ControlDesk {version} without launching or quitting it."
                )
            would_execute = not version_switch_required and not target_not_running
            if would_execute and params.make_visible:
                message += " The window may be made visible."
            return DryRunPreviewResult(
                tool="controldesk_app_start_or_attach",
                action="start_or_attach",
                target=version or running_version or "ControlDesk",
                would_execute=would_execute,
                current_state=current_state,
                message=message,
            )

        if not version_switch_required:
            if connected_version:
                message = f"No version switch is required — ControlDesk {connected_version} is already connected."
            elif running_version and version and running_version.upper() != version.upper():
                message = (
                    f"ControlDesk {running_version} was detected, but no version is connected to this MCP server. "
                    f"Start/attach would attempt to connect to or launch ControlDesk {version} without explicitly "
                    "quitting the detected instance, regardless of force_version_switch. The preview cannot "
                    "determine the effects of starting a different version or whether there are unsaved changes."
                )
            elif running_version and version and params.controldesk_version:
                message = (
                    f"ControlDesk {running_version} was detected. Start/attach would attempt to connect to "
                    f"ControlDesk {version} without explicitly quitting the detected instance."
                )
            elif running_version and version:
                message = (
                    f"ControlDesk {running_version} is already running. Start/attach would connect to that "
                    "instance without launching or quitting ControlDesk."
                )
                if selection_warning:
                    message += f" {selection_warning}"
            elif running_version:
                message = (
                    f"ControlDesk {running_version} was detected, but no version is connected to this MCP server. "
                    "Start/attach would attempt to connect to or launch the auto-detected installed version "
                    "without explicitly quitting the detected instance. The preview cannot determine whether "
                    "that version is the detected instance or what effect launching it would have."
                )
            else:
                message = (
                    "No running ControlDesk instance was detected among the registered versions checked. "
                    "Start/attach would attempt to launch or attach without explicitly quitting anything; "
                    "the preview cannot rule out other instances."
                )
            return DryRunPreviewResult(
                tool="controldesk_app_start_or_attach",
                action="start_or_attach",
                target=version or running_version or "ControlDesk",
                would_execute=True,
                current_state=current_state,
                message=message,
            )

        info_result = await project_service.project_get_info()
        if isinstance(info_result, ErrorEnvelope):
            current_state["project_open"] = None
            current_state["project_state_available"] = False
            message = (
                f"ControlDesk {running_version} is running and would need to be quit before switching to {version}. "
                "The preview could not inspect the active project, so it cannot determine whether unsaved changes "
                "would be discarded."
            )
        else:
            current_state.update(
                {
                    "project_open": True,
                    "project_name": info_result.name,
                    "is_modified": info_result.is_modified,
                }
            )
            message = (
                f"ControlDesk {running_version} is running and would need to be quit before switching to {version}. "
                + (
                    f"Project '{info_result.name}' has unsaved changes that would be discarded by the forced switch."
                    if info_result.is_modified
                    else f"Project '{info_result.name}' has no unsaved changes."
                )
            )

        return DryRunPreviewResult(
            tool="controldesk_app_start_or_attach",
            action="start_or_attach",
            target=version,
            would_execute=params.force_version_switch,
            current_state=current_state,
            message=message,
        )
    except BridgeError as exc:
        return build_envelope(exc)


async def set_window_visible(
    params: AppSetWindowVisibleInput,
) -> AppSetWindowVisibleResult | ErrorEnvelope:
    """Show or hide the ControlDesk main window."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        await com_bridge.dispatch(com_bridge.domains.application_com.set_window_visible, app, params.visible)
        return AppSetWindowVisibleResult(
            is_now_visible=params.visible,
            timestamp_utc=_now_utc(),
        )
    except BridgeError as exc:
        return build_envelope(exc)


async def get_window_visibility() -> AppGetWindowVisibilityResult | ErrorEnvelope:
    """Query main window visibility state."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        visible = await com_bridge.dispatch(com_bridge.domains.application_com.get_window_visible, app)
        return AppGetWindowVisibilityResult(
            is_visible=visible,
            timestamp_utc=_now_utc(),
        )
    except BridgeError as exc:
        return build_envelope(exc)


async def set_window_state(
    params: AppSetWindowStateInput,
) -> AppSetWindowStateResult | ErrorEnvelope:
    """Set window display state (Normal / Maximized / Minimized / Hidden)."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        await com_bridge.dispatch(com_bridge.domains.application_com.set_window_state, app, params.window_state.value)
        return AppSetWindowStateResult(
            window_state=params.window_state.value,
            timestamp_utc=_now_utc(),
        )
    except BridgeError as exc:
        return build_envelope(exc)


async def get_window_state() -> AppGetWindowStateResult | ErrorEnvelope:
    """Query current window display state and visibility."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        state = await com_bridge.dispatch(com_bridge.domains.application_com.get_window_state, app)
        visible = await com_bridge.dispatch(com_bridge.domains.application_com.get_window_visible, app)
        return AppGetWindowStateResult(
            window_state=state,
            is_visible=visible,
            timestamp_utc=_now_utc(),
        )
    except BridgeError as exc:
        return build_envelope(exc)


async def quit_application(params: AppQuitInput) -> AppQuitResult | ErrorEnvelope:  # noqa: ARG001
    """Gracefully shut down ControlDesk."""
    try:
        _disallow_fixed_quit()
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        await com_bridge.dispatch(com_bridge.domains.application_com.quit_application, app)
        _log.info("ControlDesk quit command sent successfully")
        _log.info("Com connection state before disconnect: %s", conn.state)
        await com_bridge.disconnect_for_switch()
        _log.info("Com connection state after disconnect: %s", conn.state)
        return AppQuitResult(timestamp_utc=_now_utc())
    except BridgeError as exc:
        return build_envelope(exc)


async def dry_run_quit_application(
    params: AppQuitInput,
) -> DryRunPreviewResult | ErrorEnvelope:
    """Preview stop_controldesk without quitting anything.

    Checks whether the active project has unsaved changes (a safe, read-only
    COM call) and reports the impact of save_all_projects, without sending
    the quit command. Only a confirmed missing project is reported as having
    nothing to save; any other query error is returned unchanged.
    """
    from controldesk_mcp.services import project_service

    try:
        _disallow_fixed_quit()
    except BridgePreconditionError as exc:
        return build_envelope(exc)

    info_result = await project_service.project_get_info()
    if isinstance(info_result, ErrorEnvelope):
        if info_result.error_code != "BRIDGE_NO_PROJECT":
            return info_result
        return DryRunPreviewResult(
            tool="controldesk_app_stop",
            action="quit",
            target="ControlDesk",
            would_execute=True,
            current_state={"project_open": False},
            message="No project is currently open; a quit would be attempted with no project to save.",
        )
    is_modified = info_result.is_modified
    would_lose_changes = is_modified and not params.save_all_projects
    return DryRunPreviewResult(
        tool="controldesk_app_stop",
        action="quit",
        target=info_result.name,
        would_execute=True,
        current_state={"project_name": info_result.name, "is_modified": is_modified},
        message=(
            f"Project '{info_result.name}' has unsaved changes and save_all_projects=False "
            "— those changes would be discarded if the quit is attempted."
            if would_lose_changes
            else f"Project '{info_result.name}' "
            + (
                "has unsaved changes; a save and quit would be attempted."
                if is_modified
                else "has no unsaved changes; a quit would be attempted."
            )
        ),
    )


async def set_window_position(
    params: AppSetWindowPositionInput,
) -> AppSetWindowPositionResult | ErrorEnvelope:
    """Set window position and size in pixels."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        await com_bridge.dispatch(
            com_bridge.domains.application_com.set_window_position,
            app,
            params.left,
            params.top,
            params.width,
            params.height,
        )
        return AppSetWindowPositionResult(
            left=params.left,
            top=params.top,
            width=params.width,
            height=params.height,
            timestamp_utc=_now_utc(),
        )
    except BridgeError as exc:
        return build_envelope(exc)


async def set_fullscreen(params: AppSetFullscreenInput) -> AppSetFullscreenResult | ErrorEnvelope:
    """Enable or disable full-screen mode."""
    try:
        conn = com_bridge.get_connection()
        app = await com_bridge.dispatch(conn.get_app)
        await com_bridge.dispatch(com_bridge.domains.application_com.set_fullscreen, app, params.enabled)
        return AppSetFullscreenResult(
            fullscreen_enabled=params.enabled,
            timestamp_utc=_now_utc(),
        )
    except BridgeError as exc:
        return build_envelope(exc)


async def get_logs(params: AppGetLogsInput) -> AppGetLogsResult | ErrorEnvelope:
    """Return available ControlDesk application log file paths.

    This function intentionally does not depend on COM so diagnostics remain
    available even when ControlDesk is not running or has crashed.
    """
    try:
        candidate_folders: list[Path] = []
        if params.log_folder_override:
            candidate_folders.append(Path(params.log_folder_override))

        candidate_folders.extend(_discover_candidate_log_folders())
        existing_folders, rows = _collect_log_files(candidate_folders)

        # Path breaks ties so page boundaries are stable for files with equal mtimes.
        rows.sort(key=lambda item: (item["mtime"], str(item["path"])), reverse=params.newest_first)
        total_available = len(rows)
        end = params.offset + params.limit
        rows = rows[params.offset : end]

        files = [
            AppLogFileEntry(
                path=str(item["path"]),
                name=str(item["name"]),
                size_bytes=int(item["size_bytes"]),
                last_write_time_utc=_to_utc_timestamp(float(item["mtime"])),
            )
            for item in rows
        ]

        return AppGetLogsResult(
            file_pattern="ControlDesk*.log",
            searched_folders=[str(path) for path in candidate_folders],
            resolved_log_folders=[str(path) for path in existing_folders],
            files=files,
            total_found=len(files),
            offset=params.offset,
            total_available=total_available,
            has_more=end < total_available,
            next_offset=end if end < total_available else None,
            timestamp_utc=_now_utc(),
        )
    except OSError as exc:
        _log.error("Failed to enumerate ControlDesk log files (exception_type=%s)", type(exc).__name__)
        return ErrorEnvelope(
            error_code="LOG_ENUMERATION_FAILED",
            category="OPERATION",
            message="Failed to enumerate ControlDesk log files.",
            retryable=False,
            recovery_hint=(
                "Verify that the configured log folder exists and is readable, "
                "or pass log_folder_override to controldesk_app_get_logs."
            ),
        )
