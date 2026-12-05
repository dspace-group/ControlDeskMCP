"""COM connection lifecycle — connect, disconnect, health, reconnect.

Must only be used from the STA thread.

Connection state machine:
    DISCONNECTED ──connect()──► CONNECTED
         ▲                           │
         │                           │ a call fails with a connection-lost
         │                           │ HRESULT, or is_alive() is False
         └───────── mark_lost() ◄────┘

    reconnect() (RECONNECTING → CONNECTED, or FAILED after max_retries)
    is kept for callers that want automatic retries; the bridge itself
    does not retry, because COM calls are not safe to repeat in general.
"""

from __future__ import annotations

import re
from enum import Enum, auto
from typing import Any

from controldesk_mcp.com_bridge.detector import resolve_prog_id
from controldesk_mcp.com_bridge.error_handling.hresult import map_com_error
from controldesk_mcp.com_bridge.errors import BridgeConnectionError, BridgeError, BridgePreconditionError
from controldesk_mcp.utils.logger import get_logger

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
    RECONNECTING = auto()
    FAILED = auto()


class ComConnection:
    """Owns the root ControlDesk COM application object.

    All methods must be called exclusively from the STA thread.
    """

    def __init__(self, max_retries: int = 3) -> None:
        self._max_retries = max_retries
        self._state = ConnectionState.DISCONNECTED
        self._app: Any = None
        self._prog_id: str = ""
        self._attach_only = False

    # ── Public API ─────────────────────────────────────────────────────────────

    def connect(self, controldesk_version: str = "", attach_only: bool = False) -> bool:
        """Resolve a ProgID and attach, optionally allowing a new instance to launch.

        Returns:
            ``True`` if a new ControlDesk instance was launched,
            ``False`` if an already-running instance was attached.
        """
        prog_id = resolve_prog_id(controldesk_version)
        _log.info("Connecting to ControlDesk via '%s'", prog_id)
        self._prog_id = prog_id
        self._attach_only = attach_only
        self._app, launched = self._dispatch(prog_id, attach_only)
        self._state = ConnectionState.CONNECTED
        action = "launched" if launched else "attached to running"
        _log.info("%s ControlDesk ('%s')", action, prog_id)
        return launched

    def restrict_to_existing(self, controldesk_version: str = "") -> None:
        """Prevent future reconnects from launching after reusing a connection."""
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
        self._attach_only = True

    def disconnect(self) -> None:
        """Release the COM application object."""
        self._release()
        self._state = ConnectionState.DISCONNECTED
        _log.info("Disconnected from ControlDesk")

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

    def reconnect(self) -> None:
        """Attempt to re-establish a lost connection."""
        self._state = ConnectionState.RECONNECTING
        last_exc: Exception | None = None
        for attempt in range(1, self._max_retries + 1):
            try:
                _log.info("Reconnect attempt %d/%d", attempt, self._max_retries)
                self._release()
                self._app, _ = self._dispatch(self._prog_id, self._attach_only)
                self._state = ConnectionState.CONNECTED
                _log.info("Reconnected to ControlDesk")
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
        self._state = ConnectionState.FAILED
        msg = f"Reconnection failed after {self._max_retries} attempts"
        raise BridgeConnectionError(msg) from last_exc

    def get_app(self) -> Any:
        """Return the COM application object. Raises if not connected."""
        if self._state is not ConnectionState.CONNECTED or self._app is None:
            raise BridgeConnectionError(
                f"Not connected to ControlDesk (state={self._state.name}).",
                recovery_hint="Call controldesk_app_start_or_attach to connect to ControlDesk, then retry this call.",
            )
        return self._app

    def health(self) -> dict[str, object]:
        """Return connection health summary (safe to call from any state)."""
        return {
            "connected": self._state is ConnectionState.CONNECTED,
            "state": self._state.name,
            "prog_id": self._prog_id,
        }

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
                                "Ensure the requested ControlDesk version is running and registered, "
                                "then retry with attach_only=True. No instance was launched."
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
