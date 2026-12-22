"""Unit tests for controldesk_mcp.tools.application.lifecycle (consolidated tools)."""

from __future__ import annotations

import json
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import pytest
from mcp import Client
from mcp.types import TextContent

import controldesk_mcp.com_bridge as bridge
from controldesk_mcp.com_bridge.domains import application_com
from controldesk_mcp.com_bridge.errors import BridgeConnectionError
from controldesk_mcp.models.application import (
    AppGetLogsInput,
    AppStartOrAttachInput,
    AppWindowManageAction,
    AppWindowManageInput,
    MainWindowState,
)

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _reset_bridge():
    """Reset the com_bridge singleton before and after each test."""
    bridge._connection = None
    import controldesk_mcp.com_bridge.sta_thread as _sta

    _sta._sta_thread = None
    yield
    bridge._connection = None
    _sta._sta_thread = None


def _make_connected_bridge(
    version: str = "2026-A",
    prog_id: str = "ControlDeskNG.Application.2026-A",
) -> MagicMock:
    """Return a mock ComConnection in CONNECTED state."""
    from controldesk_mcp.com_bridge.connection import ConnectionState

    conn = MagicMock()
    conn.state = ConnectionState.CONNECTED
    conn.get_app.return_value = MagicMock()
    conn.get_connected_version.return_value = version
    conn.health.return_value = {"connected": True, "state": "CONNECTED", "prog_id": prog_id}
    bridge._connection = conn
    return conn


def _default_cfg(**overrides):
    cfg = MagicMock()
    cfg.controldesk_version = overrides.get("controldesk_version", "")
    cfg.controldesk_process_id = overrides.get("controldesk_process_id")
    cfg.com_launch_timeout_ms = overrides.get("com_launch_timeout_ms", 30_000)
    return cfg


# ── start_controldesk ────────────────────────────────────────────────────────


class TestAppStartOrAttach:
    @pytest.mark.asyncio
    async def test_returns_attached_true_when_already_connected(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=False),
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None, "2026-A", True, "Normal"],
            ),
            patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(AppStartOrAttachInput())

        assert result["status"] == "ok"
        assert result["action"] == "attached"
        assert result["is_new_instance"] is False
        assert result["controldesk_version"] == "2026-A"
        assert result["window_visible"] is True
        assert result["launched_at_utc"] is None
        assert "timestamp_utc" in result

    @pytest.mark.asyncio
    async def test_is_new_instance_true_when_launched(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=True),
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=""),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None, "2026-A", True, "Normal"],
            ),
            patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(AppStartOrAttachInput(controldesk_version="2026-B"))

        assert result["is_new_instance"] is True
        assert result["launched_at_utc"] is not None

    @pytest.mark.asyncio
    async def test_make_visible_false_skips_show_window(self) -> None:
        conn = _make_connected_bridge()
        dispatched_fns: list = []

        async def _capture(fn, *args, **kwargs):
            dispatched_fns.append(fn)
            if fn == conn.get_app:
                return conn.get_app.return_value
            if fn == application_com.get_version:
                return "2026-A"
            if fn == application_com.get_window_visible:
                return True
            if fn == application_com.get_window_state:
                return "Minimized"
            return None

        with (
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=False),
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch("controldesk_mcp.com_bridge.dispatch", side_effect=_capture),
            patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(AppStartOrAttachInput(make_visible=False))

        assert result["window_visible"] is True
        assert result["window_state"] == "Minimized"
        assert application_com.show_window not in dispatched_fns
        assert application_com.set_window_state not in dispatched_fns

    @pytest.mark.asyncio
    async def test_initial_window_state_maximized_calls_set_state(self) -> None:
        conn = _make_connected_bridge()
        dispatched_fns: list = []

        async def _capture(fn, *args, **kwargs):
            dispatched_fns.append(fn)
            if fn == conn.get_app:
                return conn.get_app.return_value
            if fn == application_com.get_version:
                return "2026-A"
            if fn == application_com.get_window_visible:
                return True
            if fn == application_com.get_window_state:
                return "Minimized"
            return None

        with (
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=False),
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch("controldesk_mcp.com_bridge.dispatch", side_effect=_capture),
            patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(AppStartOrAttachInput(initial_window_state=MainWindowState.Maximized))

        assert result["window_state"] == "Minimized"
        assert application_com.set_window_state in dispatched_fns

    @pytest.mark.asyncio
    async def test_controldesk_version_from_params_overrides_config(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch(
                "controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=False
            ) as mock_ensure,
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None, "2025-B", True, "Normal"],
            ),
            patch(
                "controldesk_mcp.services.application_service.get_settings",
                return_value=_default_cfg(controldesk_version="2026-A"),
            ),
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=""),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            await start_controldesk(AppStartOrAttachInput(controldesk_version="2025-B"))

        mock_ensure.assert_awaited_once_with("2025-B", attach_only=False)

    @pytest.mark.asyncio
    async def test_returns_error_envelope_on_cd_error(self) -> None:
        with (
            patch(
                "controldesk_mcp.com_bridge.ensure_connected",
                new_callable=AsyncMock,
                side_effect=BridgeConnectionError("not running"),
            ),
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(AppStartOrAttachInput(controldesk_version="2026-B"))

        assert result["error_code"] == "COM_DISCONNECTED"
        assert result["retryable"] is False

    @pytest.mark.asyncio
    async def test_show_window_is_dispatched_when_make_visible_true(self) -> None:
        conn = _make_connected_bridge()
        dispatched_fns: list = []

        async def _capture(fn, *args, **kwargs):
            dispatched_fns.append(fn)
            if fn == conn.get_app:
                return conn.get_app.return_value
            if fn == application_com.get_version:
                return "2026-A"
            if fn == application_com.get_window_visible:
                return True
            if fn == application_com.get_window_state:
                return "Normal"
            return None

        with (
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=False),
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch("controldesk_mcp.com_bridge.dispatch", side_effect=_capture),
            patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            await start_controldesk(AppStartOrAttachInput(make_visible=True))

        assert application_com.show_window in dispatched_fns

    @pytest.mark.asyncio
    async def test_version_not_installed_returns_error(self) -> None:
        """Requested version not in registry → CD_NOT_INSTALLED error envelope."""
        from controldesk_mcp.com_bridge.errors import BridgeNotInstalledError

        with (
            patch(
                "controldesk_mcp.com_bridge.normalize_user_version",
                side_effect=BridgeNotInstalledError("not installed"),
            ),
            patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(AppStartOrAttachInput(controldesk_version="2024-A"))

        assert result["error_code"] == "BRIDGE_NOT_INSTALLED"

    @pytest.mark.asyncio
    async def test_year_only_version_normalised_and_launched(self) -> None:
        """'2026' is normalised to '2026-A' and the tool proceeds normally."""
        conn = _make_connected_bridge(version="2026-A")

        with (
            patch(
                "controldesk_mcp.com_bridge.normalize_user_version",
                return_value="2026-A",
            ),
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=""),
            patch(
                "controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=True
            ) as mock_ensure,
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None, "2026-A", True, "Normal"],
            ),
            patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(AppStartOrAttachInput(controldesk_version="2026"))

        mock_ensure.assert_awaited_once_with("2026-A", attach_only=False)
        assert result["status"] == "ok"
        assert result["controldesk_version"] == "2026-A"

    @pytest.mark.asyncio
    async def test_version_mismatch_returns_confirmation_required(self) -> None:
        """Different version already running without force flag → confirmation_required."""
        with (
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value="2026-A"),
            patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(AppStartOrAttachInput(controldesk_version="2024-A"))

        assert result["status"] == "confirmation_required"
        assert result["running_version"] == "2026-A"
        assert result["requested_version"] == "2024-A"
        assert "force_version_switch" in result["message"]

    @pytest.mark.asyncio
    async def test_force_version_switch_quits_and_reconnects(self) -> None:
        """force_version_switch=True quits old instance and connects to new version."""
        conn = _make_connected_bridge(version="2026-A")
        dispatched_fns: list = []

        async def _capture(fn, *args, **kwargs):
            dispatched_fns.append(fn)
            if fn == application_com.get_version:
                return "2024-A"
            if fn == application_com.get_window_visible:
                return True
            if fn == application_com.get_window_state:
                return "Normal"
            return MagicMock()

        with (
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value="2026-A"),
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch("controldesk_mcp.com_bridge.dispatch", side_effect=_capture),
            patch("controldesk_mcp.com_bridge.disconnect_for_switch", new_callable=AsyncMock) as mock_disconnect,
            patch(
                "controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=True
            ) as mock_ensure,
            patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(
                AppStartOrAttachInput(controldesk_version="2024-A", force_version_switch=True)
            )

        assert application_com.quit_application in dispatched_fns
        mock_disconnect.assert_awaited_once()
        mock_ensure.assert_awaited_once_with("2024-A", attach_only=False)
        assert result["status"] == "ok"
        assert result["is_new_instance"] is True
        assert result["launched_at_utc"] is not None

    @pytest.mark.asyncio
    async def test_dry_run_delegates_to_preview_without_starting(self) -> None:
        from controldesk_mcp.models.base import DryRunPreviewResult

        preview = DryRunPreviewResult(
            tool="start_controldesk",
            action="start_or_attach",
            target="2024-A",
            would_execute=True,
            current_state={
                "requested_version": "2024-A",
                "running_version": "2026-A",
                "version_switch_required": True,
                "project_open": True,
                "project_name": "MyProject",
                "is_modified": True,
            },
            message=(
                "ControlDesk 2026-A is running and would need to be quit before switching to 2024-A. "
                "Project 'MyProject' has unsaved changes that would be discarded by the forced switch."
            ),
        )

        with (
            patch(
                "controldesk_mcp.services.application_service.dry_run_start_or_attach",
                new_callable=AsyncMock,
                return_value=preview,
            ) as mock_dry_run,
            patch(
                "controldesk_mcp.services.application_service.start_or_attach",
                new_callable=AsyncMock,
                return_value=None,
            ) as mock_start,
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(
                AppStartOrAttachInput(
                    controldesk_version="2024-A",
                    force_version_switch=True,
                    dry_run=True,
                )
            )

        assert isinstance(result, DryRunPreviewResult)
        assert result["tool"] == "start_controldesk"
        assert result["current_state"]["version_switch_required"] is True
        mock_dry_run.assert_awaited_once()
        mock_start.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_no_conflict_when_same_version_running(self) -> None:
        """Same version already connected → normal attach, no conflict path."""
        conn = _make_connected_bridge(version="2024-A")

        with (
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value="2024-A"),
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=False),
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None, "2024-A", True, "Normal"],
            ),
            patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
        ):
            from controldesk_mcp.tools.application.lifecycle import start_controldesk

            result = await start_controldesk(AppStartOrAttachInput(controldesk_version="2024-A"))

        assert result["status"] == "ok"
        assert result["action"] == "attached"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("visibility", "error_code"), [(None, "WINDOW_VISIBILITY_UNKNOWN"), ("error", "COM_TYPE_LIBRARY_UNAVAILABLE")]
)
async def test_attach_window_metadata_failure_survives_mcp_serialization(visibility: object, error_code: str) -> None:
    from controldesk_mcp.server.app import mcp

    window = MagicMock(spec_set=["Visible", "State"])
    window.State = 1
    if visibility == "error":
        type(window).Visible = PropertyMock(side_effect=Exception(-2147312566, "Type library cannot be loaded"))
    else:
        window.Visible = visibility
    app = SimpleNamespace(Version="26.2", MainWindow=window)
    connection = SimpleNamespace(get_app=lambda: app)

    async def dispatch_fake(fn, *args, **kwargs):
        return fn(*args)

    with (
        patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=False) as connect,
        patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
        patch("controldesk_mcp.com_bridge.get_connection", return_value=connection),
        patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
        patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
    ):
        async with Client(mcp, mode="legacy") as client:
            result = await client.call_tool(
                "controldesk_app_start_or_attach",
                {"params": {"controldesk_version": "2026-B", "make_visible": False}},
            )

    connect.assert_awaited_once()
    assert not result.is_error
    assert len(result.content) == 1 and isinstance(result.content[0], TextContent)
    payload = json.loads(result.content[0].text)
    assert payload["action"] == "attached"
    assert payload["window_visible"] is None and payload["window_state"] == "Minimized"
    assert any(error_code in warning for warning in payload["warnings"])


@pytest.mark.asyncio
@pytest.mark.parametrize("running_object_available", [True, False])
async def test_attach_only_never_launches_through_mcp(running_object_available: bool) -> None:
    from controldesk_mcp.server.app import mcp

    app = SimpleNamespace(Version="26.2", MainWindow=SimpleNamespace(Visible=True, State=1))
    get_active = MagicMock(
        return_value=app,
        side_effect=None if running_object_available else Exception(-2147221021, "Object unavailable"),
    )
    launch = MagicMock(side_effect=AssertionError("Attach-only must not launch ControlDesk"))
    client_module = ModuleType("win32com.client")
    setattr(client_module, "GetActiveObject", get_active)
    setattr(client_module, "Dispatch", launch)
    package = ModuleType("win32com")
    setattr(package, "client", client_module)

    with (
        patch.dict(sys.modules, {"win32com": package, "win32com.client": client_module}),
        patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
        patch.object(
            application_com, "registered_versioned_prog_ids", return_value=["ControlDeskNG.Application.2026-B"]
        ),
    ):
        async with Client(mcp, mode="legacy") as mcp_client:
            result = await mcp_client.call_tool(
                "controldesk_app_start_or_attach",
                {"params": {"controldesk_version": "2026-B", "attach_only": True, "make_visible": False}},
            )

    assert len(result.content) == 1 and isinstance(result.content[0], TextContent)
    text = result.content[0].text
    payload = json.loads(text)
    assert {c.args for c in get_active.call_args_list} == {("ControlDeskNG.Application.2026-B",)}
    launch.assert_not_called()
    if running_object_available:
        assert not result.is_error
        assert payload["action"] == "attached" and payload["is_new_instance"] is False
        assert payload["window_visible"] is True and payload["window_state"] == "Minimized"
    else:
        assert result.is_error
        assert payload["error_code"] == "COM_ACTIVE_OBJECT_UNAVAILABLE"
        assert payload["com_method"] == "GetActiveObject"
        assert payload["retryable"] is False
        assert "No instance was launched" in payload["recovery_hint"]
        assert "attach_only=False" in payload["recovery_hint"]


def _fake_win32com(running: dict[str, object]) -> tuple[ModuleType, ModuleType, MagicMock, MagicMock]:
    def get_active(prog_id: str) -> object:
        if prog_id in running:
            return running[prog_id]
        raise Exception(-2147221021, "Object unavailable")

    get_active_mock = MagicMock(side_effect=get_active)
    launch = MagicMock(side_effect=AssertionError("Attach-only must not launch ControlDesk"))
    client_module = ModuleType("win32com.client")
    setattr(client_module, "GetActiveObject", get_active_mock)
    setattr(client_module, "Dispatch", launch)
    package = ModuleType("win32com")
    setattr(package, "client", client_module)
    return package, client_module, get_active_mock, launch


_PROG_IDS = ["ControlDeskNG.Application.2026-B", "ControlDeskNG.Application.2026-A"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_configured_process_is_verified_and_cannot_be_replaced(mode: str, monkeypatch) -> None:
    from controldesk_mcp.config.settings import Settings
    from controldesk_mcp.server import app as server_app
    from controldesk_mcp.services import application_service

    cfg = Settings(_env_file=None, controldesk_version="2026-B", controldesk_process_id=4128)
    monkeypatch.setattr(server_app, "get_settings", lambda: cfg)
    monkeypatch.setattr(application_service, "get_settings", lambda: cfg)
    pinned = MagicMock(
        Version="26.2",
        MainWindow=SimpleNamespace(WindowHandle=11, Visible=False, State=0),
        ActiveProjectRoot=SimpleNamespace(PathName=r"C:\Pinned"),
    )
    other = MagicMock(
        MainWindow=SimpleNamespace(WindowHandle=12),
        ActiveProjectRoot=SimpleNamespace(PathName=r"C:\Other"),
    )
    running = {_PROG_IDS[0]: other}
    package, client_module, get_active, launch = _fake_win32com(running)
    process_handle = MagicMock()
    open_process = MagicMock(return_value=process_handle)
    wait = MagicMock(return_value=258)
    window_pid = MagicMock(side_effect=lambda hwnd: (1, {11: 4128, 12: 8192}[hwnd]))
    monkeypatch.setitem(sys.modules, "win32com", package)
    monkeypatch.setitem(sys.modules, "win32com.client", client_module)
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(OpenProcess=open_process))
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(SYNCHRONIZE=0x100000))
    monkeypatch.setitem(sys.modules, "win32event", SimpleNamespace(WaitForSingleObject=wait, WAIT_TIMEOUT=258))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=window_pid))
    if sys.platform != "win32":
        monkeypatch.setitem(sys.modules, "pywintypes", SimpleNamespace(error=OSError))

    async with Client(server_app.mcp, mode=mode) as client:

        async def attach(**params):
            response = await client.call_tool("controldesk_app_start_or_attach", {"params": params})
            return response.is_error, json.loads(response.content[0].text)

        status = (await client.read_resource("controldesk://server/connection-status")).contents[0]
        assert json.loads(status.text) == {
            "connected": False,
            "state": "DISCONNECTED",
            "prog_id": "",
            "fixed_version": "2026-B",
            "fixed_process_id": 4128,
            "com_thread": {"busy": False},
        }
        open_process.assert_called_once_with(0x100000, False, 4128)
        failed, conflict = await attach(controldesk_version="2026-A", force_version_switch=True)
        assert failed and conflict["error_code"] == "APP_FIXED_TARGET_CONFLICT"
        get_active.assert_not_called()

        failed, mismatch = await attach(make_visible=True)
        assert failed and mismatch["error_code"] == "COM_FIXED_TARGET_MISMATCH"
        assert mismatch["retryable"] is False
        assert other.mock_calls == []

        running[_PROG_IDS[0]] = pinned
        failed, preview = await attach(dry_run=True, make_visible=False)
        assert not failed and preview["would_execute"] is True
        status = (await client.read_resource("controldesk://server/connection-status")).contents[0]
        assert json.loads(status.text)["connected"] is False

        failed, result = await attach(make_visible=False)
        assert not failed and result["action"] == "attached" and result["is_new_instance"] is False
        running[_PROG_IDS[0]] = other
        get_active.reset_mock()
        failed, result = await attach(make_visible=False)
        assert not failed and result["controldesk_version"] == "26.2"
        (root,) = (await client.read_resource("controldesk://project/active-root")).contents
        assert json.loads(root.text)["active_root_path"] == r"C:\Pinned"
        for dry_run in (False, True):
            stop = await client.call_tool("controldesk_app_stop", {"params": {"dry_run": dry_run}})
            assert stop.is_error and json.loads(stop.content[0].text)["error_code"] == "APP_FIXED_TARGET_CONFLICT"

        wait.return_value = 0
        (root,) = (await client.read_resource("controldesk://project/active-root")).contents
        assert json.loads(root.text)["error_code"] == "COM_FIXED_TARGET_UNAVAILABLE"
        failed, expired = await attach(make_visible=True)
        assert failed and expired["error_code"] == "COM_FIXED_TARGET_UNAVAILABLE"
        assert expired["retryable"] is False
        get_active.assert_not_called()

    process_handle.Close.assert_called_once()
    launch.assert_not_called()
    pinned.Quit.assert_not_called()
    other.Quit.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_attach_only_without_version_attaches_to_running_instance(mode: str) -> None:
    from controldesk_mcp.server.app import mcp

    app = SimpleNamespace(Version="26.2", MainWindow=SimpleNamespace(Visible=True, State=1))
    package, client_module, get_active, launch = _fake_win32com({_PROG_IDS[0]: app})

    with (
        patch.dict(sys.modules, {"win32com": package, "win32com.client": client_module}),
        patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
        patch.object(application_com, "registered_versioned_prog_ids", return_value=_PROG_IDS),
        patch(
            "controldesk_mcp.services.application_service.get_settings",
            return_value=_default_cfg(controldesk_version="2026-A"),
        ),
    ):
        async with Client(mcp, mode=mode) as mcp_client:
            result = await mcp_client.call_tool(
                "controldesk_app_start_or_attach", {"params": {"attach_only": True, "make_visible": False}}
            )

    assert not result.is_error
    assert isinstance(result.content[0], TextContent)
    payload = json.loads(result.content[0].text)
    launch.assert_not_called()
    assert payload["action"] == "attached" and payload["controldesk_version"] == "26.2"
    assert payload["controldesk_release"] == "2026-B"
    assert get_active.call_args_list[-1].args == (_PROG_IDS[0],)
    assert any("CONTROLDESK_VERSION 2026-A is not running" in warning for warning in payload["warnings"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "running", "expected_hint"),
    [
        ({"controldesk_version": "2026-A"}, [_PROG_IDS[0]], "controldesk_version='2026-B'"),
        ({}, [], "controldesk_app_start_or_attach with attach_only=False"),
    ],
)
async def test_attach_only_failure_names_running_versions(
    arguments: dict[str, str], running: list[str], expected_hint: str
) -> None:
    from controldesk_mcp.server.app import mcp

    app = SimpleNamespace(Version="26.2", MainWindow=SimpleNamespace(Visible=True, State=1))
    package, client_module, _, launch = _fake_win32com(dict.fromkeys(running, app))

    with (
        patch.dict(sys.modules, {"win32com": package, "win32com.client": client_module}),
        patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
        patch.object(application_com, "registered_versioned_prog_ids", return_value=_PROG_IDS),
        patch("controldesk_mcp.services.application_service.get_settings", return_value=_default_cfg()),
    ):
        async with Client(mcp, mode="legacy") as mcp_client:
            result = await mcp_client.call_tool(
                "controldesk_app_start_or_attach",
                {"params": {**arguments, "attach_only": True, "make_visible": False}},
            )

    assert result.is_error
    assert isinstance(result.content[0], TextContent)
    payload = json.loads(result.content[0].text)
    launch.assert_not_called()
    assert payload["error_code"] == "COM_ACTIVE_OBJECT_UNAVAILABLE" and payload["retryable"] is False
    assert expected_hint in payload["recovery_hint"]
    assert "No instance was launched" in payload["recovery_hint"]


# ── app_window_manage: set_visible ────────────────────────────────────────────


class TestAppSetWindowVisible:
    @pytest.mark.asyncio
    async def test_returns_visibility_set_true(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None],
            ),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(
                AppWindowManageInput(action=AppWindowManageAction.set_visible, visible=True)
            )

        assert result["visibility_set"] is True
        assert result["is_now_visible"] is True
        assert "timestamp_utc" in result

    @pytest.mark.asyncio
    async def test_returns_error_on_cd_error(self) -> None:
        with patch(
            "controldesk_mcp.com_bridge.get_connection",
            side_effect=BridgeConnectionError("not connected"),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(
                AppWindowManageInput(action=AppWindowManageAction.set_visible, visible=True)
            )

        assert "error_code" in result

    @pytest.mark.asyncio
    async def test_missing_visible_returns_error(self) -> None:
        from controldesk_mcp.tools.application.lifecycle import app_window_manage

        result = await app_window_manage(AppWindowManageInput(action=AppWindowManageAction.set_visible))
        assert result["error_code"] == "MISSING_PARAM"


# ── app_window_manage: get_visibility ─────────────────────────────────────────


class TestAppGetWindowVisibility:
    @pytest.mark.asyncio
    async def test_returns_is_visible(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, True],
            ),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(AppWindowManageInput(action=AppWindowManageAction.get_visibility))

        assert result["is_visible"] is True
        assert "timestamp_utc" in result

    @pytest.mark.asyncio
    async def test_returns_error_on_cd_error(self) -> None:
        with patch(
            "controldesk_mcp.com_bridge.get_connection",
            side_effect=BridgeConnectionError("not connected"),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(AppWindowManageInput(action=AppWindowManageAction.get_visibility))

        assert "error_code" in result


# ── app_window_manage: set_state ──────────────────────────────────────────────


class TestAppSetWindowState:
    @pytest.mark.asyncio
    async def test_returns_state_set(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None],
            ),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(
                AppWindowManageInput(
                    action=AppWindowManageAction.set_state,
                    window_state=MainWindowState.Maximized,
                )
            )

        assert result["state_set"] is True
        assert result["window_state"] == "Maximized"
        assert "timestamp_utc" in result

    @pytest.mark.asyncio
    async def test_returns_error_on_cd_error(self) -> None:
        with patch(
            "controldesk_mcp.com_bridge.get_connection",
            side_effect=BridgeConnectionError("not connected"),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(
                AppWindowManageInput(
                    action=AppWindowManageAction.set_state,
                    window_state=MainWindowState.Normal,
                )
            )

        assert "error_code" in result

    @pytest.mark.asyncio
    async def test_missing_window_state_returns_error(self) -> None:
        from controldesk_mcp.tools.application.lifecycle import app_window_manage

        result = await app_window_manage(AppWindowManageInput(action=AppWindowManageAction.set_state))
        assert result["error_code"] == "MISSING_PARAM"


# ── app_window_manage: get_state ──────────────────────────────────────────────


class TestAppGetWindowState:
    @pytest.mark.asyncio
    async def test_returns_state_and_visibility(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, "Maximized", True],
            ),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(AppWindowManageInput(action=AppWindowManageAction.get_state))

        assert result["window_state"] == "Maximized"
        assert result["is_visible"] is True
        assert "timestamp_utc" in result

    @pytest.mark.asyncio
    async def test_returns_error_on_cd_error(self) -> None:
        with patch(
            "controldesk_mcp.com_bridge.get_connection",
            side_effect=BridgeConnectionError("not connected"),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(AppWindowManageInput(action=AppWindowManageAction.get_state))

        assert "error_code" in result


# ── stop_controldesk ──────────────────────────────────────────────────────────────────


class TestAppQuit:
    @pytest.mark.asyncio
    async def test_returns_quit_true_on_success(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None],
            ),
        ):
            from controldesk_mcp.models.application import AppQuitInput
            from controldesk_mcp.tools.application.lifecycle import stop_controldesk

            result = await stop_controldesk(AppQuitInput())

        assert result["quit"] is True
        assert "timestamp_utc" in result

    @pytest.mark.asyncio
    async def test_returns_error_envelope_when_not_connected(self) -> None:
        with patch(
            "controldesk_mcp.com_bridge.get_connection",
            side_effect=BridgeConnectionError("not connected"),
        ):
            from controldesk_mcp.models.application import AppQuitInput
            from controldesk_mcp.tools.application.lifecycle import stop_controldesk

            result = await stop_controldesk(AppQuitInput())

        assert "error_code" in result

    @pytest.mark.asyncio
    async def test_dry_run_delegates_to_preview_without_quitting(self) -> None:
        from controldesk_mcp.models.application import AppQuitInput
        from controldesk_mcp.models.base import DryRunPreviewResult

        preview = DryRunPreviewResult(
            tool="stop_controldesk",
            action="quit",
            target="MyProject",
            would_execute=True,
            current_state={"project_name": "MyProject", "is_modified": False},
            message="Project 'MyProject' has no unsaved changes — ControlDesk would quit cleanly.",
        )
        with (
            patch(
                "controldesk_mcp.services.application_service.dry_run_quit_application",
                new_callable=AsyncMock,
                return_value=preview,
            ) as mock_dry_run,
            patch(
                "controldesk_mcp.services.application_service.quit_application",
                new_callable=AsyncMock,
                return_value=None,
            ) as mock_quit,
        ):
            from controldesk_mcp.tools.application.lifecycle import stop_controldesk

            result = await stop_controldesk(AppQuitInput(dry_run=True))

        assert isinstance(result, DryRunPreviewResult)
        assert result["would_execute"] is True
        mock_dry_run.assert_awaited_once()
        mock_quit.assert_not_awaited()


# ── app_get_logs ─────────────────────────────────────────────────────────────


class TestAppGetLogs:
    @pytest.mark.asyncio
    async def test_returns_log_entries_on_success(self) -> None:
        with patch(
            "controldesk_mcp.services.application_service.get_logs",
            new=AsyncMock(
                return_value={
                    "status": "ok",
                    "file_pattern": "ControlDesk*.log",
                    "searched_folders": ["C:\\Users\\u\\AppData\\Local\\dSPACE\\ControlDesk\\Log"],
                    "resolved_log_folders": ["C:\\Users\\u\\AppData\\Local\\dSPACE\\ControlDesk\\Log"],
                    "files": [
                        {
                            "path": "C:\\Users\\u\\AppData\\Local\\dSPACE\\ControlDesk\\Log\\ControlDesk.20260702.log",
                            "name": "ControlDesk.20260702.log",
                            "size_bytes": 1234,
                            "last_write_time_utc": "2026-07-02T10:00:00.000Z",
                        }
                    ],
                    "total_found": 1,
                    "timestamp_utc": "2026-07-02T10:00:01.000Z",
                }
            ),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_get_logs

            result = await app_get_logs(AppGetLogsInput())

        assert result["status"] == "ok"
        assert result["total_found"] == 1
        assert result["files"][0]["name"] == "ControlDesk.20260702.log"

    @pytest.mark.asyncio
    async def test_returns_error_envelope(self) -> None:
        with patch(
            "controldesk_mcp.services.application_service.get_logs",
            new=AsyncMock(
                return_value={
                    "error_code": "LOG_ENUMERATION_FAILED",
                    "category": "OPERATION",
                    "message": "Failed to enumerate ControlDesk log files",
                    "retryable": False,
                    "recovery_hint": "Verify log folder permissions.",
                }
            ),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_get_logs

            result = await app_get_logs(AppGetLogsInput())

        assert result["error_code"] == "LOG_ENUMERATION_FAILED"


# ── app_window_manage: set_position ──────────────────────────────────────────


class TestAppSetWindowPosition:
    @pytest.mark.asyncio
    async def test_returns_positioned_with_geometry(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None],
            ),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(
                AppWindowManageInput(
                    action=AppWindowManageAction.set_position,
                    left=0,
                    top=0,
                    width=1920,
                    height=1080,
                )
            )

        assert result["positioned"] is True
        assert result["left"] == 0
        assert result["top"] == 0
        assert result["width"] == 1920
        assert result["height"] == 1080
        assert "timestamp_utc" in result

    @pytest.mark.asyncio
    async def test_returns_error_on_cd_error(self) -> None:
        with patch(
            "controldesk_mcp.com_bridge.get_connection",
            side_effect=BridgeConnectionError("not connected"),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(
                AppWindowManageInput(
                    action=AppWindowManageAction.set_position,
                    left=0,
                    top=0,
                    width=800,
                    height=600,
                )
            )

        assert "error_code" in result

    @pytest.mark.asyncio
    async def test_missing_height_returns_error(self) -> None:
        from controldesk_mcp.tools.application.lifecycle import app_window_manage

        result = await app_window_manage(
            AppWindowManageInput(action=AppWindowManageAction.set_position, left=0, top=0, width=800)
        )
        assert result["error_code"] == "MISSING_PARAM"


# ── app_window_manage: set_fullscreen ─────────────────────────────────────────


class TestAppSetFullscreen:
    @pytest.mark.asyncio
    async def test_enable_fullscreen_returns_correct_shape(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None],
            ),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(
                AppWindowManageInput(action=AppWindowManageAction.set_fullscreen, enabled=True)
            )

        assert result["fullscreen_set"] is True
        assert result["fullscreen_enabled"] is True
        assert "timestamp_utc" in result

    @pytest.mark.asyncio
    async def test_disable_fullscreen(self) -> None:
        conn = _make_connected_bridge()

        with (
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[conn.get_app.return_value, None],
            ),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(
                AppWindowManageInput(action=AppWindowManageAction.set_fullscreen, enabled=False)
            )

        assert result["fullscreen_enabled"] is False

    @pytest.mark.asyncio
    async def test_returns_error_on_cd_error(self) -> None:
        with patch(
            "controldesk_mcp.com_bridge.get_connection",
            side_effect=BridgeConnectionError("not connected"),
        ):
            from controldesk_mcp.tools.application.lifecycle import app_window_manage

            result = await app_window_manage(
                AppWindowManageInput(action=AppWindowManageAction.set_fullscreen, enabled=True)
            )

        assert "error_code" in result
