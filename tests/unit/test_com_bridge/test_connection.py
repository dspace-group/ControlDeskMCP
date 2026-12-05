"""Unit tests for controldesk_mcp.com_bridge.connection."""

from __future__ import annotations

import sys
from types import ModuleType
from unittest.mock import MagicMock, patch

import pytest

from controldesk_mcp.com_bridge.connection import ComConnection, ConnectionState, is_connection_lost_error
from controldesk_mcp.com_bridge.errors import BridgeConnectionError, BridgeError


class _FakeWin32Client(ModuleType):
    def __init__(self) -> None:
        super().__init__("win32com.client")
        self.GetActiveObject = MagicMock()
        self.Dispatch = MagicMock()


@pytest.fixture
def fake_win32_client():
    client = _FakeWin32Client()
    package = ModuleType("win32com")
    setattr(package, "client", client)
    with patch.dict(sys.modules, {"win32com": package, "win32com.client": client}):
        yield client


class TestComConnection:
    def _make(self, max_retries: int = 3) -> ComConnection:
        return ComConnection(max_retries=max_retries)

    # ── connect ────────────────────────────────────────────────────────────────

    def test_connect_sets_state_connected(self) -> None:
        conn = self._make()
        mock_app = MagicMock()
        with patch.object(conn, "_dispatch", return_value=(mock_app, True)):
            with patch("controldesk_mcp.com_bridge.connection.resolve_prog_id", return_value="CD.App"):
                launched = conn.connect("")  # empty = auto-detect
        assert conn.state is ConnectionState.CONNECTED
        assert conn._prog_id == "CD.App"
        assert conn._app is mock_app
        assert launched is True

    def test_connect_raises_cd_error_on_dispatch_failure(self) -> None:
        conn = self._make()
        with patch.object(conn, "_dispatch", side_effect=BridgeConnectionError("fail")):
            with patch("controldesk_mcp.com_bridge.connection.resolve_prog_id", return_value="CD.App"):
                with pytest.raises(BridgeConnectionError):
                    conn.connect("")

    def test_attach_only_connects_to_running_object_without_launching(
        self, fake_win32_client: _FakeWin32Client
    ) -> None:
        conn = self._make()
        app = MagicMock()
        fake_win32_client.GetActiveObject.return_value = app

        assert conn.connect("2026-B", attach_only=True) is False

        assert conn.get_app() is app
        fake_win32_client.GetActiveObject.assert_called_once_with("ControlDeskNG.Application.2026-B")
        fake_win32_client.Dispatch.assert_not_called()

    @pytest.mark.parametrize(
        ("error", "error_code"),
        [
            (Exception(-2147221021, "Object unavailable"), "COM_ACTIVE_OBJECT_UNAVAILABLE"),
            (Exception(-2147312566, "Type library cannot be loaded"), "COM_TYPE_LIBRARY_UNAVAILABLE"),
        ],
    )
    def test_attach_only_lookup_failure_never_launches(
        self, fake_win32_client: _FakeWin32Client, error: Exception, error_code: str
    ) -> None:
        conn = self._make()
        fake_win32_client.GetActiveObject.side_effect = error

        with pytest.raises(BridgeError) as caught:
            conn.connect("2026-B", attach_only=True)

        assert caught.value.error_code == error_code
        assert caught.value.com_method == "GetActiveObject"
        assert conn.state is ConnectionState.DISCONNECTED
        fake_win32_client.Dispatch.assert_not_called()

    def test_normal_connect_still_launches_when_running_object_is_unavailable(
        self, fake_win32_client: _FakeWin32Client
    ) -> None:
        conn = self._make()
        app = MagicMock()
        fake_win32_client.GetActiveObject.side_effect = Exception(-2147221021, "Object unavailable")
        fake_win32_client.Dispatch.return_value = app

        assert conn.connect("2026-B") is True

        assert conn.get_app() is app
        fake_win32_client.Dispatch.assert_called_once_with("ControlDeskNG.Application.2026-B")

    def test_reconnect_after_attach_only_never_launches(self, fake_win32_client: _FakeWin32Client) -> None:
        conn = self._make(max_retries=2)
        fake_win32_client.GetActiveObject.side_effect = [
            MagicMock(),
            Exception(-2147221021, "Object unavailable"),
            Exception(-2147221021, "Object unavailable"),
        ]
        conn.connect("2026-B", attach_only=True)

        with pytest.raises(BridgeConnectionError):
            conn.reconnect()

        assert conn.state is ConnectionState.FAILED
        fake_win32_client.Dispatch.assert_not_called()

    def test_existing_connection_can_be_restricted_to_attach_only_reconnects(
        self, fake_win32_client: _FakeWin32Client
    ) -> None:
        conn = self._make(max_retries=1)
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        conn._prog_id = "ControlDeskNG.Application.2026-B"
        fake_win32_client.GetActiveObject.side_effect = Exception(-2147221021, "Object unavailable")

        conn.restrict_to_existing("2026-B")
        with pytest.raises(BridgeConnectionError):
            conn.reconnect()

        fake_win32_client.Dispatch.assert_not_called()

    @pytest.mark.parametrize("prog_id", ["ControlDeskNG.Application.2026-A", "Unversioned.Application"])
    def test_restrict_to_existing_rejects_mismatched_or_unknown_version(self, prog_id: str) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        conn._prog_id = prog_id

        with pytest.raises(BridgeError) as caught:
            conn.restrict_to_existing("2026-B")

        assert caught.value.error_code == "APP_ATTACH_ONLY_VERSION_CONFLICT"
        assert conn._attach_only is False

    # ── disconnect ─────────────────────────────────────────────────────────────

    def test_disconnect_sets_state_disconnected(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        conn.disconnect()
        assert conn.state is ConnectionState.DISCONNECTED
        assert conn._app is None

    # ── get_app ────────────────────────────────────────────────────────────────

    def test_get_app_raises_when_disconnected(self) -> None:
        conn = self._make()
        with pytest.raises(BridgeConnectionError):
            conn.get_app()

    def test_get_app_returns_app_when_connected(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        assert conn.get_app() is conn._app

    # ── health ─────────────────────────────────────────────────────────────────

    def test_health_reports_connected_true(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._prog_id = "CD.App.2026-A"
        h = conn.health()
        assert h["connected"] is True
        assert h["prog_id"] == "CD.App.2026-A"

    def test_health_reports_connected_false_when_disconnected(self) -> None:
        conn = self._make()
        h = conn.health()
        assert h["connected"] is False

    # ── get_connected_version ──────────────────────────────────────────────────

    def test_get_connected_version_returns_version_token(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        conn._prog_id = "ControlDeskNG.Application.2026-A"
        assert conn.get_connected_version() == "2026-A"

    def test_get_connected_version_uppercase_normalised(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        conn._prog_id = "ControlDeskNG.Application.2025-b"
        assert conn.get_connected_version() == "2025-B"

    @pytest.mark.parametrize(
        "state", [ConnectionState.DISCONNECTED, ConnectionState.RECONNECTING, ConnectionState.FAILED]
    )
    def test_get_connected_version_ignores_stale_prog_id(self, state: ConnectionState) -> None:
        conn = self._make()
        conn._state = state
        conn._prog_id = "ControlDeskNG.Application.2026-A"
        assert conn.get_connected_version() == ""

    def test_get_connected_version_requires_an_application_object(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._prog_id = "ControlDeskNG.Application.2026-A"
        assert conn.get_connected_version() == ""

    def test_get_connected_version_empty_when_no_prog_id(self) -> None:
        conn = self._make()
        # _prog_id is "" by default (never connected)
        assert conn.get_connected_version() == ""

    def test_get_connected_version_empty_for_unversioned_prog_id(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        conn._prog_id = "SomeOther.Application"
        assert conn.get_connected_version() == ""

    # ── reconnect ─────────────────────────────────────────────────────────────

    def test_reconnect_succeeds(self) -> None:
        conn = self._make()
        conn._prog_id = "CD.App"
        conn._state = ConnectionState.CONNECTED
        mock_app = MagicMock()
        with patch.object(conn, "_dispatch", return_value=(mock_app, True)):
            conn.reconnect()
        assert conn.state is ConnectionState.CONNECTED

    def test_reconnect_raises_after_max_retries(self) -> None:
        conn = self._make(max_retries=2)
        conn._prog_id = "CD.App"
        with patch.object(conn, "_dispatch", side_effect=BridgeConnectionError("fail")):
            with pytest.raises(BridgeConnectionError):
                conn.reconnect()
        assert conn.state is ConnectionState.FAILED

    # ── lost connection ───────────────────────────────────────────────────────

    def test_mark_lost_releases_app_and_disconnects(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        conn.mark_lost()
        assert conn.state is ConnectionState.DISCONNECTED
        assert conn._app is None

    def test_mark_lost_leaves_other_states_alone(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.FAILED
        conn.mark_lost()
        assert conn.state is ConnectionState.FAILED

    def test_is_alive_true_when_probe_answers(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        assert conn.is_alive() is True

    def test_is_alive_false_when_probe_fails(self) -> None:
        conn = self._make()
        conn._state = ConnectionState.CONNECTED
        conn._app = MagicMock()
        conn._app._oleobj_.GetTypeInfoCount.side_effect = Exception(-2147023174, "RPC server unavailable")
        assert conn.is_alive() is False

    def test_is_alive_false_when_disconnected(self) -> None:
        assert self._make().is_alive() is False


class TestIsConnectionLostError:
    @pytest.mark.parametrize("hresult", [0x80010108, 0x800706BA, 0x800706BE, 0x80010007, 0x80010012])
    def test_mapped_error_with_lost_hresult(self, hresult: int) -> None:
        assert is_connection_lost_error(BridgeConnectionError("gone", hresult=hresult)) is True

    def test_raw_com_error_with_signed_hresult(self) -> None:
        # pywintypes.com_error carries the HRESULT as a signed int in args[0].
        assert is_connection_lost_error(Exception(-2147023174, "RPC server unavailable")) is True

    def test_error_raised_from_lost_error(self) -> None:
        try:
            try:
                raise Exception(-2147417848, "disconnected")  # RPC_E_DISCONNECTED
            except Exception as inner:
                raise BridgeError("wrapped") from inner
        except BridgeError as exc:
            assert is_connection_lost_error(exc) is True

    @pytest.mark.parametrize(
        "exc",
        [
            BridgeConnectionError("server fault", hresult=0x80010105),
            BridgeConnectionError("not connected"),
            ValueError("bad value"),
        ],
    )
    def test_other_errors_are_not_lost(self, exc: Exception) -> None:
        assert is_connection_lost_error(exc) is False


# ── domains.application_com ───────────────────────────────────────────────────


class TestApplicationCom:
    def test_get_version_returns_string(self) -> None:
        from controldesk_mcp.com_bridge.domains.application_com import get_version

        app = MagicMock()
        app.Version = "2026-A"
        assert get_version(app) == "2026-A"

    def test_get_version_raises_cd_error_on_failure(self) -> None:
        from controldesk_mcp.com_bridge.domains.application_com import get_version

        app = MagicMock()
        type(app).Version = property(  # type: ignore[assignment]
            fget=lambda self: (_ for _ in ()).throw(Exception("COM error"))
        )
        with pytest.raises(BridgeError):
            get_version(app)

    def test_is_experiment_open_true(self) -> None:
        from controldesk_mcp.com_bridge.domains.application_com import is_experiment_open

        app = MagicMock()
        app.ActiveExperiment = MagicMock()
        assert is_experiment_open(app) is True

    def test_is_experiment_open_false_when_none(self) -> None:
        from controldesk_mcp.com_bridge.domains.application_com import is_experiment_open

        app = MagicMock()
        app.ActiveExperiment = None
        assert is_experiment_open(app) is False

    def test_show_window_sets_visible(self) -> None:
        from controldesk_mcp.com_bridge.domains.application_com import show_window

        app = MagicMock()
        show_window(app)
        assert app.MainWindow.Visible is True

    def test_show_window_retries_on_server_unavailable(self) -> None:
        """Should poll and succeed once the COM server becomes ready."""
        from controldesk_mcp.com_bridge.domains.application_com import show_window

        call_count = 0

        def _fset(self: object, value: bool) -> None:
            nonlocal call_count
            call_count += 1
            if call_count < 3:  # fail twice then succeed
                signed = 0x800706BA - 0x100000000  # RPC_S_SERVER_UNAVAILABLE signed
                raise Exception(signed, "The RPC server is unavailable.", None, None)

        app = MagicMock()
        type(app.MainWindow).Visible = property(fget=lambda self: None, fset=_fset)  # type: ignore[assignment]
        show_window(app, timeout_s=5.0)
        assert call_count == 3

    def test_show_window_raises_timeout_when_always_unavailable(self) -> None:
        from controldesk_mcp.com_bridge.domains.application_com import show_window
        from controldesk_mcp.com_bridge.errors import BridgeTimeoutError

        def _fset(self: object, value: bool) -> None:
            signed = 0x800706BA - 0x100000000
            raise Exception(signed, "The RPC server is unavailable.", None, None)

        app = MagicMock()
        type(app.MainWindow).Visible = property(fget=lambda self: None, fset=_fset)  # type: ignore[assignment]
        with pytest.raises(BridgeTimeoutError):
            show_window(app, timeout_s=0.2)  # very short timeout

    def test_show_window_raises_cd_error_on_non_transient_failure(self) -> None:
        """Errors that are not startup-race HRESULTs must not be retried."""
        from controldesk_mcp.com_bridge.domains.application_com import show_window

        def _fset(self: object, value: bool) -> None:
            raise Exception("some other error")

        app = MagicMock()
        type(app.MainWindow).Visible = property(fget=lambda self: None, fset=_fset)  # type: ignore[assignment]
        err = pytest.raises(BridgeError, show_window, app)
        assert "IXaMainWindow" in str(err.value)
