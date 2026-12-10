"""Unit tests for recorder MCP tools.

Tests verify tool annotations and parameter marshalling.
Service functions are mocked to verify integration.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import pytest
from mcp import Client
from mcp.types import TextContent

from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.measurement import RecorderConditionSnapshot, StartConditionSnapshot
from controldesk_mcp.models.recorder import (
    RecorderConfigManageAction,
    RecorderConfigManageInput,
    RecorderMainAddSignalResult,
    RecorderMainConfigureResult,
    RecorderMainExportResult,
    RecorderMainGetStateResult,
    RecorderMainImportSignalsResult,
    RecorderMainInvokeTriggerResult,
    RecorderMainListSignalsResult,
    RecorderMainManageAction,
    RecorderMainManageInput,
    RecorderMainRemoveSignalResult,
    RecorderMainStartInput,
    RecorderMainStartResult,
    RecorderMainStopInput,
    RecorderMainStopResult,
    RecorderQueryAction,
    RecorderQueryInput,
    RecorderSignalManageAction,
    RecorderSignalManageInput,
)

_TS = "2024-01-01T00:00:00Z"
_ERROR = ErrorEnvelope(error_code="E001", category="UNKNOWN", message="fail", retryable=False)


def _patch_svc(method: str, *, return_value):
    return patch(
        f"controldesk_mcp.services.recorder_service.{method}",
        new_callable=AsyncMock,
        return_value=return_value,
    )


class TestRecorderMainStart:
    @pytest.mark.asyncio
    async def test_calls_service(self) -> None:
        expected = RecorderMainStartResult(
            started=True,
            base_filename="Recording.mf4",
            with_trigger=False,
            state="Running",
            timestamp_utc=_TS,
        )
        with _patch_svc("start_recorder", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_main_start

            result = await recorder_main_start(RecorderMainStartInput())

        assert isinstance(result, RecorderMainStartResult)
        assert result["started"] is True
        assert result["state"] == "Running"

    @pytest.mark.asyncio
    async def test_returns_error_envelope(self) -> None:
        with _patch_svc("start_recorder", return_value=_ERROR):
            from controldesk_mcp.tools.recorder.management import recorder_main_start

            result = await recorder_main_start(RecorderMainStartInput())

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "E001"

    @pytest.mark.asyncio
    async def test_dry_run_delegates_to_preview_without_starting(self) -> None:
        from controldesk_mcp.models.base import DryRunPreviewResult

        preview = DryRunPreviewResult(
            tool="recorder_main_start",
            action="start",
            target="main_recorder",
            would_execute=True,
            current_state={"state": "Stopped", "is_running": False},
            message="Recorder is not running — start would succeed.",
        )
        with (
            _patch_svc("dry_run_start_recorder", return_value=preview) as mock_dry_run,
            _patch_svc("start_recorder", return_value=_ERROR) as mock_start,
        ):
            from controldesk_mcp.tools.recorder.management import recorder_main_start

            result = await recorder_main_start(RecorderMainStartInput(dry_run=True))

        assert isinstance(result, DryRunPreviewResult)
        assert result["would_execute"] is True
        mock_dry_run.assert_awaited_once()
        mock_start.assert_not_awaited()


class TestRecorderMainStop:
    @pytest.mark.asyncio
    async def test_calls_service(self) -> None:
        expected = RecorderMainStopResult(
            stopped=True,
            output_files=["C:\\Recordings\\Recording.mf4"],
            timestamp_utc=_TS,
        )
        with _patch_svc("stop_recorder", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_main_stop

            result = await recorder_main_stop(RecorderMainStopInput())

        assert isinstance(result, RecorderMainStopResult)
        assert result["stopped"] is True
        assert len(result["output_files"]) == 1

    @pytest.mark.asyncio
    async def test_returns_error_envelope(self) -> None:
        with _patch_svc("stop_recorder", return_value=_ERROR):
            from controldesk_mcp.tools.recorder.management import recorder_main_stop

            result = await recorder_main_stop(RecorderMainStopInput())

        assert isinstance(result, ErrorEnvelope)

    @pytest.mark.asyncio
    async def test_dry_run_delegates_to_preview_without_stopping(self) -> None:
        from controldesk_mcp.models.base import DryRunPreviewResult

        preview = DryRunPreviewResult(
            tool="recorder_main_stop",
            action="stop",
            target="main_recorder",
            would_execute=True,
            current_state={"state": "Running", "is_running": True},
            message="Recorder is running — stop would succeed.",
        )
        with (
            _patch_svc("dry_run_stop_recorder", return_value=preview) as mock_dry_run,
            _patch_svc("stop_recorder", return_value=_ERROR) as mock_stop,
        ):
            from controldesk_mcp.tools.recorder.management import recorder_main_stop

            result = await recorder_main_stop(RecorderMainStopInput(dry_run=True))

        assert isinstance(result, DryRunPreviewResult)
        assert result["would_execute"] is True
        mock_dry_run.assert_awaited_once()
        mock_stop.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_stop_metadata", [False, True])
async def test_recorder_partial_success_warnings_survive_mcp_serialization(fail_stop_metadata: bool) -> None:
    from controldesk_mcp.server.app import mcp

    recorder = MagicMock(spec_set=["Start", "Stop", "BaseFileName", "State", "LastRecordedFiles"])
    recorder.State = 0
    recorder.Start.side_effect = lambda *_args: setattr(recorder, "State", 1)
    error = Exception(-2147312566, "Type library cannot be loaded")
    setattr(type(recorder), "BaseFileName", PropertyMock(side_effect=error))
    if fail_stop_metadata:
        setattr(type(recorder), "LastRecordedFiles", PropertyMock(side_effect=error))
    else:
        recorder.LastRecordedFiles = ("previous.mf4",)
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))
    connection = SimpleNamespace(get_app=lambda: app)

    async def dispatch_fake(fn, *args):
        return fn(*args)

    with (
        patch("controldesk_mcp.com_bridge.get_connection", return_value=connection),
        patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
    ):
        async with Client(mcp, mode="legacy") as client:
            start_result = await client.call_tool("controldesk_recorder_main_start", {"params": {"with_trigger": True}})
            stop_result = await client.call_tool("controldesk_recorder_main_stop", {"params": {}})

    recorder.Start.assert_called_once_with(True, False)
    recorder.Stop.assert_called_once_with()
    assert not start_result.is_error and not stop_result.is_error
    assert len(start_result.content) == len(stop_result.content) == 1
    assert isinstance(start_result.content[0], TextContent)
    assert isinstance(stop_result.content[0], TextContent)
    start_payload = json.loads(start_result.content[0].text)
    stop_payload = json.loads(stop_result.content[0].text)
    assert start_payload["started"] is True and start_payload["state"] == "WaitingForTrigger"
    assert start_payload["base_filename"] is None
    assert any("COM_TYPE_LIBRARY_UNAVAILABLE" in warning for warning in start_payload["warnings"])
    assert stop_payload["stopped"] is True and stop_payload["output_files"] is None
    if fail_stop_metadata:
        assert stop_payload["last_recorded_files"] is None
        assert any("COM_TYPE_LIBRARY_UNAVAILABLE" in warning for warning in stop_payload["warnings"])
    else:
        assert stop_payload["last_recorded_files"] == ["previous.mf4"]
    assert any("not necessarily" in warning for warning in stop_payload["warnings"])


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_recorder_start_targets_current_experiment_after_configuration(mode: str) -> None:
    from controldesk_mcp.server.app import mcp

    previous = SimpleNamespace(
        Start=MagicMock(),
        BaseFileName="old.mf4",
        AutomaticNamingEnabled=True,
        AutomaticNamingStartIndex=7,
        AutomaticNamingMinimumDigits=3,
        AddToExperimentEnabled=True,
        OpenInMeasurementDataPoolEnabled=True,
        WriteToFileEnabled=True,
        AutomaticSignalConfigurationEnabled=False,
        Description="",
    )
    current = SimpleNamespace(Start=MagicMock(), BaseFileName="current.mf4", State=0)
    current.Start.side_effect = lambda *_args: setattr(current, "State", 2)
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=previous))
    connection = SimpleNamespace(get_app=lambda: app)

    async def dispatch_fake(fn, *args):
        return fn(*args)

    with (
        patch("controldesk_mcp.com_bridge.get_connection", return_value=connection),
        patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
    ):
        async with Client(mcp, mode=mode) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            configured = await client.call_tool(
                "controldesk_recorder_main_manage",
                {"params": {"action": "configure", "base_filename": "previous.mf4"}},
            )
            app.MeasurementDataManagement.MainRecorder = current
            result = await client.call_tool("controldesk_recorder_main_start", {"params": {}})

    start_schema = tools["controldesk_recorder_main_start"].input_schema
    params_schema = start_schema["$defs"]["RecorderMainStartInput"]["properties"]
    assert params_schema["overwrite_existing"]["default"] is False
    assert "never appends" in params_schema["overwrite_existing"]["description"]
    assert not configured.is_error and not result.is_error
    assert isinstance(result.content[0], TextContent)
    assert json.loads(result.content[0].text)["base_filename"] == "current.mf4"
    previous.Start.assert_not_called()
    current.Start.assert_called_once_with(False, False)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_running_recording_stop_reports_its_files_and_duration(
    mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from controldesk_mcp.server.app import mcp

    monkeypatch.setattr(mcp, "output_schemas", True)  # this test also covers the opt-in output schemas
    recorder = SimpleNamespace(State=2, LastRecordedFiles=("previous.mf4",), ElapsedTime=6.6)

    def stop() -> None:
        recorder.State = 0
        recorder.LastRecordedFiles = ("rec1_003.mf4",)

    recorder.Stop = MagicMock(side_effect=stop)
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))
    connection = SimpleNamespace(get_app=lambda: app)

    async def dispatch_fake(fn, *args):
        return fn(*args)

    with (
        patch("controldesk_mcp.com_bridge.get_connection", return_value=connection),
        patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
    ):
        async with Client(mcp, mode=mode) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            stop_result = await client.call_tool("controldesk_recorder_main_stop", {"params": {}})
            state_result = await client.call_tool("controldesk_recorder_query", {"params": {"action": "get_state"}})

    assert "elapsed_time_s" in json.dumps(tools["controldesk_recorder_main_stop"].output_schema)
    assert "elapsed_time_s" in json.dumps(tools["controldesk_recorder_query"].output_schema)
    assert not stop_result.is_error and not state_result.is_error
    stop_payload = stop_result.structured_content["result"]
    assert stop_payload["output_files"] == ["rec1_003.mf4"]
    assert stop_payload["elapsed_time_s"] == 6.6
    assert stop_payload["warnings"] == []
    state_payload = state_result.structured_content["result"]
    assert state_payload["state"] == "Idling"
    assert state_payload["elapsed_time_s"] == 6.6


class TestRecorderQuery:
    @pytest.mark.asyncio
    async def test_get_state(self) -> None:
        expected = RecorderMainGetStateResult(
            state="Idling",
            is_running=False,
            last_recorded_files=[],
            timestamp_utc=_TS,
        )
        with _patch_svc("get_state", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_query

            result = await recorder_query(RecorderQueryInput(action=RecorderQueryAction.get_state))

        assert isinstance(result, RecorderMainGetStateResult)
        assert result["state"] == "Idling"
        assert result["is_running"] is False

    @pytest.mark.asyncio
    async def test_get_state_returns_error(self) -> None:
        with _patch_svc("get_state", return_value=_ERROR):
            from controldesk_mcp.tools.recorder.management import recorder_query

            result = await recorder_query(RecorderQueryInput(action=RecorderQueryAction.get_state))

        assert isinstance(result, ErrorEnvelope)

    @pytest.mark.asyncio
    async def test_get_condition(self) -> None:
        expected = RecorderConditionSnapshot(
            enabled=True,
            condition_type="TimeLimit",
            time_limit_seconds=6.6,
            start_condition=StartConditionSnapshot(
                enabled=False,
                trigger_rule_name=None,
                trigger_delay_seconds=0.0,
                recording_cycles=1,
            ),
        )
        with _patch_svc("get_stop_condition", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_query

            result = await recorder_query(RecorderQueryInput(action=RecorderQueryAction.get_condition))

        assert isinstance(result, RecorderConditionSnapshot)
        assert result.enabled is True
        assert result.time_limit_seconds == 6.6
        assert result.start_condition.enabled is False

    @pytest.mark.asyncio
    async def test_get_condition_returns_error(self) -> None:
        with _patch_svc("get_stop_condition", return_value=_ERROR):
            from controldesk_mcp.tools.recorder.management import recorder_query

            result = await recorder_query(RecorderQueryInput(action=RecorderQueryAction.get_condition))

        assert isinstance(result, ErrorEnvelope)


class TestRecorderMainManage:
    @pytest.mark.asyncio
    async def test_configure(self) -> None:
        settings = {
            "base_filename": "Recording.mf4",
            "automatic_naming_enabled": False,
            "automatic_naming_start_index": 1,
            "automatic_naming_minimum_digits": 3,
            "add_to_experiment_enabled": False,
            "open_in_data_pool_enabled": False,
            "write_to_file_enabled": True,
            "automatic_signal_configuration_enabled": True,
            "description": "",
        }
        expected = RecorderMainConfigureResult(configured=True, **settings, previous=settings, timestamp_utc=_TS)
        with _patch_svc("configure_main_recorder", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_main_manage

            result = await recorder_main_manage(
                RecorderMainManageInput(
                    action=RecorderMainManageAction.configure,
                    base_filename="Recording.mf4",
                )
            )

        assert isinstance(result, RecorderMainConfigureResult)
        assert result["configured"] is True
        assert result["base_filename"] == "Recording.mf4"

    @pytest.mark.asyncio
    async def test_configure_missing_base_filename(self) -> None:
        from controldesk_mcp.tools.recorder.management import recorder_main_manage

        result = await recorder_main_manage(
            RecorderMainManageInput(
                action=RecorderMainManageAction.configure,
                base_filename=None,
            )
        )

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_configure_returns_error(self) -> None:
        with _patch_svc("configure_main_recorder", return_value=_ERROR):
            from controldesk_mcp.tools.recorder.management import recorder_main_manage

            result = await recorder_main_manage(
                RecorderMainManageInput(
                    action=RecorderMainManageAction.configure,
                    base_filename="Recording.mf4",
                )
            )

        assert isinstance(result, ErrorEnvelope)

    @pytest.mark.asyncio
    async def test_invoke_trigger(self) -> None:
        expected = RecorderMainInvokeTriggerResult(
            triggered=True,
            state="Running",
            timestamp_utc=_TS,
        )
        with _patch_svc("invoke_trigger", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_main_manage

            result = await recorder_main_manage(RecorderMainManageInput(action=RecorderMainManageAction.invoke_trigger))

        assert isinstance(result, RecorderMainInvokeTriggerResult)
        assert result["triggered"] is True
        assert result["state"] == "Running"

    @pytest.mark.asyncio
    async def test_invoke_trigger_returns_error(self) -> None:
        with _patch_svc("invoke_trigger", return_value=_ERROR):
            from controldesk_mcp.tools.recorder.management import recorder_main_manage

            result = await recorder_main_manage(RecorderMainManageInput(action=RecorderMainManageAction.invoke_trigger))

        assert isinstance(result, ErrorEnvelope)


class TestRecorderSignalManage:
    @pytest.mark.asyncio
    async def test_add_signal(self) -> None:
        expected = RecorderMainAddSignalResult(
            added=True,
            connection_path="XCP(5ms)://control_out",
            timestamp_utc=_TS,
        )
        with _patch_svc("add_signal", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_signal_manage

            result = await recorder_signal_manage(
                RecorderSignalManageInput(
                    action=RecorderSignalManageAction.add_signal,
                    connection_path="XCP(5ms)://control_out",
                )
            )

        assert isinstance(result, RecorderMainAddSignalResult)
        assert result["added"] is True
        assert result["connection_path"] == "XCP(5ms)://control_out"

    @pytest.mark.asyncio
    async def test_add_signal_missing_connection_path(self) -> None:
        from controldesk_mcp.tools.recorder.management import recorder_signal_manage

        result = await recorder_signal_manage(
            RecorderSignalManageInput(
                action=RecorderSignalManageAction.add_signal,
                connection_path=None,
            )
        )

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_remove_signal(self) -> None:
        expected = RecorderMainRemoveSignalResult(
            removed=True,
            connection_path="XCP(5ms)://control_out",
            timestamp_utc=_TS,
        )
        with _patch_svc("remove_signal", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_signal_manage

            result = await recorder_signal_manage(
                RecorderSignalManageInput(
                    action=RecorderSignalManageAction.remove_signal,
                    connection_path="XCP(5ms)://control_out",
                )
            )

        assert isinstance(result, RecorderMainRemoveSignalResult)
        assert result["removed"] is True

    @pytest.mark.asyncio
    async def test_remove_signal_missing_connection_path(self) -> None:
        from controldesk_mcp.tools.recorder.management import recorder_signal_manage

        result = await recorder_signal_manage(
            RecorderSignalManageInput(
                action=RecorderSignalManageAction.remove_signal,
                connection_path=None,
            )
        )

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_list_signals(self) -> None:
        signals = [{"connection_path": "XCP(5ms)://control_out", "platform_name": "XCP"}]
        expected = RecorderMainListSignalsResult(total_count=1, signals=signals)
        with _patch_svc("list_signals", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_signal_manage

            result = await recorder_signal_manage(
                RecorderSignalManageInput(action=RecorderSignalManageAction.list_signals)
            )

        assert isinstance(result, RecorderMainListSignalsResult)
        assert result["total_count"] == 1
        assert result["signals"] == signals

    @pytest.mark.asyncio
    async def test_list_signals_returns_error(self) -> None:
        with _patch_svc("list_signals", return_value=_ERROR):
            from controldesk_mcp.tools.recorder.management import recorder_signal_manage

            result = await recorder_signal_manage(
                RecorderSignalManageInput(action=RecorderSignalManageAction.list_signals)
            )

        assert isinstance(result, ErrorEnvelope)


class TestRecorderConfigManage:
    @pytest.mark.asyncio
    async def test_export(self) -> None:
        expected = RecorderMainExportResult(
            exported=True,
            full_path="C:\\Recordings\\recorder_config.mf4r",
            timestamp_utc=_TS,
        )
        with _patch_svc("export_recorder", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_config_manage

            result = await recorder_config_manage(
                RecorderConfigManageInput(
                    action=RecorderConfigManageAction.export,
                    full_path="C:\\Recordings\\recorder_config.mf4r",
                )
            )

        assert isinstance(result, RecorderMainExportResult)
        assert result["exported"] is True
        assert result["full_path"] == "C:\\Recordings\\recorder_config.mf4r"

    @pytest.mark.asyncio
    async def test_import_signals(self) -> None:
        expected = RecorderMainImportSignalsResult(
            imported=True,
            full_path="C:\\Recordings\\recorder_config.mf4r",
            timestamp_utc=_TS,
        )
        with _patch_svc("import_signals_from_file", return_value=expected):
            from controldesk_mcp.tools.recorder.management import recorder_config_manage

            result = await recorder_config_manage(
                RecorderConfigManageInput(
                    action=RecorderConfigManageAction.import_signals,
                    full_path="C:\\Recordings\\recorder_config.mf4r",
                )
            )

        assert isinstance(result, RecorderMainImportSignalsResult)
        assert result["imported"] is True

    @pytest.mark.asyncio
    async def test_missing_full_path_returns_error(self) -> None:
        from controldesk_mcp.tools.recorder.management import recorder_config_manage

        result = await recorder_config_manage(
            RecorderConfigManageInput(
                action=RecorderConfigManageAction.export,
                full_path=None,
            )
        )

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_export_returns_error(self) -> None:
        with _patch_svc("export_recorder", return_value=_ERROR):
            from controldesk_mcp.tools.recorder.management import recorder_config_manage

            result = await recorder_config_manage(
                RecorderConfigManageInput(
                    action=RecorderConfigManageAction.export,
                    full_path="C:\\Recordings\\recorder_config.mf4r",
                )
            )

        assert isinstance(result, ErrorEnvelope)


class TestRecorderInputModels:
    def test_manage_input_instantiates(self) -> None:
        assert RecorderMainManageInput(action=RecorderMainManageAction.configure) is not None
        assert RecorderQueryInput(action=RecorderQueryAction.get_state) is not None
        assert RecorderConfigManageInput(action=RecorderConfigManageAction.export) is not None

    def test_signal_manage_input_instantiates(self) -> None:
        assert RecorderSignalManageInput(action=RecorderSignalManageAction.list_signals) is not None

    def test_start_stop_instantiate(self) -> None:
        assert RecorderMainStartInput() is not None
        assert RecorderMainStopInput() is not None
