"""COM wrappers for the ControlDesk IXaApplication interface.

All functions must be called on the STA thread via com_bridge.dispatch().
"""

from __future__ import annotations

import time
from typing import Any

from controldesk_mcp.com_bridge.detector import registered_versioned_prog_ids
from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeOperationError, BridgePreconditionError, BridgeTimeoutError

# HRESULTs that mean the COM server process is alive but not yet ready.
_STARTUP_HRESULTS: frozenset[int] = frozenset(
    [
        0x800706BA,  # RPC_S_SERVER_UNAVAILABLE — process started, COM not ready
        0x80010108,  # RPC_E_DISCONNECTED       — transient during init
    ]
)
_POLL_INTERVAL_S: float = 0.5

# ControlDesk IXaMainWindow.State COM enum integer values.
# Known limitation: on ControlDesk 2026-A writing State=2 (Maximized) is
# silently coerced by the COM server to 1 (Minimized).  Only Normal (0) and
# Minimized (1) reliably round-trip via COM on this version.  The enum
# mapping is kept complete for forward compatibility with other versions.
_WINDOW_STATE_TO_INT: dict[str, int] = {
    "Normal": 0,
    "Minimized": 1,
    "Maximized": 2,
    "Hidden": 3,
}
_INT_TO_WINDOW_STATE: dict[int, str] = {v: k for k, v in _WINDOW_STATE_TO_INT.items()}
_STATE_INT_MAXIMIZED: int = 2


def get_running_versions() -> list[str]:
    """Return every registered ControlDesk version currently in the COM ROT, newest first.

    This performs read-only ``GetActiveObject`` lookups and never dispatches a
    COM server, so it is safe to use when the bridge itself is disconnected.
    """
    try:
        import win32com.client  # noqa: PLC0415
    except ImportError as exc:
        raise BridgeOperationError("pywin32 is required to detect running ControlDesk instances.") from exc

    running: list[str] = []
    for prog_id in registered_versioned_prog_ids():
        try:
            win32com.client.GetActiveObject(prog_id)
        except Exception as exc:  # noqa: BLE001
            raw_hresult = exc.args[0] if exc.args else None
            hresult = raw_hresult & 0xFFFFFFFF if isinstance(raw_hresult, int) else None
            if hresult == 0x800401E3:  # MK_E_UNAVAILABLE: no running object registered
                continue
            raise map_com_error(exc, interface="IApplication", method="GetActiveObject") from exc
        running.append(prog_id.rsplit(".", maxsplit=1)[-1].upper())
    return running


def get_running_version() -> str:
    """Return the newest registered ControlDesk version currently running, or an empty string."""
    running = get_running_versions()
    return running[0] if running else ""


def get_version(app: Any) -> str:
    """Return the ControlDesk version string."""
    try:
        return str(app.Version)
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="Version") from exc


def is_experiment_open(app: Any) -> bool:
    """Return True if ControlDesk has an active experiment open."""
    try:
        return app.ActiveExperiment is not None
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="ActiveExperiment") from exc


def show_window(app: Any, timeout_s: float = 30.0) -> None:
    """Make the ControlDesk main window visible.

    Polls until the ``IXaMainWindow`` COM object is ready, then sets ``Visible=True``.
    This handles the race between ``Dispatch()`` returning and ControlDesk completing
    its internal startup — the window COM object may not exist for several seconds.

    Retries only on transient startup HRESULTs; fails fast on any other error.
    Blocks the STA thread — do not call from asyncio directly.
    """
    deadline = time.monotonic() + timeout_s
    last_exc: Exception | None = None

    while time.monotonic() < deadline:
        try:
            app.MainWindow.Visible = True
            return  # success
        except Exception as exc:  # noqa: BLE001
            raw = exc.args[0] if exc.args else None
            hresult = (raw & 0xFFFFFFFF) if isinstance(raw, int) else None
            if hresult not in _STARTUP_HRESULTS:
                # Not a startup-race error — fail immediately
                raise map_com_error(exc, interface="IXaMainWindow", method="Visible") from exc
            last_exc = exc
            time.sleep(_POLL_INTERVAL_S)

    raise BridgeTimeoutError(
        f"ControlDesk window did not become ready within {timeout_s:.0f}s. "
        "Ensure ControlDesk is installed and not blocked by a dialog.",
        recovery_hint="Increase COM_LAUNCH_TIMEOUT_MS or check ControlDesk installation.",
    ) from last_exc


def quit_application(app: Any) -> None:
    """Send the Quit command to ControlDesk.

    ControlDesk will close after this call. The COM connection will become
    stale — the caller must handle subsequent disconnection errors.
    """
    try:
        app.Quit()
    except Exception as exc:
        raise map_com_error(exc, interface="IXaApplication", method="Quit") from exc


# ── IXaMainWindow wrappers ────────────────────────────────────────────────────


def set_window_visible(app: Any, visible: bool) -> None:
    """Set the main window visibility (``app.MainWindow.Visible``)."""
    try:
        app.MainWindow.Visible = visible
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMainWindow", method="Visible") from exc


def get_window_visible(app: Any) -> bool:
    """Return the current main window visibility (``app.MainWindow.Visible``)."""
    try:
        visible = app.MainWindow.Visible
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMainWindow", method="Visible") from exc

    if isinstance(visible, bool):
        return visible
    if type(visible) is int and visible in (0, 1, -1):
        return visible != 0
    raise BridgeOperationError(
        f"Unrecognized main window visibility value: {visible!r}; expected a Boolean.",
        error_code="WINDOW_VISIBILITY_UNKNOWN",
        recovery_hint="Inspect the main window in ControlDesk before performing dependent operations.",
    )


def set_window_state(app: Any, state: str) -> None:
    """Set the main window display state (``app.MainWindow.State``).

    *state* must be one of: ``"Normal"``, ``"Maximized"``, ``"Minimized"``,
    or ``"Hidden"``. The string is converted to the COM integer enum value
    before assignment — ControlDesk rejects string values with DISP_E_TYPEMISMATCH.
    """
    state_int = _WINDOW_STATE_TO_INT.get(state)
    if state_int is None:
        raise BridgePreconditionError(
            f"Unknown window state '{state}'. Use one of: Normal, Maximized, Minimized, Hidden.",
            error_code="BRIDGE_INVALID_ARGUMENT",
            recovery_hint="Pass one of: 'Normal', 'Maximized', 'Minimized', 'Hidden'.",
        )
    try:
        app.MainWindow.State = state_int
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMainWindow", method="State") from exc


def get_window_state(app: Any) -> str:
    """Return the current main window display state as a string.

    COM returns an integer enum value; this function maps it back to the
    human-readable string (``"Normal"``, ``"Maximized"``, etc.).
    """
    try:
        raw = app.MainWindow.State
        return _INT_TO_WINDOW_STATE.get(int(raw), str(raw))
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMainWindow", method="State") from exc


def set_window_position(app: Any, left: int, top: int, width: int, height: int) -> None:
    """Set the main window geometry (position and size) in pixels.

    Raises :class:`BridgePreconditionError` if the window is maximized or in
    full-screen mode — ControlDesk rejects geometry changes in those states.
    Call ``app_set_window_state('Normal')`` and ``app_set_fullscreen(False)``
    first.
    """
    try:
        raw_state = int(app.MainWindow.State)
        is_fullscreen = bool(app.MainWindow.FullScreenModeEnabled)
    except Exception:  # noqa: BLE001
        raw_state = 0
        is_fullscreen = False

    if raw_state == _STATE_INT_MAXIMIZED or is_fullscreen:
        raise BridgePreconditionError(
            "Cannot set window position: window is maximized or in full-screen mode.",
            error_code="BRIDGE_WINDOW_NOT_NORMAL",
            recovery_hint=(
                "Call controldesk_app_window_manage with action='set_state', window_state='Normal' and "
                "controldesk_app_window_manage with action='set_fullscreen', enabled=False before setting the position."
            ),
        )
    try:
        app.MainWindow.Left = left
        app.MainWindow.Top = top
        app.MainWindow.Width = width
        app.MainWindow.Height = height
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMainWindow", method="Position") from exc


def set_fullscreen(app: Any, enabled: bool) -> None:
    """Enable or disable full-screen mode (``app.MainWindow.FullScreenModeEnabled``)."""
    try:
        app.MainWindow.FullScreenModeEnabled = enabled
    except Exception as exc:
        raise map_com_error(exc, interface="IXaMainWindow", method="FullScreenModeEnabled") from exc
