"""Unit tests for controldesk_mcp.services.application_service.

Tests mock com_bridge.dispatch and related bridge functions.
Service layer is tested in isolation from both the MCP tool layer and real COM.
"""

from __future__ import annotations

import os
from concurrent.futures import Future
from pathlib import Path
from typing import Callable
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import controldesk_mcp.com_bridge as bridge
from controldesk_mcp.com_bridge.domains import application_com
from controldesk_mcp.com_bridge.errors import BridgeConnectionError, BridgeOperationError, BridgeTimeoutError
from controldesk_mcp.config.settings import Settings
from controldesk_mcp.models.application import (
    AppGetLogsInput,
    AppQuitInput,
    AppSetWindowVisibleInput,
    AppStartOrAttachInput,
    MainWindowState,
)
from controldesk_mcp.models.base import DryRunPreviewResult
from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.project import ProjectGetInfoResult

# ── Shared helpers ────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _reset_bridge():
    bridge._connection = None
    import controldesk_mcp.com_bridge.sta_thread as _sta

    _sta._sta_thread = None
    yield
    bridge._connection = None
    _sta._sta_thread = None


def _make_connected_bridge() -> MagicMock:
    from controldesk_mcp.com_bridge.connection import ConnectionState

    conn = MagicMock()
    conn.state = ConnectionState.CONNECTED
    conn.get_app.return_value = MagicMock()
    conn.get_connected_version.return_value = "2026-B"
    bridge._connection = conn
    return conn


def _legacy_settings():
    return patch(
        "controldesk_mcp.services.application_service.get_settings",
        return_value=Settings(_env_file=None, controldesk_process_id=None),
    )


# ── start_or_attach ───────────────────────────────────────────────────────────


class TestStartOrAttach:
    @pytest.mark.asyncio
    async def test_unspecified_version_attaches_to_running_instance_before_launch(self) -> None:
        from controldesk_mcp.services.application_service import start_or_attach

        conn = MagicMock()
        app = conn.get_app.return_value

        async def dispatch_fake(fn, *args, **kwargs):
            if fn == application_com.get_running_versions:
                return ["2026-B"]
            if fn == conn.get_app:
                return app
            if fn == application_com.get_version:
                return "26.2"
            if fn == application_com.get_window_visible:
                return True
            if fn == application_com.get_window_state:
                return "Normal"
            raise AssertionError(f"Unexpected dispatch: {fn}")

        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=""),
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=False) as installed,
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=False) as connect,
            patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
        ):
            mock_cfg.return_value.controldesk_version = "2026-A"
            result = await start_or_attach(AppStartOrAttachInput(make_visible=False))

        installed.assert_not_called()
        connect.assert_awaited_once_with("2026-B", attach_only=False)
        assert result["status"] == "ok"
        assert result["action"] == "attached"
        assert result["is_new_instance"] is False
        assert "2026-A is not running" in result["warnings"][0]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("dry_run", [False, True])
    async def test_attach_only_rejects_forced_version_switch_before_any_action(self, dry_run: bool) -> None:
        from controldesk_mcp.services.application_service import dry_run_start_or_attach, start_or_attach

        params = AppStartOrAttachInput(attach_only=True, force_version_switch=True, dry_run=dry_run)
        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock) as connect,
            patch("controldesk_mcp.com_bridge.dispatch", new_callable=AsyncMock) as dispatch,
        ):
            mock_cfg.return_value.controldesk_version = ""
            result = await (dry_run_start_or_attach(params) if dry_run else start_or_attach(params))

        assert result["error_code"] == "APP_ATTACH_ONLY_SWITCH_UNSUPPORTED"
        connect.assert_not_awaited()
        dispatch.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_attach_only_rejects_connected_version_conflict_without_switching(self) -> None:
        from controldesk_mcp.services.application_service import start_or_attach

        params = AppStartOrAttachInput(controldesk_version="2026-B", attach_only=True, make_visible=False)
        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value="2026-A"),
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock) as connect,
            patch("controldesk_mcp.com_bridge.dispatch", new_callable=AsyncMock) as dispatch,
        ):
            mock_cfg.return_value.controldesk_version = ""
            result = await start_or_attach(params)

        assert result["error_code"] == "APP_ATTACH_ONLY_VERSION_CONFLICT"
        connect.assert_not_awaited()
        dispatch.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_reports_observed_window_state_without_changing_it(self) -> None:
        from controldesk_mcp.com_bridge.domains import application_com
        from controldesk_mcp.services.application_service import start_or_attach

        conn = _make_connected_bridge()
        app = conn.get_app.return_value
        dispatched_fns = []

        async def dispatch_fake(fn, *args, **kwargs):
            dispatched_fns.append(fn)
            if fn == conn.get_app:
                return app
            if fn == application_com.get_version:
                return "26.2"
            if fn == application_com.get_window_visible:
                return True
            if fn == application_com.get_window_state:
                return "Minimized"
            raise AssertionError(f"Unexpected dispatch: {fn}")

        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=False),
            patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
        ):
            mock_cfg.return_value.controldesk_version = ""
            result = await start_or_attach(AppStartOrAttachInput(make_visible=False))

        assert result["action"] == "attached"
        assert result["window_visible"] is True
        assert result["window_state"] == "Minimized"
        assert application_com.show_window not in dispatched_fns
        assert application_com.set_window_state not in dispatched_fns

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("failed_member", "missing_field"),
        [("get_window_visible", "window_visible"), ("get_window_state", "window_state")],
    )
    async def test_unavailable_window_metadata_preserves_completed_attach_or_launch(
        self, failed_member: str, missing_field: str
    ) -> None:
        from controldesk_mcp.com_bridge.domains import application_com
        from controldesk_mcp.services.application_service import start_or_attach

        conn = _make_connected_bridge()
        app = conn.get_app.return_value
        is_new = failed_member == "get_window_state"
        error = (
            BridgeTimeoutError("window state read timed out")
            if is_new
            else BridgeOperationError("unavailable", error_code="WINDOW_METADATA_UNAVAILABLE")
        )

        async def dispatch_fake(fn, *args, **kwargs):
            if fn == conn.get_app:
                return app
            if fn == application_com.get_version:
                return "26.2"
            if fn == getattr(application_com, failed_member):
                raise error
            if fn == application_com.get_window_visible:
                return True
            if fn == application_com.get_window_state:
                return "Minimized"
            raise AssertionError(f"Unexpected dispatch: {fn}")

        with (
            _legacy_settings() as mock_cfg,
            patch(
                "controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=is_new
            ) as connect,
            patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
        ):
            mock_cfg.return_value.controldesk_version = ""
            result = await start_or_attach(AppStartOrAttachInput(make_visible=False))

        connect.assert_awaited_once()
        assert result["action"] == ("launched" if is_new else "attached")
        assert result[missing_field] is None
        if missing_field == "window_visible":
            assert result["window_state"] == "Minimized"
        else:
            assert result["window_visible"] is True
        assert any(error.error_code in warning for warning in result["warnings"])
        assert any("do not retry" in warning.lower() for warning in result["warnings"])

    @pytest.mark.asyncio
    @pytest.mark.parametrize("failed_step", ["get_app", "show_window", "set_window_state", "get_version"])
    async def test_post_connect_failures_report_partial_success(self, failed_step: str) -> None:
        from controldesk_mcp.com_bridge.domains import application_com
        from controldesk_mcp.services.application_service import start_or_attach

        conn = _make_connected_bridge()
        app = conn.get_app.return_value
        failed_functions = {
            "get_app": conn.get_app,
            "show_window": application_com.show_window,
            "set_window_state": application_com.set_window_state,
            "get_version": application_com.get_version,
        }

        async def dispatch_fake(fn, *args, **kwargs):
            if fn == failed_functions[failed_step]:
                raise BridgeOperationError(f"{failed_step} failed", error_code="POST_CONNECT_STEP_FAILED")
            if fn == conn.get_app:
                return app
            if fn == application_com.get_version:
                return "26.2"
            if fn == application_com.get_window_visible:
                return True
            if fn == application_com.get_window_state:
                return "Maximized"
            return None

        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=True),
            patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
        ):
            mock_cfg.return_value.controldesk_version = ""
            mock_cfg.return_value.com_launch_timeout_ms = 30_000
            result = await start_or_attach(
                AppStartOrAttachInput(make_visible=True, initial_window_state=MainWindowState.Maximized)
            )

        assert result["status"] == "ok"
        assert result["action"] == "launched"
        assert result["warnings"]
        assert any("POST_CONNECT_STEP_FAILED" in warning for warning in result["warnings"])
        assert any("do not retry start/attach blindly" in warning.lower() for warning in result["warnings"])
        if failed_step in {"get_app", "get_version"}:
            assert result["controldesk_version"] is None
        else:
            assert result["controldesk_version"] == "26.2"

    @pytest.mark.asyncio
    async def test_returns_attached_result_on_existing_instance(self) -> None:
        conn = _make_connected_bridge()
        app_mock = conn.get_app.return_value

        with (
            _legacy_settings() as mock_cfg,
            patch(
                "controldesk_mcp.com_bridge.ensure_connected",
                new_callable=AsyncMock,
                return_value=False,
            ),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value="2026-A"),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[app_mock, "2026-A", True, "Normal"],
            ),
        ):
            mock_cfg.return_value.controldesk_version = ""
            mock_cfg.return_value.com_launch_timeout_ms = 30_000
            from controldesk_mcp.services.application_service import start_or_attach

            result = await start_or_attach(AppStartOrAttachInput(make_visible=False))

        assert result["action"] == "attached"
        assert result["is_new_instance"] is False

    @pytest.mark.asyncio
    async def test_returns_error_envelope_on_bridge_error(self) -> None:
        _make_connected_bridge()

        with (
            _legacy_settings() as mock_cfg,
            patch(
                "controldesk_mcp.com_bridge.ensure_connected",
                new_callable=AsyncMock,
                side_effect=BridgeConnectionError("not connected"),
            ),
        ):
            mock_cfg.return_value.controldesk_version = ""
            mock_cfg.return_value.com_launch_timeout_ms = 30_000
            from controldesk_mcp.services.application_service import start_or_attach

            result = await start_or_attach(AppStartOrAttachInput(make_visible=False))

        assert "error_code" in result

    @pytest.mark.asyncio
    async def test_returns_new_instance_on_launch(self) -> None:
        conn = _make_connected_bridge()
        app_mock = conn.get_app.return_value

        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=True) as connect,
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=None),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[[], app_mock, "2026-A", True, "Normal"],
            ),
        ):
            mock_cfg.return_value.controldesk_version = ""
            mock_cfg.return_value.com_launch_timeout_ms = 30_000
            from controldesk_mcp.services.application_service import start_or_attach

            result = await start_or_attach(AppStartOrAttachInput(make_visible=False))

        assert result["action"] == "launched"
        assert result["is_new_instance"] is True
        connect.assert_awaited_once_with("", attach_only=False)


class TestDryRunStartOrAttach:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("connected_version", ["", "2026-A"])
    async def test_attach_only_preview_never_claims_to_launch_or_quit(self, connected_version: str) -> None:
        from controldesk_mcp.services.application_service import dry_run_start_or_attach

        params = AppStartOrAttachInput(controldesk_version="2026-B", attach_only=True, make_visible=False, dry_run=True)
        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=connected_version),
            patch("controldesk_mcp.com_bridge.dispatch", new_callable=AsyncMock, return_value=["2026-B"]) as dispatch,
            patch("controldesk_mcp.services.project_service.project_get_info", new_callable=AsyncMock) as project_info,
        ):
            mock_cfg.return_value.controldesk_version = ""
            result = await dry_run_start_or_attach(params)

        assert isinstance(result, DryRunPreviewResult)
        assert result["current_state"]["attach_only"] is True
        assert result["would_execute"] is (not connected_version)
        if connected_version:
            assert "cannot quit or switch" in result["message"]
            dispatch.assert_not_awaited()
        else:
            assert "without launching or quitting" in result["message"]
            assert result["current_state"]["running_version"] == "2026-B"
            assert result["current_state"]["running_versions"] == ["2026-B"]
            dispatch.assert_awaited_once_with(application_com.get_running_versions)
        project_info.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("explicit", "running", "target", "would_execute"),
        [
            ("", ["2026-B"], "2026-B", True),
            ("", [], "2026-A", False),
            ("2026-A", ["2026-B"], "2026-A", False),
        ],
    )
    async def test_attach_only_preview_resolves_running_version(
        self, explicit: str, running: list[str], target: str, would_execute: bool
    ) -> None:
        from controldesk_mcp.services.application_service import dry_run_start_or_attach

        params = AppStartOrAttachInput(controldesk_version=explicit, attach_only=True, make_visible=False, dry_run=True)
        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=""),
            patch("controldesk_mcp.com_bridge.dispatch", new_callable=AsyncMock, return_value=running),
        ):
            mock_cfg.return_value.controldesk_version = "2026-A"
            result = await dry_run_start_or_attach(params)

        assert result["target"] == target
        assert result["would_execute"] is would_execute
        assert result["current_state"]["running_versions"] == running
        if not would_execute:
            assert "would fail without launching" in result["message"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("force_version_switch", [False, True])
    async def test_disconnected_different_version_preview_matches_action(self, force_version_switch: bool) -> None:
        from controldesk_mcp.com_bridge.domains import application_com
        from controldesk_mcp.services.application_service import dry_run_start_or_attach, start_or_attach

        conn = MagicMock()
        app = conn.get_app.return_value
        params = AppStartOrAttachInput(
            controldesk_version="2024-A",
            make_visible=False,
            force_version_switch=force_version_switch,
        )

        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=""),
            patch("controldesk_mcp.com_bridge.get_connection", return_value=conn),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=["2026-B", app, "24.1", True, "Minimized"],
            ) as mock_dispatch,
            patch("controldesk_mcp.com_bridge.ensure_connected", new_callable=AsyncMock, return_value=False) as connect,
            patch("controldesk_mcp.services.project_service.project_get_info", new_callable=AsyncMock) as project_info,
        ):
            mock_cfg.return_value.controldesk_version = ""
            preview = await dry_run_start_or_attach(params)
            result = await start_or_attach(params)

        assert isinstance(preview, DryRunPreviewResult)
        assert preview["would_execute"] is True
        assert preview["current_state"]["version_switch_required"] is False
        assert preview["current_state"]["running_version"] == "2026-B"
        assert "without explicitly quitting" in preview["message"]
        assert "cannot determine" in preview["message"]
        assert result["action"] == "attached"
        connect.assert_awaited_once_with("2024-A", attach_only=False)
        project_info.assert_not_awaited()
        assert all(call.args[0] is not application_com.quit_application for call in mock_dispatch.await_args_list)

    @pytest.mark.asyncio
    async def test_reports_forced_switch_with_unsaved_project(self) -> None:
        info = ProjectGetInfoResult(
            name="MyProject",
            path="C:\\Projects\\MyProject",
            is_modified=True,
            experiment_count=1,
            timestamp_utc="2024-01-01T00:00:00Z",
        )

        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value="2026-A"),
            patch(
                "controldesk_mcp.services.project_service.project_get_info",
                new_callable=AsyncMock,
                return_value=info,
            ),
        ):
            mock_cfg.return_value.controldesk_version = ""
            from controldesk_mcp.services.application_service import dry_run_start_or_attach

            result = await dry_run_start_or_attach(
                AppStartOrAttachInput(
                    controldesk_version="2024-A",
                    force_version_switch=True,
                    dry_run=True,
                )
            )

        assert isinstance(result, DryRunPreviewResult)
        assert result["would_execute"] is True
        assert result["current_state"]["version_switch_required"] is True
        assert result["current_state"]["is_modified"] is True
        assert "discarded" in result["message"]

    @pytest.mark.asyncio
    async def test_reports_forced_switch_without_open_project_info(self) -> None:
        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value="2026-A"),
            patch(
                "controldesk_mcp.services.project_service.project_get_info",
                new_callable=AsyncMock,
                return_value=ErrorEnvelope(
                    error_code="E001",
                    category="UNKNOWN",
                    message="no project",
                    retryable=False,
                ),
            ),
        ):
            mock_cfg.return_value.controldesk_version = ""
            from controldesk_mcp.services.application_service import dry_run_start_or_attach

            result = await dry_run_start_or_attach(
                AppStartOrAttachInput(
                    controldesk_version="2024-A",
                    force_version_switch=True,
                    dry_run=True,
                )
            )

        assert result["current_state"]["project_open"] is None
        assert result["current_state"]["project_state_available"] is False
        assert "would need to be quit" in result["message"]
        assert "cannot determine whether unsaved changes" in result["message"]

    @pytest.mark.asyncio
    async def test_reports_running_instance_when_bridge_is_disconnected(self) -> None:
        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=""),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                return_value="2026-B",
            ) as mock_dispatch,
        ):
            mock_cfg.return_value.controldesk_version = ""
            from controldesk_mcp.services.application_service import dry_run_start_or_attach

            result = await dry_run_start_or_attach(AppStartOrAttachInput(controldesk_version="2026-B", dry_run=True))

        assert result["current_state"]["running_version"] == "2026-B"
        assert result["current_state"]["version_switch_required"] is False
        assert "connect to ControlDesk 2026-B" in result["message"]
        mock_dispatch.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_start_attach_preview_prefers_running_instance_when_version_is_omitted(self) -> None:
        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.is_version_installed", return_value=True),
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=""),
            patch("controldesk_mcp.com_bridge.dispatch", new_callable=AsyncMock, return_value=["2026-B"]),
        ):
            mock_cfg.return_value.controldesk_version = "2026-A"
            from controldesk_mcp.services.application_service import dry_run_start_or_attach

            result = await dry_run_start_or_attach(AppStartOrAttachInput(dry_run=True))

        assert result["would_execute"] is True
        assert result["target"] == "2026-B"
        assert result["current_state"]["requested_version"] == "2026-B"
        assert result["current_state"]["running_version"] == "2026-B"
        assert "connect to that instance" in result["message"]

    @pytest.mark.asyncio
    async def test_auto_detect_preview_does_not_assume_detected_instance_is_target(self) -> None:
        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=""),
            patch("controldesk_mcp.com_bridge.dispatch", new_callable=AsyncMock, return_value=[]),
        ):
            mock_cfg.return_value.controldesk_version = ""
            from controldesk_mcp.services.application_service import dry_run_start_or_attach

            result = await dry_run_start_or_attach(AppStartOrAttachInput(dry_run=True))

        assert result["would_execute"] is True
        assert "No running ControlDesk instance was detected" in result["message"]
        assert "cannot rule out other instances" in result["message"]

    @pytest.mark.asyncio
    async def test_reports_no_switch_when_nothing_running(self) -> None:
        with (
            _legacy_settings() as mock_cfg,
            patch("controldesk_mcp.com_bridge.get_connected_version", return_value=""),
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                return_value="",
            ),
        ):
            mock_cfg.return_value.controldesk_version = ""
            from controldesk_mcp.services.application_service import dry_run_start_or_attach

            result = await dry_run_start_or_attach(AppStartOrAttachInput(dry_run=True))

        assert result["would_execute"] is True
        assert result["current_state"]["version_switch_required"] is False
        assert "without explicitly quitting anything" in result["message"]


# ── set_window_visible ────────────────────────────────────────────────────────


class TestSetWindowVisible:
    @pytest.mark.asyncio
    async def test_returns_visible_true(self) -> None:
        conn = _make_connected_bridge()
        app_mock = conn.get_app.return_value

        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=[app_mock, None],
        ):
            from controldesk_mcp.services.application_service import set_window_visible

            result = await set_window_visible(AppSetWindowVisibleInput(visible=True))

        assert result["is_now_visible"] is True

    @pytest.mark.asyncio
    async def test_returns_error_on_bridge_timeout(self) -> None:
        _make_connected_bridge()

        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=BridgeTimeoutError("timed out"),
        ):
            from controldesk_mcp.services.application_service import set_window_visible

            result = await set_window_visible(AppSetWindowVisibleInput(visible=True))

        assert "error_code" in result


# ── quit_application ──────────────────────────────────────────────────────────


class TestQuitApplication:
    @pytest.mark.asyncio
    async def test_returns_quit_result(self) -> None:
        from controldesk_mcp.com_bridge.connection import ComConnection, ConnectionState

        conn = ComConnection()
        app_mock = MagicMock()
        conn._state = ConnectionState.CONNECTED
        conn._app = app_mock
        bridge._connection = conn

        def submit_disconnect(operation: Callable[[], None]) -> Future[None]:
            future: Future[None] = Future()
            future.set_result(operation())
            return future

        assert conn.state is ConnectionState.CONNECTED

        with (
            patch(
                "controldesk_mcp.com_bridge.dispatch",
                new_callable=AsyncMock,
                side_effect=[app_mock, None],
            ),
            patch(
                "controldesk_mcp.com_bridge.disconnect_for_switch",
                new_callable=AsyncMock,
                wraps=bridge.disconnect_for_switch,
            ) as disconnect,
            patch("controldesk_mcp.com_bridge._sta.get_sta_thread") as get_sta_thread,
        ):
            get_sta_thread.return_value.submit.side_effect = submit_disconnect
            from controldesk_mcp.services.application_service import quit_application

            result = await quit_application(AppQuitInput())

        assert "timestamp_utc" in result
        disconnect.assert_awaited_once()
        get_sta_thread.return_value.submit.assert_called_once_with(conn.disconnect)
        assert conn.state is ConnectionState.DISCONNECTED
        assert conn._app is None

    @pytest.mark.asyncio
    async def test_returns_error_on_bridge_error(self) -> None:
        _make_connected_bridge()

        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=BridgeConnectionError("disconnected"),
        ):
            from controldesk_mcp.services.application_service import quit_application

            result = await quit_application(AppQuitInput())

        assert "error_code" in result


# ── dry_run_quit_application ────────────────────────────────────────


class TestDryRunQuitApplication:
    @pytest.mark.asyncio
    async def test_reports_would_lose_changes_when_unsaved_and_not_saving(self) -> None:
        info = ProjectGetInfoResult(
            name="MyProject",
            path="C:\\Projects\\MyProject",
            is_modified=True,
            experiment_count=1,
            timestamp_utc="2024-01-01T00:00:00Z",
        )

        with patch(
            "controldesk_mcp.services.project_service.project_get_info",
            new_callable=AsyncMock,
            return_value=info,
        ):
            from controldesk_mcp.services.application_service import dry_run_quit_application

            result = await dry_run_quit_application(AppQuitInput(save_all_projects=False, dry_run=True))

        assert result["would_execute"] is True
        assert result["current_state"]["is_modified"] is True
        assert "discarded" in result["message"]

    @pytest.mark.asyncio
    async def test_reports_clean_quit_when_no_unsaved_changes(self) -> None:
        info = ProjectGetInfoResult(
            name="MyProject",
            path="C:\\Projects\\MyProject",
            is_modified=False,
            experiment_count=1,
            timestamp_utc="2024-01-01T00:00:00Z",
        )

        with patch(
            "controldesk_mcp.services.project_service.project_get_info",
            new_callable=AsyncMock,
            return_value=info,
        ):
            from controldesk_mcp.services.application_service import dry_run_quit_application

            result = await dry_run_quit_application(AppQuitInput(dry_run=True))

        assert result["current_state"]["is_modified"] is False

    @pytest.mark.asyncio
    async def test_reports_no_project_open(self) -> None:
        with patch(
            "controldesk_mcp.services.project_service.project_get_info",
            new_callable=AsyncMock,
            return_value=ErrorEnvelope(
                error_code="BRIDGE_NO_PROJECT", category="PRECONDITION", message="no project", retryable=False
            ),
        ):
            from controldesk_mcp.services.application_service import dry_run_quit_application

            result = await dry_run_quit_application(AppQuitInput(dry_run=True))

        assert result["current_state"]["project_open"] is False

    @pytest.mark.asyncio
    async def test_preserves_project_query_errors(self) -> None:
        error = ErrorEnvelope(
            error_code="BRIDGE_COM_ERROR", category="OPERATION", message="IsModified failed", retryable=False
        )
        with patch(
            "controldesk_mcp.services.project_service.project_get_info",
            new_callable=AsyncMock,
            return_value=error,
        ):
            from controldesk_mcp.services.application_service import dry_run_quit_application

            result = await dry_run_quit_application(AppQuitInput(dry_run=True))

        assert result is error


# ── get_window_visibility ─────────────────────────────────────────────────────


class TestGetWindowVisibility:
    @pytest.mark.asyncio
    async def test_returns_visibility_state(self) -> None:
        conn = _make_connected_bridge()
        app_mock = conn.get_app.return_value

        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=[app_mock, True],
        ):
            from controldesk_mcp.services.application_service import get_window_visibility

            result = await get_window_visibility()

        assert result["is_visible"] is True


# ── get_logs ─────────────────────────────────────────────────────────────────


class TestGetLogs:
    @pytest.mark.asyncio
    async def test_returns_files_sorted_newest_first_and_limited(self, tmp_path: Path) -> None:
        log_dir = tmp_path / "Log"
        log_dir.mkdir(parents=True)

        older = log_dir / "ControlDesk.20240101.log"
        older.write_text("older", encoding="utf-8")
        newer = log_dir / "ControlDesk.20240102.log"
        newer.write_text("newer", encoding="utf-8")

        os.utime(older, (1_700_000_000, 1_700_000_000))
        os.utime(newer, (1_800_000_000, 1_800_000_000))

        with patch(
            "controldesk_mcp.services.application_service._discover_candidate_log_folders",
            return_value=[log_dir],
        ):
            from controldesk_mcp.services.application_service import get_logs

            result = await get_logs(AppGetLogsInput(limit=1, newest_first=True))

        assert result["status"] == "ok"
        assert result["total_found"] == 1
        assert result["files"][0]["name"] == "ControlDesk.20240102.log"

    @pytest.mark.asyncio
    async def test_returns_empty_when_no_logs_found(self, tmp_path: Path) -> None:
        log_dir = tmp_path / "Log"
        log_dir.mkdir(parents=True)

        with patch(
            "controldesk_mcp.services.application_service._discover_candidate_log_folders",
            return_value=[log_dir],
        ):
            from controldesk_mcp.services.application_service import get_logs

            result = await get_logs(AppGetLogsInput())

        assert result["status"] == "ok"
        assert result["total_found"] == 0
        assert result["files"] == []

    @pytest.mark.asyncio
    async def test_uses_log_folder_override(self, tmp_path: Path) -> None:
        override_dir = tmp_path / "override" / "Log"
        override_dir.mkdir(parents=True)
        log_file = override_dir / "ControlDesk.20240702.log"
        log_file.write_text("log", encoding="utf-8")

        with patch(
            "controldesk_mcp.services.application_service._discover_candidate_log_folders",
            return_value=[],
        ):
            from controldesk_mcp.services.application_service import get_logs

            result = await get_logs(AppGetLogsInput(log_folder_override=str(override_dir)))

        assert result["status"] == "ok"
        assert result["total_found"] == 1
        assert result["files"][0]["path"].endswith("ControlDesk.20240702.log")

    @pytest.mark.asyncio
    async def test_pages_with_offset_and_stable_order_for_equal_mtimes(self, tmp_path: Path) -> None:
        log_dir = tmp_path / "Log"
        log_dir.mkdir(parents=True)
        for name in ("ControlDesk.c.log", "ControlDesk.a.log", "ControlDesk.b.log"):
            path = log_dir / name
            path.write_text(name, encoding="utf-8")
            os.utime(path, (1_700_000_000, 1_700_000_000))

        with patch(
            "controldesk_mcp.services.application_service._discover_candidate_log_folders",
            return_value=[log_dir],
        ):
            from controldesk_mcp.services.application_service import get_logs

            first = await get_logs(AppGetLogsInput(limit=2, newest_first=False))
            last = await get_logs(AppGetLogsInput(limit=2, offset=first["next_offset"], newest_first=False))

        assert [f["name"] for f in first["files"]] == ["ControlDesk.a.log", "ControlDesk.b.log"]
        assert (first["total_found"], first["total_available"], first["has_more"], first["next_offset"]) == (
            2,
            3,
            True,
            2,
        )
        assert [f["name"] for f in last["files"]] == ["ControlDesk.c.log"]
        assert (last["offset"], last["total_found"], last["has_more"], last["next_offset"]) == (2, 1, False, None)

    @pytest.mark.asyncio
    async def test_enumeration_failure_does_not_echo_exception_text(self) -> None:
        with (
            patch(
                "controldesk_mcp.services.application_service._discover_candidate_log_folders",
                side_effect=PermissionError(r"secret C:\Users\someone\Log"),
            ),
        ):
            from controldesk_mcp.services.application_service import get_logs

            result = await get_logs(AppGetLogsInput())

        assert result["error_code"] == "LOG_ENUMERATION_FAILED"
        assert "secret" not in result["message"]
