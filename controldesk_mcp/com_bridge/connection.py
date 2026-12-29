"""COM connection lifecycle — connect, disconnect, health.

Must only be used from the STA thread.

Connection state machine:
    DISCONNECTED ──connect()──► CONNECTED
         ▲                           │
         │                           │ a call fails with a connection-lost
         │                           │ HRESULT, or is_alive() is False
         └───────── mark_lost() ◄────┘

    The bridge does not reconnect or retry on its own, because COM calls are
    not safe to repeat in general; controldesk_app_start_or_attach connects again.
"""

from __future__ import annotations

import re
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

from controldesk_mcp.com_bridge.detector import resolve_prog_id
from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeConnectionError, BridgeError, BridgePreconditionError
from controldesk_mcp.utils.logger import get_logger

if TYPE_CHECKING:
    from pywintypes import PyHANDLE

_log = get_logger(__name__)

# HRESULTs meaning the ControlDesk process or its COM server is gone. After one
# of these the application object is dead and must be acquired again.
CONNECTION_LOST_HRESULTS: frozenset[int] = frozenset(
    {
        0x80010007,  # RPC_E_SERVER_DIED
        0x80010012,  # RPC_E_SERVER_DIED_DNE
        0x80010108,  # RPC_E_DISCONNECTED
        0x800706BA,  # RPC_S_SERVER_UNAVAILABLE
        0x800706BE,  # RPC_S_CALL_FAILED
    }
)


def _hresult_of(exc: BaseException) -> int | None:
    hresult = getattr(exc, "hresult", None)
    if isinstance(hresult, int):
        return hresult & 0xFFFFFFFF
    raw = exc.args[0] if exc.args else None
    if isinstance(raw, int):
        return raw & 0xFFFFFFFF
    return None


def is_connection_lost_error(exc: BaseException) -> bool:
    """Return True if *exc* (or the exception it was raised from) means ControlDesk is gone."""
    for candidate in (exc, exc.__cause__):
        if candidate is not None and _hresult_of(candidate) in CONNECTION_LOST_HRESULTS:
            return True
    return False


class ConnectionState(Enum):
    DISCONNECTED = auto()
    CONNECTED = auto()


class ComConnection:
    """Owns the root ControlDesk COM application object.

    All methods must be called exclusively from the STA thread.
    """

    def __init__(self, fixed_process: tuple[str, int] | None = None) -> None:
        self._state = ConnectionState.DISCONNECTED
        self._app: Any = None
        self._prog_id: str = ""
        self._fixed_process = fixed_process
        self._process_handle: PyHANDLE | None = None

    def pin_fixed_process(self) -> None:
        """Hold a handle to the configured process before accepting tool calls."""
        import win32api  # noqa: PLC0415
        import win32con  # noqa: PLC0415
        from pywintypes import error  # noqa: PLC0415

        assert self._fixed_process is not None
        _, pid = self._fixed_process
        try:
            self._process_handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
        except error as exc:
            _log.warning("Cannot pin configured ControlDesk process %s (winerror=%s)", pid, exc.winerror)

    def _require_fixed_process(self) -> None:
        import win32event  # noqa: PLC0415
        from pywintypes import error  # noqa: PLC0415

        assert self._fixed_process is not None
        _, pid = self._fixed_process
        hint = "Verify CONTROLDESK_PROCESS_ID and restart only the MCP server with the intended running process."
        if self._process_handle is None:
            raise BridgeConnectionError(
                f"The MCP server could not pin Windows process {pid} at startup.",
                error_code="COM_FIXED_TARGET_UNAVAILABLE",
                recovery_hint=hint,
            )
        try:
            status = win32event.WaitForSingleObject(self._process_handle, 0)
        except error as exc:
            raise BridgeConnectionError(
                f"Could not verify Windows process {pid} (Win32 error {exc.winerror}).",
                error_code="COM_FIXED_TARGET_UNAVAILABLE",
                recovery_hint=hint,
            ) from exc
        if status != win32event.WAIT_TIMEOUT:
            self.mark_lost()
            raise BridgeConnectionError(
                f"The pinned ControlDesk process {pid} is no longer running.",
                error_code="COM_FIXED_TARGET_UNAVAILABLE",
                recovery_hint=hint,
            )

    def attach_fixed_process(self, preview: bool = False) -> None:
        """Verify the running COM object against the pinned process; never launch."""
        import win32process  # noqa: PLC0415
        from pywintypes import error  # noqa: PLC0415

        assert self._fixed_process is not None
        version, expected_pid = self._fixed_process
        self._require_fixed_process()
        if self.is_alive():
            return  # The held COM object was already verified against the same process handle.
        self.mark_lost()
        prog_id = resolve_prog_id(version)
        app, _ = self._dispatch(prog_id, attach_only=True)
        try:
            handle = app.MainWindow.WindowHandle
        except Exception as exc:
            raise map_com_error(exc, interface="IXaMainWindow", method="WindowHandle") from exc
        try:
            if type(handle) is not int or handle == 0:
                raise ValueError("No usable main window handle")
            _, actual_pid = win32process.GetWindowThreadProcessId(handle & 0xFFFFFFFF)
        except (ValueError, error) as exc:
            raise BridgeConnectionError(
                "Could not verify the process owning the registered ControlDesk COM object.",
                error_code="COM_FIXED_TARGET_UNAVAILABLE",
                recovery_hint="Wait for ControlDesk to finish starting and check its main window before trying again.",
            ) from exc
        self._require_fixed_process()
        if actual_pid != expected_pid:
            raise BridgeConnectionError(
                f"ControlDesk {version} is registered to process {actual_pid}, not pinned process {expected_pid}.",
                error_code="COM_FIXED_TARGET_MISMATCH",
                recovery_hint=(
                    "Verify the registered instance. Restart only the MCP server with the intended process ID."
                ),
            )
        if not preview:
            self._prog_id = prog_id
            self._app = app
            self._state = ConnectionState.CONNECTED
            _log.info("Attached to pinned ControlDesk %s (pid=%s)", version, expected_pid)

    # ── Public API ─────────────────────────────────────────────────────────────

    def connect(self, controldesk_version: str = "", attach_only: bool = False) -> bool:
        """Resolve a ProgID and attach, optionally allowing a new instance to launch.

        Returns:
            ``True`` if a new ControlDesk instance was launched,
            ``False`` if an already-running instance was attached.
        """
        if self._fixed_process is not None:
            raise BridgePreconditionError(
                "A pinned server cannot launch or select another ControlDesk instance.",
                error_code="APP_FIXED_TARGET_CONFLICT",
                recovery_hint="Use the configured target or change the MCP server configuration and restart it.",
            )
        prog_id = resolve_prog_id(controldesk_version)
        _log.info("Connecting to ControlDesk via '%s'", prog_id)
        self._prog_id = prog_id
        self._app, launched = self._dispatch(prog_id, attach_only)
        self._state = ConnectionState.CONNECTED
        action = "launched" if launched else "attached to running"
        _log.info("%s ControlDesk ('%s')", action, prog_id)
        return launched

    def restrict_to_existing(self, controldesk_version: str = "") -> None:
        """Check that the existing connection can serve an attach-only request for *controldesk_version*."""
        if self._state is not ConnectionState.CONNECTED:
            raise BridgeConnectionError("ControlDesk disconnected before attach-only mode could be applied.")
        connected_version = self.get_connected_version()
        if controldesk_version and connected_version.upper() != controldesk_version.upper():
            raise BridgePreconditionError(
                f"The connected ControlDesk version is {connected_version or 'unknown'}; "
                f"attach-only cannot use the requested version {controldesk_version}.",
                error_code="APP_ATTACH_ONLY_VERSION_CONFLICT",
                recovery_hint="Reload only the MCP server to release its connection, then retry attach-only.",
            )

    def disconnect(self) -> None:
        """Release the COM application object."""
        self._release()
        self._state = ConnectionState.DISCONNECTED
        _log.info("Disconnected from ControlDesk")

    def close(self) -> None:
        """Release the COM reference and the process handle on server shutdown."""
        self.disconnect()
        if self._process_handle is not None:
            self._process_handle.Close()
            self._process_handle = None

    def mark_lost(self) -> None:
        """Drop a connection whose ControlDesk process is gone.

        The next ``connect()`` acquires a fresh application object. Does
        nothing unless the state is CONNECTED.
        """
        if self._state is not ConnectionState.CONNECTED:
            return
        self._release()
        self._state = ConnectionState.DISCONNECTED
        _log.warning("ControlDesk connection lost; marked DISCONNECTED")

    def is_alive(self) -> bool:
        """Return True if the application object still answers a cheap COM call."""
        if self._state is not ConnectionState.CONNECTED or self._app is None:
            return False
        try:
            self._app._oleobj_.GetTypeInfoCount()
        except Exception as exc:  # noqa: BLE001
            _log.info("ControlDesk liveness check failed (exception_type=%s)", type(exc).__name__)
            return False
        return True

    def get_app(self) -> Any:
        """Return the COM application object. Raises if not connected."""
        if self._fixed_process is not None:
            self._require_fixed_process()
        if self._state is not ConnectionState.CONNECTED or self._app is None:
            raise BridgeConnectionError(
                f"Not connected to ControlDesk (state={self._state.name}).",
                recovery_hint="Call controldesk_app_start_or_attach to connect to ControlDesk, then retry this call.",
            )
        return self._app

    def health(self) -> dict[str, object]:
        """Return connection health summary (safe to call from any state)."""
        result: dict[str, object] = {
            "connected": self._state is ConnectionState.CONNECTED,
            "state": self._state.name,
            "prog_id": self._prog_id,
        }
        if self._fixed_process is not None:
            version, pid = self._fixed_process
            result.update({"fixed_version": version, "fixed_process_id": pid})
        return result

    def get_connected_version(self) -> str:
        """Return the user-facing version for the active connection.

        Extracts the ``YYYY-L`` token from the stored ProgID so callers
        never need to parse ProgIDs themselves.

        Returns:
            Version string like ``"2026-A"``, or empty string when
            not connected or the ProgID does not contain a version token.
        """
        if self._state is not ConnectionState.CONNECTED or self._app is None or not self._prog_id:
            return ""
        m = re.search(r"(\d{4}-[A-Za-z])$", self._prog_id)
        return m.group(1).upper() if m else ""

    @property
    def state(self) -> ConnectionState:
        return self._state

    # ── Private helpers ────────────────────────────────────────────────────────

    def _dispatch(self, prog_id: str, attach_only: bool = False) -> tuple[Any, bool]:
        """Attach to a running instance, or launch only when attach-only is disabled.

        Returns:
            ``(app_object, launched)`` — *launched* is ``True`` when a new
            instance was started, ``False`` when an existing one was found.
        """
        try:
            import win32com.client  # noqa: PLC0415

            try:
                app = win32com.client.GetActiveObject(prog_id)
                return app, False  # already running — attached
            except Exception as exc:  # noqa: BLE001
                if attach_only:
                    raw = exc.args[0] if exc.args else None
                    hresult = raw & 0xFFFFFFFF if isinstance(raw, int) else None
                    if hresult == 0x800401E3:
                        error = BridgeConnectionError(
                            f"No running ControlDesk COM object is available for '{prog_id}'.",
                            error_code="COM_ACTIVE_OBJECT_UNAVAILABLE",
                            retryable=False,
                            recovery_hint=(
                                "The requested ControlDesk version is not running. To launch it, ask the user, "
                                "then call controldesk_app_start_or_attach with attach_only=False; or start it "
                                "manually and retry with attach_only=True. No instance was launched."
                            ),
                            hresult=hresult,
                        )
                        error.com_interface = "IApplication"
                        error.com_method = "GetActiveObject"
                        raise error from exc
                    raise map_com_error(exc, interface="IApplication", method="GetActiveObject") from exc

            app = win32com.client.Dispatch(prog_id)
            return app, True
        except BridgeError:
            raise
        except Exception as exc:
            method = "GetActiveObject" if attach_only else "Dispatch"
            raise map_com_error(exc, interface="IApplication", method=method) from exc

    def _release(self) -> None:
        """Release the COM application reference."""
        if self._app is not None:
            try:
                del self._app
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._app = None
