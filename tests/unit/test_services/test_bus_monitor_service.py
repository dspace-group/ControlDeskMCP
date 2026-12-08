"""Unit tests for controldesk_mcp.services.bus_monitor_service.

Tests mock com_bridge.dispatch; no real COM is invoked.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import controldesk_mcp.com_bridge as bridge
from controldesk_mcp.com_bridge.errors import BridgeConnectionError, BridgeOperationError, BridgePreconditionError
from controldesk_mcp.models.bus_monitor import (
    BusMonitorClearAllInput,
    BusMonitorCreateInput,
    BusMonitorListInput,
    BusMonitorSaveDataWithTimeAxisInput,
    BusMonitorStartInput,
    BusType,
    TimeAxis,
)

# ── Fixtures ──────────────────────────────────────────────────────────────────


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
    bridge._connection = conn
    return conn


# ── create_monitor ────────────────────────────────────────────────────────────


class TestCreateMonitor:
    @pytest.mark.asyncio
    async def test_returns_monitor_result_on_success(self) -> None:
        conn = _make_connected_bridge()
        app_mock = conn.get_app.return_value
        com_result = {"monitor_name": "CANMonitor", "system_index": 0, "bus_type": "CAN"}

        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=[app_mock, com_result],
        ):
            from controldesk_mcp.services.bus_monitor_service import create_monitor

            result = await create_monitor(
                BusMonitorCreateInput(monitor_name="CANMonitor", system_index=0, bus_type=BusType.CAN)
            )

        assert result["monitor_name"] == "CANMonitor"
        assert "timestamp_utc" in result

    @pytest.mark.asyncio
    async def test_returns_error_on_bridge_error(self) -> None:
        _make_connected_bridge()

        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=BridgeConnectionError("disc"),
        ):
            from controldesk_mcp.services.bus_monitor_service import create_monitor

            result = await create_monitor(
                BusMonitorCreateInput(monitor_name="CANMonitor", system_index=0, bus_type=BusType.CAN)
            )

        assert "error_code" in result


# ── start_monitor ─────────────────────────────────────────────────────────────


class TestStartMonitor:
    @pytest.mark.asyncio
    async def test_returns_start_result(self) -> None:
        conn = _make_connected_bridge()
        app_mock = conn.get_app.return_value

        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=[app_mock, None],
        ):
            from controldesk_mcp.services.bus_monitor_service import start_monitor

            result = await start_monitor(
                BusMonitorStartInput(monitor_name="CANMonitor", system_index=0, bus_type=BusType.CAN)
            )

        assert result["monitor_name"] == "CANMonitor"
        assert "timestamp_utc" in result


# ── list_monitors ─────────────────────────────────────────────────────────────


class TestListMonitors:
    @pytest.mark.asyncio
    async def test_returns_monitors_list(self) -> None:
        conn = _make_connected_bridge()
        app_mock = conn.get_app.return_value

        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=[app_mock, [{"monitor_name": "CANMonitor"}]],
        ):
            from controldesk_mcp.services.bus_monitor_service import list_monitors

            result = await list_monitors(BusMonitorListInput(system_index=0, bus_type=BusType.CAN))

        assert result["total_count"] == 1


# ── save_monitor_data_with_time_axis ──────────────────────────────────────────


class TestSaveMonitorDataWithTimeAxis:
    @pytest.mark.asyncio
    async def test_forwards_canonical_time_axis(self) -> None:
        conn = _make_connected_bridge()
        app = conn.get_app.return_value
        response = {"monitor_name": "Monitor", "output_file_path": "out.mf4", "time_axis": "SyncTime"}
        with patch(
            "controldesk_mcp.com_bridge.dispatch", new_callable=AsyncMock, side_effect=[app, response]
        ) as dispatch:
            from controldesk_mcp.services.bus_monitor_service import save_monitor_data_with_time_axis

            result = await save_monitor_data_with_time_axis(
                BusMonitorSaveDataWithTimeAxisInput(
                    monitor_name="Monitor",
                    system_index=0,
                    bus_type=BusType.Ethernet,
                    output_file_path="out.mf4",
                    time_axis=TimeAxis.SyncTime,
                )
            )
        assert dispatch.call_args.args[2:] == ("Monitor", 0, "Ethernet", "out.mf4", "SyncTime")
        assert result["time_axis"] == "SyncTime"


# ── clear_all_monitors — confirm guard ────────────────────────────────────────


class TestClearAllMonitors:
    @pytest.mark.asyncio
    async def test_aborts_without_confirm(self) -> None:
        _make_connected_bridge()

        from controldesk_mcp.services.bus_monitor_service import clear_all_monitors

        result = await clear_all_monitors(BusMonitorClearAllInput(confirm=False, system_index=0, bus_type=BusType.CAN))

        assert result.get("cleared") is False or "aborted" in str(result).lower()


# ── dry_run_create_monitor ──────────────────────────────────────────


class TestDryRunCreateMonitor:
    @pytest.mark.asyncio
    async def test_reports_would_execute_when_no_conflict(self) -> None:
        conn = _make_connected_bridge()

        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=[
                conn.get_app.return_value,
                BridgePreconditionError("Monitor not found.", error_code="BRIDGE_MONITOR_NOT_FOUND"),
            ],
        ) as dispatch:
            from controldesk_mcp.services.bus_monitor_service import dry_run_create_monitor

            result = await dry_run_create_monitor(
                BusMonitorCreateInput(
                    monitor_name="CANMonitor",
                    system_index=0,
                    bus_type=BusType.CAN,
                    dry_run=True,
                    bus_platform_index=2,
                    physical_bus_access_index=3,
                )
            )

        assert result["would_execute"] is True
        assert result["current_state"]["already_exists"] is False
        assert "would succeed" not in result["message"]
        assert dispatch.call_args.args[2:] == ("CANMonitor", 0, "CAN", 2, 3)
        assert dispatch.await_count == 2

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "error",
        [
            BridgeConnectionError("Connection lost.", hresult=0x80010108),
            BridgeOperationError("State read failed.", recovery_hint="Inspect the bus configuration."),
            BridgePreconditionError("Bus access not found.", error_code="BRIDGE_BUS_ACCESS_NOT_FOUND"),
        ],
    )
    async def test_preserves_query_errors(self, error) -> None:
        from controldesk_mcp.models.envelope_builder import build_envelope
        from controldesk_mcp.services.bus_monitor_service import dry_run_create_monitor

        conn = _make_connected_bridge()
        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=[conn.get_app.return_value, error],
        ) as dispatch:
            result = await dry_run_create_monitor(
                BusMonitorCreateInput(monitor_name="CANMonitor", system_index=0, bus_type=BusType.CAN, dry_run=True)
            )

        assert result == build_envelope(error)
        assert dispatch.await_count == 2

    @pytest.mark.asyncio
    async def test_reports_would_not_execute_when_already_exists(self) -> None:
        conn = _make_connected_bridge()
        app_mock = conn.get_app.return_value
        existing_state = {
            "monitor_name": "CANMonitor",
            "state": "Stopped",
            "is_running": False,
            "timestamp_utc": "2024-01-01T00:00:00Z",
        }

        with patch(
            "controldesk_mcp.com_bridge.dispatch",
            new_callable=AsyncMock,
            side_effect=[app_mock, existing_state],
        ):
            from controldesk_mcp.services.bus_monitor_service import dry_run_create_monitor

            result = await dry_run_create_monitor(
                BusMonitorCreateInput(monitor_name="CANMonitor", system_index=0, bus_type=BusType.CAN, dry_run=True)
            )

        assert result["would_execute"] is False
        assert result["current_state"]["already_exists"] is True
