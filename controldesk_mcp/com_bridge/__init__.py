"""COM bridge public API.

This is the ONLY module that code outside ``com_bridge/`` may import.

Usage:
    from controldesk_mcp.com_bridge import startup, shutdown, dispatch, get_connection, domains
    # Use domains.application_com for application-specific COM wrappers
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from controldesk_mcp.com_bridge import domains
from controldesk_mcp.com_bridge import sta_thread as _sta
from controldesk_mcp.com_bridge.connection import ComConnection, ConnectionState, is_connection_lost_error
from controldesk_mcp.com_bridge.detector import is_version_installed, normalize_user_version
from controldesk_mcp.com_bridge.errors import BridgeBusyError, BridgeTimeoutError
from controldesk_mcp.utils.logger import get_logger

__all__ = [
    "startup",
    "shutdown",
    "dispatch",
    "get_connection",
    "com_thread_status",
    "ensure_connected",
    "get_connected_version",
    "disconnect_for_switch",
    "is_version_installed",
    "normalize_user_version",
    "domains",
]

_log = get_logger(__name__)

# Single COM connection instance — only accessed on the STA thread.
_connection: ComConnection | None = None

# Timeout for dispatch() calls that do not pass their own. The server sets it
# from COM_TIMEOUT_MS at startup; the bridge itself never reads settings.
DEFAULT_TIMEOUT_MS = 8000
_default_timeout_ms = DEFAULT_TIMEOUT_MS


def get_connection() -> ComConnection:
    """Return the active :class:`ComConnection`. Raises if bridge is not started."""
    if _connection is None:
        msg = "COM bridge not started. Call startup() first."
        raise RuntimeError(msg)
    return _connection


async def startup(*, default_timeout_ms: int | None = None, fixed_process: tuple[str, int] | None = None) -> None:
    """Start the STA thread only. Fast — completes in milliseconds.

    Called from the server lifespan so ``initialize`` responds immediately.
    COM connection is deferred: ``ensure_connected()`` establishes it on the
    first ``start_controldesk`` tool call.

    Args:
        default_timeout_ms: Timeout for ``dispatch()`` calls that pass none.
            ``None`` keeps the current value.
        fixed_process: Configured ControlDesk version and process ID, if any.
    """
    global _connection, _default_timeout_ms  # noqa: PLW0603
    if default_timeout_ms is not None:
        _default_timeout_ms = default_timeout_ms
    _sta.startup()
    _connection = ComConnection(fixed_process)  # DISCONNECTED state — no COM call yet
    if fixed_process is not None:
        await _run_on_sta(_connection.pin_fixed_process)
    _log.debug("STA thread ready; COM connection deferred until first tool call")


async def ensure_connected(controldesk_version: str = "", *, attach_only: bool = False) -> bool:
    """Connect the COM bridge, launching only when attach-only is disabled.

    ``startup()`` leaves the connection in DISCONNECTED state.
    The first ``start_controldesk`` call hits this path and establishes the
    COM connection lazily.

    Returns:
        ``True`` if an instance was launched, ``False`` if attached or already connected.
    """
    global _connection  # noqa: PLW0603
    if _connection is None:
        # Bridge not started at all — start STA thread first.
        await startup()
        # Fall through: DISCONNECTED → connect below.
    if _connection.state is ConnectionState.CONNECTED and not await _run_on_sta(_connection.is_alive):
        # ControlDesk was closed since the last call: drop the dead object and connect again.
        await _run_on_sta(_connection.mark_lost)
    if _connection.state is ConnectionState.CONNECTED:
        if attach_only:
            future = _sta.get_sta_thread().submit(_connection.restrict_to_existing, controldesk_version)
            await asyncio.wrap_future(future)
        return False
    # DISCONNECTED: first connect, or ControlDesk was closed since the last call.
    future = _sta.get_sta_thread().submit(_connection.connect, controldesk_version, attach_only)
    launched: bool = await asyncio.wrap_future(future)
    return launched


def com_thread_status() -> dict[str, object]:
    """Return the COM call the STA thread is running, without making a COM call.

    ``abandoned`` is true when the call's caller timed out; until it finishes,
    new calls fail fast with ``COM_BUSY``.
    """
    try:
        return _sta.get_sta_thread().status()
    except RuntimeError:
        return {"busy": False}


def get_connected_version() -> str:
    """Return the ControlDesk version the bridge is currently connected to.

    Returns:
        Version string like ``"2026-A"``, or empty string when the bridge has
        not yet connected (DISCONNECTED state) or was never started.
    """
    if _connection is None:
        return ""
    return _connection.get_connected_version()


async def disconnect_for_switch() -> None:
    """Release the current COM connection so a different version can be started.

    This does *not* quit ControlDesk — the caller is responsible for calling
    ``quit_application`` on the COM app object before invoking this function.
    After this returns, the connection is in DISCONNECTED state and
    ``ensure_connected(new_version)`` will launch the new version.
    """
    global _connection  # noqa: PLW0603
    if _connection is not None and _connection.state is ConnectionState.CONNECTED:
        try:
            future = _sta.get_sta_thread().submit(_connection.disconnect)
            await asyncio.wrap_future(future)
        except Exception as exc:  # noqa: BLE001
            _log.warning("COM disconnect during version switch (continuing; exception_type=%s)", type(exc).__name__)


_SHUTDOWN_CLOSE_TIMEOUT_S = 5.0


async def shutdown() -> None:
    """Disconnect from ControlDesk and stop the STA thread.

    Bounded: if the COM thread is stuck, the server exits without closing the
    connection rather than hanging.
    """
    global _connection  # noqa: PLW0603
    stop_timeout_s = 5.0
    if _connection is not None:
        try:
            future = _sta.get_sta_thread().submit(_connection.close)
            await asyncio.wait_for(asyncio.wrap_future(future), timeout=_SHUTDOWN_CLOSE_TIMEOUT_S)
        except TimeoutError:
            _log.warning(
                "COM thread did not close the connection within %.1f s; exiting without closing",
                _SHUTDOWN_CLOSE_TIMEOUT_S,
            )
            stop_timeout_s = 0.0
        except Exception as exc:  # noqa: BLE001
            _log.warning("COM disconnect error (ignored on shutdown; exception_type=%s)", type(exc).__name__)
        _connection = None
    _sta.shutdown(timeout=stop_timeout_s)


async def _run_on_sta(fn: Callable[..., Any], *args: Any) -> Any:
    return await asyncio.wrap_future(_sta.get_sta_thread().submit(fn, *args))


async def _mark_lost_if_disconnected(exc: BaseException) -> None:
    """Mark the connection lost when *exc* shows ControlDesk is gone (best effort)."""
    if _connection is None or not is_connection_lost_error(exc):
        return
    try:
        await _run_on_sta(_connection.mark_lost)
    except Exception as mark_exc:  # noqa: BLE001
        _log.warning("Could not mark connection lost (exception_type=%s)", type(mark_exc).__name__)


async def dispatch(fn: Callable[..., Any], *args: Any, timeout_ms: int | None = None) -> Any:
    """Submit *fn(*args)* to the STA thread and await the result.

    The timeout covers the call's execution, not the time it waits behind
    other calls. A call that does not start within *timeout_ms* is cancelled
    before it runs.

    Args:
        fn: Callable to execute on the STA thread (typically a domain wrapper).
        *args: Arguments forwarded to *fn*.
        timeout_ms: Wall-clock timeout in milliseconds. ``None`` uses the
            default set by ``startup()`` (COM_TIMEOUT_MS, 8000 ms unless configured).

    Returns:
        The return value of *fn*.

    Raises:
        BridgeBusyError: The call did not start within *timeout_ms* and was not run.
        BridgeTimeoutError: The call started but did not finish within *timeout_ms*.
        BridgeError subclass: Any classified COM failure from *fn*.
        RuntimeError: Bridge not started.
    """
    if timeout_ms is None:
        timeout_ms = _default_timeout_ms
    sta = _sta.get_sta_thread()
    call = sta.submit(fn, *args)
    timeout_s = timeout_ms / 1000.0
    try:
        try:
            return await asyncio.wait_for(asyncio.wrap_future(call), timeout=timeout_s)
        except TimeoutError:
            pass
        if call.cancel():
            blocker = sta.status()
            running = f" ({blocker['operation']}, running for {blocker['running_ms']} ms)" if blocker["busy"] else ""
            raise BridgeBusyError(
                f"COM call was not started: the COM thread stayed busy with an earlier call{running} "
                f"for the whole {timeout_ms} ms timeout"
            ) from None
        # The call started while waiting; give it the rest of its own execution budget.
        remaining_s = timeout_s - call.running_for_s()
        if remaining_s > 0:
            try:
                return await asyncio.wait_for(asyncio.wrap_future(call), timeout=remaining_s)
            except TimeoutError:
                pass
        elif call.done():
            return call.result()
        sta.abandon(call)
        raise BridgeTimeoutError(f"COM call timed out after {timeout_ms} ms") from None
    except (BridgeTimeoutError, BridgeBusyError):
        raise
    except Exception as exc:
        await _mark_lost_if_disconnected(exc)
        raise
