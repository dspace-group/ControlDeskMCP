"""Unit tests for controldesk_mcp.com_bridge (public __init__ API)."""

from __future__ import annotations

import asyncio
import concurrent.futures
from unittest.mock import MagicMock, patch

import pytest

import controldesk_mcp.com_bridge as bridge
from controldesk_mcp.com_bridge import dispatch, ensure_connected, get_connection, shutdown, startup
from controldesk_mcp.com_bridge.connection import ComConnection, ConnectionState
from controldesk_mcp.com_bridge.errors import BridgeConnectionError, BridgeOperationError, BridgeTimeoutError
from controldesk_mcp.com_bridge.sta_thread import StaCall


class _InlineSta:
    """Stand-in STA thread that runs each submitted call immediately."""

    def submit(self, fn, *args):  # noqa: ANN001, ANN202
        future: concurrent.futures.Future = concurrent.futures.Future()
        try:
            future.set_result(fn(*args))
        except Exception as exc:  # noqa: BLE001
            future.set_exception(exc)
        return future


@pytest.fixture(autouse=True)
def _reset_bridge():
    """Reset the module-level singletons before and after each test."""
    bridge._connection = None
    bridge._default_timeout_ms = bridge.DEFAULT_TIMEOUT_MS
    import controldesk_mcp.com_bridge.sta_thread as _sta

    _sta._sta_thread = None
    yield
    bridge._connection = None
    bridge._default_timeout_ms = bridge.DEFAULT_TIMEOUT_MS
    _sta._sta_thread = None


class TestGetConnection:
    def test_raises_when_not_started(self) -> None:
        with pytest.raises(RuntimeError, match="startup"):
            get_connection()

    def test_returns_connection_after_startup(self) -> None:
        bridge._connection = MagicMock()
        assert get_connection() is bridge._connection


class TestStartupShutdown:
    @pytest.mark.asyncio
    async def test_startup_only_starts_sta_thread(self) -> None:
        """startup must NOT call connect — keeps lifespan fast."""
        with patch("controldesk_mcp.com_bridge.sta_thread.startup") as mock_sta_start:
            await startup()
        mock_sta_start.assert_called_once()
        # Connection object created but in DISCONNECTED state — no COM call yet.
        assert bridge._connection is not None
        assert bridge._connection.state is ConnectionState.DISCONNECTED

    @pytest.mark.asyncio
    async def test_ensure_connected_connects_when_disconnected(self) -> None:
        """After startup the connection is DISCONNECTED; ensure_connected must connect."""
        future: concurrent.futures.Future[bool] = concurrent.futures.Future()
        future.set_result(True)

        with (
            patch("controldesk_mcp.com_bridge.sta_thread.startup"),
            patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread") as mock_get_sta,
        ):
            mock_sta_thread = MagicMock()
            mock_sta_thread.submit.return_value = future
            mock_get_sta.return_value = mock_sta_thread

            await startup()
            newly = await ensure_connected()

        assert newly is True

    @pytest.mark.asyncio
    async def test_ensure_connected_returns_false_when_already_connected(self) -> None:
        conn = MagicMock()
        conn.state = ConnectionState.CONNECTED
        conn.is_alive.return_value = True
        bridge._connection = conn
        with patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread", return_value=_InlineSta()):
            newly = await ensure_connected()
        assert newly is False
        conn.connect.assert_not_called()

    @pytest.mark.asyncio
    async def test_ensure_connected_reconnects_when_controldesk_was_closed(self) -> None:
        conn = ComConnection()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        conn._app._oleobj_.GetTypeInfoCount.side_effect = Exception(-2147023174, "RPC server unavailable")
        bridge._connection = conn
        new_app = MagicMock()

        with (
            patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread", return_value=_InlineSta()),
            patch("controldesk_mcp.com_bridge.connection.resolve_prog_id", return_value="CD.App.2026-A"),
            patch.object(conn, "_dispatch", return_value=(new_app, False)) as connect_dispatch,
        ):
            newly = await ensure_connected()

        assert newly is False
        connect_dispatch.assert_called_once()
        assert conn.state is ConnectionState.CONNECTED
        assert conn._app is new_app

    @pytest.mark.asyncio
    @pytest.mark.parametrize("connected", [False, True])
    async def test_ensure_connected_propagates_attach_only(self, connected: bool) -> None:
        conn = MagicMock()
        conn.state = ConnectionState.CONNECTED if connected else ConnectionState.DISCONNECTED
        conn.is_alive.return_value = True
        conn.connect.return_value = False
        bridge._connection = conn
        sta = _InlineSta()

        with patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread", return_value=sta):
            assert await ensure_connected("2026-B", attach_only=True) is False

        if connected:
            conn.restrict_to_existing.assert_called_once_with("2026-B")
            conn.connect.assert_not_called()
        else:
            conn.connect.assert_called_once_with("2026-B", True)

    @pytest.mark.asyncio
    async def test_shutdown_clears_connection(self) -> None:
        bridge._connection = MagicMock()
        future: concurrent.futures.Future[None] = concurrent.futures.Future()
        future.set_result(None)

        with patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread") as mock_get_sta:
            mock_sta_thread = MagicMock()
            mock_sta_thread.submit.return_value = future
            mock_get_sta.return_value = mock_sta_thread
            with patch("controldesk_mcp.com_bridge.sta_thread.shutdown"):
                await shutdown()

        assert bridge._connection is None

    @pytest.mark.asyncio
    async def test_shutdown_does_not_wait_forever_for_a_stuck_com_thread(self) -> None:
        bridge._connection = MagicMock()
        never_done: concurrent.futures.Future[None] = concurrent.futures.Future()

        with (
            patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread") as mock_get_sta,
            patch.object(bridge, "_SHUTDOWN_CLOSE_TIMEOUT_S", 0.05),
            patch("controldesk_mcp.com_bridge.sta_thread.shutdown") as mock_sta_shutdown,
        ):
            mock_get_sta.return_value.submit.return_value = never_done
            await asyncio.wait_for(shutdown(), timeout=2)

        assert bridge._connection is None
        mock_sta_shutdown.assert_called_once_with(timeout=0.0)

    @pytest.mark.asyncio
    async def test_shutdown_is_safe_when_not_started(self) -> None:
        with patch("controldesk_mcp.com_bridge.sta_thread.shutdown"):
            await shutdown()  # must not raise


class TestDispatch:
    @pytest.mark.asyncio
    async def test_dispatch_returns_function_result(self) -> None:
        fn = lambda x: x * 2  # noqa: E731
        future: concurrent.futures.Future[int] = concurrent.futures.Future()
        future.set_result(84)

        with patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread") as mock_get_sta:
            mock_sta = MagicMock()
            mock_sta.submit.return_value = future
            mock_get_sta.return_value = mock_sta
            result = await dispatch(fn, 42)

        assert result == 84

    @pytest.mark.asyncio
    async def test_dispatch_raises_timeout(self) -> None:
        call = StaCall()
        call.mark_started()  # running, never finishes

        with patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread") as mock_get_sta:
            mock_sta = MagicMock()
            mock_sta.submit.return_value = call
            mock_get_sta.return_value = mock_sta

            with pytest.raises(BridgeTimeoutError):
                await dispatch(lambda: None, timeout_ms=1)

    @pytest.mark.asyncio
    async def test_dispatch_marks_connection_lost_on_disconnect_error(self) -> None:
        conn = ComConnection()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        bridge._connection = conn

        def _call() -> None:
            raise BridgeConnectionError("gone", hresult=0x80010108)

        with patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread", return_value=_InlineSta()):
            with pytest.raises(BridgeConnectionError):
                await dispatch(_call)

        assert conn.state is ConnectionState.DISCONNECTED
        assert conn._app is None

    @pytest.mark.asyncio
    async def test_dispatch_keeps_connection_on_other_errors(self) -> None:
        conn = ComConnection()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        bridge._connection = conn

        def _call() -> None:
            raise BridgeOperationError("bad argument")

        with patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread", return_value=_InlineSta()):
            with pytest.raises(BridgeOperationError):
                await dispatch(_call)

        assert conn.state is ConnectionState.CONNECTED

    @pytest.mark.asyncio
    async def test_dispatch_uses_default_set_by_startup(self) -> None:
        call = StaCall()
        call.mark_started()

        with (
            patch("controldesk_mcp.com_bridge.sta_thread.startup"),
            patch("controldesk_mcp.com_bridge.sta_thread.get_sta_thread") as mock_get_sta,
        ):
            await startup(default_timeout_ms=1)
            mock_get_sta.return_value.submit.return_value = call

            with pytest.raises(BridgeTimeoutError, match="after 1 ms"):
                await dispatch(lambda: None)

    @pytest.mark.asyncio
    async def test_startup_without_timeout_keeps_current_default(self) -> None:
        with patch("controldesk_mcp.com_bridge.sta_thread.startup"):
            await startup(default_timeout_ms=1234)
            await startup()

        assert bridge._default_timeout_ms == 1234


class TestDomainsImport:
    def test_application_com_accessible_via_domains(self) -> None:
        """domains.application_com must be importable — catches the missing __init__ import."""
        from controldesk_mcp.com_bridge import domains

        assert hasattr(domains, "application_com"), (
            "domains.application_com is not exported from com_bridge/domains/__init__.py"
        )

    def test_application_com_has_expected_callables(self) -> None:
        from controldesk_mcp.com_bridge.domains import application_com

        for name in ("get_version", "show_window", "quit_application", "set_window_state"):
            assert callable(getattr(application_com, name, None)), f"application_com.{name} is missing or not callable"
