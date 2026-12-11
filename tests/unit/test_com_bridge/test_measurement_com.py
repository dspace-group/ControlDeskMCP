"""Offline tests for the measurement-state COM bridge."""

from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock

import pytest

from controldesk_mcp.com_bridge.domains.measurement_com import (
    add_raster,
    configure_time_limit_condition,
    get_configuration,
    get_measurement_state,
    get_stop_condition,
    list_data_loggers,
    list_rasters,
    list_recordings,
    list_signals,
    preview_start_measurement,
    preview_stop_measurement,
    remove_raster,
    run_data_logger_action,
    signal_add,
    start_measurement,
    stop_measurement,
)
from controldesk_mcp.com_bridge.errors import BridgeError


def _lifecycle_app(
    states: list[object],
    platforms: list[object] | None = None,
    signal_count: object = 1,
) -> tuple[SimpleNamespace, MagicMock]:
    mdm = MagicMock()
    type(mdm).IsMeasuring = PropertyMock(side_effect=states)
    mdm.MeasurementConfiguration = SimpleNamespace(Signals=SimpleNamespace(Count=signal_count))
    items = (
        [SimpleNamespace(Name="Platform", ConnectionState=0, MeasurementState=0)] if platforms is None else platforms
    )
    for platform in items:
        if not hasattr(platform, "ConnectionState"):
            platform.ConnectionState = 0
    collection = SimpleNamespace(Count=len(items), Item=items.__getitem__)
    app = SimpleNamespace(MeasurementDataManagement=mdm, ActiveExperiment=SimpleNamespace(Platforms=collection))
    return app, mdm


def test_start_reports_only_observed_measuring_platforms() -> None:
    app, mdm = _lifecycle_app(
        [False, True],
        [
            SimpleNamespace(Name="Running", MeasurementState=1),
            SimpleNamespace(Name="Stopped", MeasurementState=0),
        ],
    )

    result = start_measurement(app)

    mdm.Start.assert_called_once()
    assert result["started"] is True
    assert result["platforms_measuring"] == ["Running"]
    assert "Stopped" in result["warnings"][0]


@pytest.mark.parametrize("state", [None, "Unknown", True, 2, 1.0])
def test_start_does_not_report_unverified_platforms_as_measuring(state: object) -> None:
    app, mdm = _lifecycle_app([False, True], [SimpleNamespace(Name="Platform", MeasurementState=state)])

    result = start_measurement(app)

    mdm.Start.assert_called_once()
    assert result["started"] is True
    assert result["platforms_measuring"] is None
    assert result["warnings"]


def test_start_fails_closed_when_active_experiment_is_unavailable() -> None:
    app, _ = _lifecycle_app([False, True])
    app.ActiveExperiment = None

    with pytest.raises(BridgeError) as caught:
        start_measurement(app)

    assert caught.value.error_code == "MEASUREMENT_PLATFORM_STATE_UNKNOWN"
    assert "Start was not attempted" in str(caught.value)


@pytest.mark.parametrize("count", [-1, None, 1.0, True])
def test_start_fails_closed_on_invalid_platform_count(count: object) -> None:
    app, _ = _lifecycle_app([False, True])
    app.ActiveExperiment.Platforms.Count = count

    with pytest.raises(BridgeError) as caught:
        start_measurement(app)

    assert caught.value.error_code == "MEASUREMENT_PLATFORM_STATE_UNKNOWN"
    assert "Start was not attempted" in str(caught.value)


def test_start_fails_when_measurement_signal_list_is_empty() -> None:
    app, mdm = _lifecycle_app([False], signal_count=0)

    with pytest.raises(BridgeError) as caught:
        start_measurement(app)

    assert caught.value.error_code == "MEASUREMENT_SIGNAL_LIST_EMPTY"
    assert "Start was not attempted" in str(caught.value)
    mdm.Start.assert_not_called()


def test_repeated_start_is_rejected_before_other_precondition_reads() -> None:
    app, mdm = _lifecycle_app([True], signal_count=0)

    with pytest.raises(BridgeError) as caught:
        start_measurement(app)

    assert caught.value.error_code == "MEASUREMENT_ALREADY_RUNNING"
    mdm.Start.assert_not_called()


def test_start_fails_when_experiment_platform_is_disconnected() -> None:
    app, mdm = _lifecycle_app(
        [False],
        [SimpleNamespace(Name="Disconnected", ConnectionState=1, MeasurementState=0)],
    )

    with pytest.raises(BridgeError) as caught:
        start_measurement(app)

    assert caught.value.error_code == "MEASUREMENT_PLATFORM_NOT_CONNECTED"
    assert "Disconnected" in str(caught.value)
    mdm.Start.assert_not_called()


@pytest.mark.parametrize("connection_state", [None, "Unknown", 2, True])
def test_start_fails_closed_when_platform_connection_state_is_unknown(connection_state: object) -> None:
    app, mdm = _lifecycle_app(
        [False],
        [SimpleNamespace(Name="Platform", ConnectionState=connection_state, MeasurementState=0)],
    )

    with pytest.raises(BridgeError) as caught:
        start_measurement(app)

    assert caught.value.error_code == "MEASUREMENT_PLATFORM_STATE_UNKNOWN"
    assert "Start was not attempted" in str(caught.value)
    mdm.Start.assert_not_called()


def test_start_fails_when_measurement_signal_count_cannot_be_read() -> None:
    app, mdm = _lifecycle_app([False])
    error = Exception(-2147417848, "COM disconnected")

    class FailingSignals:
        def __getattr__(self, name: str) -> object:
            if name == "Count":
                raise error
            raise AttributeError(name)

    mdm.MeasurementConfiguration.Signals = FailingSignals()

    with pytest.raises(BridgeError) as caught:
        start_measurement(app)

    assert caught.value.com_interface == "IXaMeasurementSignals"
    assert caught.value.com_method == "Count"
    assert caught.value.__cause__ is error
    mdm.Start.assert_not_called()


def test_start_preview_reports_executable_start_without_calling_start() -> None:
    app, mdm = _lifecycle_app([False])

    result = preview_start_measurement(app)

    assert result["would_execute"] is True
    assert result["blocked_by"] is None
    mdm.Start.assert_not_called()


@pytest.mark.parametrize(
    ("states", "signal_count", "connection_state", "blocked_by"),
    [
        ([True], 1, 0, "MEASUREMENT_ALREADY_RUNNING"),
        ([False], 0, 0, "MEASUREMENT_SIGNAL_LIST_EMPTY"),
        ([False], 1, 1, "MEASUREMENT_PLATFORM_NOT_CONNECTED"),
        ([False], 1, None, "MEASUREMENT_PLATFORM_STATE_UNKNOWN"),
    ],
)
def test_start_preview_reports_the_check_that_would_block_start(
    states: list[object], signal_count: object, connection_state: object, blocked_by: str
) -> None:
    app, mdm = _lifecycle_app(
        states,
        [SimpleNamespace(Name="Platform", ConnectionState=connection_state, MeasurementState=0)],
        signal_count=signal_count,
    )

    result = preview_start_measurement(app)

    assert result["would_execute"] is False
    assert result["blocked_by"] == blocked_by
    assert "not attempted" not in result["message"]
    mdm.Start.assert_not_called()


@pytest.mark.parametrize("measuring", [True, False])
def test_stop_preview_reports_state_without_calling_stop(measuring: bool) -> None:
    app, mdm = _lifecycle_app([measuring])

    result = preview_stop_measurement(app)

    assert result["would_execute"] is measuring
    assert result["blocked_by"] == (None if measuring else "MEASUREMENT_NOT_RUNNING")
    mdm.Stop.assert_not_called()


@pytest.mark.parametrize("preview", [preview_start_measurement, preview_stop_measurement])
def test_preview_raises_when_measurement_state_is_unknown(preview) -> None:
    app, mdm = _lifecycle_app([None])

    with pytest.raises(BridgeError) as caught:
        preview(app)

    assert caught.value.error_code == "MEASUREMENT_STATE_UNKNOWN"
    mdm.Start.assert_not_called()
    mdm.Stop.assert_not_called()


@pytest.mark.parametrize(("method", "initial"), [("start", True), ("stop", False)])
def test_lifecycle_does_not_repeat_when_already_in_requested_state(method: str, initial: bool) -> None:
    app, mdm = _lifecycle_app([initial])

    with pytest.raises(BridgeError) as caught:
        (start_measurement if method == "start" else stop_measurement)(app)

    assert caught.value.error_code == ("MEASUREMENT_ALREADY_RUNNING" if initial else "MEASUREMENT_NOT_RUNNING")
    assert caught.value.retryable is False
    getattr(mdm, method.capitalize()).assert_not_called()


@pytest.mark.parametrize("method", ["start", "stop"])
@pytest.mark.parametrize("state", [None, "False", 2])
def test_lifecycle_fails_closed_when_initial_state_is_unknown(method: str, state: object) -> None:
    app, mdm = _lifecycle_app([state])

    with pytest.raises(BridgeError) as caught:
        (start_measurement if method == "start" else stop_measurement)(app)

    assert caught.value.error_code == "MEASUREMENT_STATE_UNKNOWN"
    getattr(mdm, method.capitalize()).assert_not_called()


@pytest.mark.parametrize("method", ["start", "stop"])
def test_lifecycle_does_not_mutate_if_initial_state_read_fails(method: str) -> None:
    error = Exception(-2147417848, "COM disconnected")
    app, mdm = _lifecycle_app([error])

    with pytest.raises(BridgeError) as caught:
        (start_measurement if method == "start" else stop_measurement)(app)

    assert caught.value.__cause__ is error
    assert caught.value.com_method == "IsMeasuring"
    getattr(mdm, method.capitalize()).assert_not_called()


@pytest.mark.parametrize(("method", "initial"), [("start", False), ("stop", True)])
@pytest.mark.parametrize("failure", ["mutation", "post_read", "post_unknown", "unconfirmed"])
def test_lifecycle_unconfirmed_outcome_is_not_retryable(method: str, initial: bool, failure: str) -> None:
    error = Exception(-2147417848, "COM disconnected")
    states = [initial, error if failure == "post_read" else None if failure == "post_unknown" else initial]
    app, mdm = _lifecycle_app(states)
    if failure == "mutation":
        getattr(mdm, method.capitalize()).side_effect = error

    with pytest.raises(BridgeError) as caught:
        (start_measurement if method == "start" else stop_measurement)(app)

    assert caught.value.error_code == "MEASUREMENT_OPERATION_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert "state" in caught.value.recovery_hint.lower()
    if failure in ("mutation", "post_read"):
        assert caught.value.hresult == 0x80010108
    getattr(mdm, method.capitalize()).assert_called_once()


def test_stop_confirms_state_on_current_measurement_manager() -> None:
    start_app, start_mdm = _lifecycle_app([False, True])
    stop_app, stop_mdm = _lifecycle_app([True, False])

    start_measurement(start_app)
    result = stop_measurement(stop_app)

    assert result["stopped"] is True
    stop_mdm.Stop.assert_called_once()
    start_mdm.Stop.assert_not_called()


@pytest.mark.parametrize(
    ("raw", "state", "is_measuring"),
    [
        (True, "Measuring", True),
        (False, "NotMeasuring", False),
        (-1, "Measuring", True),
        (1, "Measuring", True),
        (0, "NotMeasuring", False),
    ],
)
def test_known_measurement_states(raw: bool | int, state: str, is_measuring: bool) -> None:
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(IsMeasuring=raw))

    result = get_measurement_state(app)

    assert result["state"] == state
    assert result["is_measuring"] is is_measuring


@pytest.mark.parametrize("raw", ["Unknown", "False", "", None, 2, -2, 0.0])
def test_unknown_measurement_states_are_not_reported_as_stopped(raw: object) -> None:
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(IsMeasuring=raw))

    with pytest.raises(BridgeError) as caught:
        get_measurement_state(app)

    assert caught.value.error_code == "MEASUREMENT_STATE_UNKNOWN"
    assert caught.value.retryable is False


@pytest.mark.parametrize(
    ("attribute", "interface", "method"),
    [
        ("MeasurementDataManagement", "IXaApplication", "MeasurementDataManagement"),
        ("IsMeasuring", "IXaMeasurementDataManagement", "IsMeasuring"),
    ],
)
def test_com_failure_preserves_cause_and_location(attribute: str, interface: str, method: str) -> None:
    error = Exception(-2147312566, "Type library cannot be loaded")
    obj = MagicMock()
    setattr(type(obj), attribute, PropertyMock(side_effect=error))
    app = obj if attribute == "MeasurementDataManagement" else SimpleNamespace(MeasurementDataManagement=obj)

    with pytest.raises(BridgeError) as caught:
        get_measurement_state(app)

    assert caught.value.__cause__ is error
    assert caught.value.hresult == 0x80029C4A
    assert "Type library cannot be loaded" in str(caught.value)
    assert caught.value.com_interface == interface
    assert caught.value.com_method == method


def test_configuration_com_failure_preserves_hresult_and_member() -> None:
    error = Exception(-2147312566, "Type library cannot be loaded")
    config = MagicMock()
    setattr(type(config), "Buffer", PropertyMock(side_effect=error))
    app = SimpleNamespace(
        MeasurementDataManagement=SimpleNamespace(MeasurementConfiguration=config),
    )

    with pytest.raises(BridgeError) as caught:
        get_configuration(app)

    assert caught.value.__cause__ is error
    assert caught.value.error_code == "COM_TYPE_LIBRARY_UNAVAILABLE"
    assert caught.value.hresult == 0x80029C4A
    assert caught.value.com_interface == "IXaMeasurementConfiguration"
    assert caught.value.com_method == "Buffer"


def test_configuration_platform_failure_is_not_silently_ignored() -> None:
    error = Exception(-2147467259, "Platform collection unavailable")
    config = MagicMock()
    config.Buffer = SimpleNamespace(Size=1.0, WarningEnabled=False, WarningTime=3.0)
    config.Signals = SimpleNamespace(Count=0)
    setattr(type(config), "Platforms", PropertyMock(side_effect=error))
    app = SimpleNamespace(
        MeasurementDataManagement=SimpleNamespace(MeasurementConfiguration=config),
    )

    with pytest.raises(BridgeError) as caught:
        get_configuration(app)

    assert caught.value.__cause__ is error
    assert caught.value.com_interface == "IXaMeasurementConfiguration"
    assert caught.value.com_method == "Platforms"


def test_configuration_and_signal_operations_use_documented_signal_members() -> None:
    signal = SimpleNamespace(
        Identifier=SimpleNamespace(Path="Platform(10ms)://Labels/Signal"),
        VariableName="Labels/Signal",
        PlatformName="Platform",
        RasterName="10ms",
        IsConnected=True,
        Active=True,
        RecordingEnabled=False,
    )
    signals = SimpleNamespace(Count=1, Item=lambda index: signal, Add=lambda path: signal)
    platforms = SimpleNamespace(Count=1, Item=lambda index: SimpleNamespace(Name="Platform"))
    config = SimpleNamespace(
        Buffer=SimpleNamespace(Size=60.0, WarningEnabled=False, WarningTime=10.0),
        Signals=signals,
        Platforms=platforms,
    )
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MeasurementConfiguration=config))

    configuration = get_configuration(app)
    assert configuration["signal_count"] == 1
    assert configuration["signals"] == [
        {"connection_path": "Platform(10ms)://Labels/Signal", "platform_name": "Platform", "raster_name": "10ms"}
    ]
    assert configuration["platforms_connected"] == ["Platform"]

    listed = list_signals(app)
    assert listed["signals"][0]["connection_path"] == "Platform(10ms)://Labels/Signal"
    assert listed["signals"][0]["variable_name"] == "Labels/Signal"

    added = signal_add(app, "Platform(10ms)://Labels/Signal")
    assert added["variable_name"] == "Labels/Signal"


def _raster_app(platforms: list[object]) -> SimpleNamespace:
    collection = SimpleNamespace(Count=len(platforms), Item=platforms.__getitem__)
    return SimpleNamespace(
        MeasurementDataManagement=SimpleNamespace(MeasurementConfiguration=SimpleNamespace(Platforms=collection))
    )


def _platform(name: str, rasters: list[object]) -> SimpleNamespace:
    return SimpleNamespace(Name=name, Rasters=SimpleNamespace(Count=len(rasters), Item=rasters.__getitem__))


def test_raster_add_copies_base_raster_and_reports_inherited_interval() -> None:
    created = SimpleNamespace(Name="10ms_copy", SamplingPeriod=0.01)
    base = SimpleNamespace(Name="10ms", SamplingPeriod=0.01, AddAdditionalRaster=MagicMock(return_value=created))
    app = _raster_app([_platform("Other", []), _platform("Platform", [SimpleNamespace(Name="1ms"), base])])

    result = add_raster(app, "Platform", "10ms", "10ms_copy")

    assert result["added"] is True
    assert result["platform_name"] == "Platform"
    assert result["raster_name"] == "10ms_copy"
    assert result["original_raster_name"] == "10ms"
    assert result["raster_interval_ms"] == 10.0
    base.AddAdditionalRaster.assert_called_once_with("10ms_copy")


def test_raster_add_rejects_existing_name_without_mutating() -> None:
    base = SimpleNamespace(Name="10ms", AddAdditionalRaster=MagicMock())
    app = _raster_app([_platform("Platform", [base, SimpleNamespace(Name="taken")])])

    with pytest.raises(BridgeError) as caught:
        add_raster(app, "Platform", "10ms", "taken")

    assert caught.value.error_code == "MEASUREMENT_RASTER_NAME_EXISTS"
    base.AddAdditionalRaster.assert_not_called()


@pytest.mark.parametrize(("platform_name", "raster_name"), [("Missing", "10ms"), ("Platform", "Missing")])
def test_raster_add_reports_missing_platform_or_base_raster(platform_name: str, raster_name: str) -> None:
    app = _raster_app([_platform("Platform", [SimpleNamespace(Name="10ms")])])

    with pytest.raises(BridgeError) as caught:
        add_raster(app, platform_name, raster_name, "new")

    assert caught.value.error_code == "MEASUREMENT_RASTER_NOT_FOUND"
    assert caught.value.retryable is False


def test_raster_add_preserves_com_failure_details() -> None:
    error = Exception(-2147352567, "Exception occurred.", (None, None, "Too many additional rasters"))
    base = SimpleNamespace(Name="10ms", AddAdditionalRaster=MagicMock(side_effect=error))
    app = _raster_app([_platform("Platform", [base])])

    with pytest.raises(BridgeError) as caught:
        add_raster(app, "Platform", "10ms", "10ms_copy")

    assert caught.value.__cause__ is error
    assert caught.value.error_code == "BRIDGE_OPERATION_FAILED"
    assert caught.value.hresult == 0x80020009
    assert caught.value.com_interface == "IXaMeasurementTriggeredRaster"
    assert caught.value.com_method == "AddAdditionalRaster"
    assert "Too many additional rasters" in str(caught.value)


def test_raster_add_reports_unknown_outcome_when_name_read_fails() -> None:
    error = Exception(-2147352567, "Exception occurred.", (None, None, "Name read failed"))
    created = MagicMock()
    setattr(type(created), "Name", PropertyMock(side_effect=error))
    base = SimpleNamespace(Name="10ms", AddAdditionalRaster=MagicMock(return_value=created))
    app = _raster_app([_platform("Platform", [base])])

    with pytest.raises(BridgeError) as caught:
        add_raster(app, "Platform", "10ms", "10ms_copy")

    assert caught.value.__cause__ is error
    assert caught.value.error_code == "MEASUREMENT_RASTER_ADD_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80020009
    assert caught.value.com_interface == "IXaMeasurementAdditionalTriggeredRaster"
    assert caught.value.com_method == "Name"
    assert "Name read failed" in str(caught.value)
    assert "action='raster_list'" in caught.value.recovery_hint
    base.AddAdditionalRaster.assert_called_once_with("10ms_copy")


def test_raster_remove_removes_additional_raster() -> None:
    additional = SimpleNamespace(Name="10ms_copy", OriginalRaster=SimpleNamespace(Name="10ms"), Remove=MagicMock())
    app = _raster_app([_platform("Platform", [SimpleNamespace(Name="10ms"), additional])])

    result = remove_raster(app, "Platform", "10ms_copy")

    assert result["removed"] is True
    assert result["raster_name"] == "10ms_copy"
    additional.Remove.assert_called_once_with()


@pytest.mark.parametrize(
    "missing_member",
    [AttributeError("OriginalRaster"), Exception(-2147352570, "Unknown name.")],
)
def test_raster_remove_rejects_platform_raster(missing_member: Exception) -> None:
    class PlatformRaster:
        Name = "10ms"
        Remove = MagicMock()

        @property
        def OriginalRaster(self) -> object:  # noqa: N802
            raise missing_member

    raster = PlatformRaster()
    app = _raster_app([_platform("Platform", [raster])])

    with pytest.raises(BridgeError) as caught:
        remove_raster(app, "Platform", "10ms")

    assert caught.value.error_code == "MEASUREMENT_RASTER_NOT_REMOVABLE"
    raster.Remove.assert_not_called()


def test_raster_remove_reports_missing_raster() -> None:
    app = _raster_app([_platform("Platform", [])])

    with pytest.raises(BridgeError) as caught:
        remove_raster(app, "Platform", "10ms_copy")

    assert caught.value.error_code == "MEASUREMENT_RASTER_NOT_FOUND"


def test_raster_remove_preserves_com_failure_details() -> None:
    error = Exception(-2147352567, "Exception occurred.", (None, None, "Raster is in use"))
    additional = SimpleNamespace(
        Name="10ms_copy", OriginalRaster=SimpleNamespace(Name="10ms"), Remove=MagicMock(side_effect=error)
    )
    app = _raster_app([_platform("Platform", [additional])])

    with pytest.raises(BridgeError) as caught:
        remove_raster(app, "Platform", "10ms_copy")

    assert caught.value.__cause__ is error
    assert caught.value.com_interface == "IXaMeasurementAdditionalTriggeredRaster"
    assert caught.value.com_method == "Remove"
    assert "Raster is in use" in str(caught.value)


def test_raster_list_uses_platform_rasters_and_converts_sampling_periods() -> None:
    rasters = [
        SimpleNamespace(Name="ID: 1041", SamplingPeriod=-1.0),
        SimpleNamespace(Name="Merged", SamplingPeriod=0.0),
        SimpleNamespace(Name="10ms", SamplingPeriod=0.01),
        SimpleNamespace(Name="10ms_copy", SamplingPeriod=0.01, OriginalRaster=SimpleNamespace(Name="10ms")),
    ]
    app = _raster_app(
        [
            SimpleNamespace(
                Name="Transceiver Node",
                Rasters=SimpleNamespace(Count=1, Item=lambda index: rasters[0]),
            ),
            SimpleNamespace(Name="Empty", Rasters=SimpleNamespace(Count=0)),
            SimpleNamespace(
                Name="Receiver Node",
                Rasters=SimpleNamespace(Count=len(rasters), Item=rasters.__getitem__),
            ),
        ]
    )

    def entry(platform: str, name: str, interval: float | None, original: str | None = None) -> dict:
        return {
            "platform_name": platform,
            "raster_name": name,
            "raster_interval_ms": interval,
            "is_additional": original is not None,
            "original_raster": original,
        }

    assert list_rasters(app) == {
        "total_rasters": 5,
        "rasters": [
            entry("Transceiver Node", "ID: 1041", None),
            entry("Receiver Node", "ID: 1041", None),
            entry("Receiver Node", "Merged", None),
            entry("Receiver Node", "10ms", 10.0),
            entry("Receiver Node", "10ms_copy", 10.0, "10ms"),
        ],
    }


def test_raster_list_accepts_an_empty_platform_collection() -> None:
    assert list_rasters(_raster_app([])) == {"total_rasters": 0, "rasters": []}


@pytest.mark.parametrize(
    ("location", "interface", "method"),
    [
        ("configuration", "IXaMeasurementConfiguration", "Platforms"),
        ("platform", "IXaMeasurementPlatform", "Rasters"),
        ("raster", "IXaMeasurementRaster", "SamplingPeriod"),
    ],
)
def test_raster_list_preserves_com_failure_location(location: str, interface: str, method: str) -> None:
    error = Exception(-2147312566, "Type library cannot be loaded")
    raster = MagicMock()
    raster.Name = "ID: 1041"
    raster.SamplingPeriod = -1.0
    platform = MagicMock()
    platform.Name = "Receiver Node"
    platform.Rasters = SimpleNamespace(Count=1, Item=lambda index: raster)
    app = _raster_app([platform])
    configuration = MagicMock()
    configuration.Platforms = app.MeasurementDataManagement.MeasurementConfiguration.Platforms
    app.MeasurementDataManagement.MeasurementConfiguration = configuration
    target = {"configuration": configuration, "platform": platform, "raster": raster}[location]
    setattr(type(target), method, PropertyMock(side_effect=error))

    with pytest.raises(BridgeError) as caught:
        list_rasters(app)

    assert caught.value.__cause__ is error
    assert caught.value.hresult == 0x80029C4A
    assert caught.value.com_interface == interface
    assert caught.value.com_method == method
    assert caught.value.retryable is False


@pytest.mark.parametrize("period", [float("nan"), float("inf"), -2.0])
def test_raster_list_rejects_invalid_sampling_periods(period: float) -> None:
    app = _raster_app(
        [
            SimpleNamespace(
                Name="Receiver Node",
                Rasters=SimpleNamespace(
                    Count=1, Item=lambda index: SimpleNamespace(Name="Raster", SamplingPeriod=period)
                ),
            )
        ]
    )

    with pytest.raises(BridgeError) as caught:
        list_rasters(app)

    assert caught.value.com_interface == "IXaMeasurementRaster"
    assert caught.value.com_method == "SamplingPeriod"


def _recording_app(identifiers: list[object]) -> SimpleNamespace:
    signals = SimpleNamespace(Count=len(identifiers), Item=identifiers.__getitem__)
    recording = SimpleNamespace(
        FileName="recording.mf4",
        RecordingDateTime="2026-11-28",
        Length=2.5,
        Signals=signals,
    )
    measurements = SimpleNamespace(Count=1, Item=lambda index: recording)
    return SimpleNamespace(MeasurementDataManagement=SimpleNamespace(Measurements=measurements))


def test_recording_signals_use_documented_identifier_path() -> None:
    app = _recording_app(
        [
            SimpleNamespace(Path="Platform(10ms)://Signal1"),
            SimpleNamespace(Path="Platform(5ms)://Signal2"),
        ]
    )

    result = list_recordings(app)

    assert result["total_count"] == 1
    assert result["recordings"][0]["signal_count"] == 2
    assert result["recordings"][0]["signals"] == ["Platform(10ms)://Signal1", "Platform(5ms)://Signal2"]


def test_recording_signal_failure_is_not_reported_as_empty_list() -> None:
    error = Exception(-2147312566, "Type library cannot be loaded")
    identifier = MagicMock()
    setattr(type(identifier), "Path", PropertyMock(side_effect=error))

    with pytest.raises(BridgeError) as caught:
        list_recordings(_recording_app([identifier]))

    assert caught.value.__cause__ is error
    assert caught.value.hresult == 0x80029C4A
    assert caught.value.com_interface == "IXaVariableIdentifier"
    assert caught.value.com_method == "Path"


def test_missing_recording_signal_is_not_silently_skipped() -> None:
    with pytest.raises(BridgeError, match="Signal identifier at index 0"):
        list_recordings(_recording_app([None]))


def test_recording_signal_collection_failure_preserves_location() -> None:
    error = Exception(-2147312566, "Type library cannot be loaded")
    signals = MagicMock()
    setattr(type(signals), "Count", PropertyMock(side_effect=error))
    app = _recording_app([])
    app.MeasurementDataManagement.Measurements.Item(0).Signals = signals

    with pytest.raises(BridgeError) as caught:
        list_recordings(app)

    assert caught.value.__cause__ is error
    assert caught.value.hresult == 0x80029C4A
    assert caught.value.com_interface == "IXaMeasurementSignalIdentifiers"
    assert caught.value.com_method == "Count"


class _RecordingStopCondition:
    def __init__(self, fail_on: str | None = None) -> None:
        object.__setattr__(self, "writes", [])
        object.__setattr__(self, "fail_on", fail_on)
        object.__setattr__(self, "Enabled", False)
        object.__setattr__(self, "Type", 0)
        object.__setattr__(self, "TimeLimit", 3600.0)

    def __setattr__(self, name: str, value: object) -> None:
        if name == self.fail_on:
            raise Exception(-2147352567, "Exception occurred.")
        self.writes.append((name, value))
        object.__setattr__(self, name, value)


def _stop_condition_app(condition: _RecordingStopCondition) -> SimpleNamespace:
    recorder = SimpleNamespace(StopCondition=condition)
    return SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))


def test_time_limit_writes_numeric_type_and_limit_before_enabling() -> None:
    condition = _RecordingStopCondition()

    result = configure_time_limit_condition(_stop_condition_app(condition), True, 6.6)

    assert condition.writes == [("Type", 0), ("TimeLimit", 6.6), ("Enabled", True)]
    assert result["condition_type"] == "TimeLimit"
    assert result["enabled"] is True
    assert result["time_limit_seconds"] == 6.6
    assert result["previous"] == {"enabled": False, "condition_type": "TimeLimit", "time_limit_seconds": 3600.0}


def test_get_stop_condition_reads_existing_settings_without_writing() -> None:
    condition = _RecordingStopCondition()
    object.__setattr__(condition, "Enabled", True)
    object.__setattr__(condition, "TimeLimit", 6.6)
    start_condition = SimpleNamespace(
        Enabled=True,
        RecordingCycles=3,
        TriggerDelay=0.25,
        Trigger=SimpleNamespace(Name="StartRule"),
    )
    app = _stop_condition_app(condition)
    app.MeasurementDataManagement.MainRecorder.StartCondition = start_condition

    result = get_stop_condition(app)

    assert result == {
        "enabled": True,
        "condition_type": "TimeLimit",
        "time_limit_seconds": 6.6,
        "start_condition": {
            "enabled": True,
            "trigger_rule_name": "StartRule",
            "trigger_delay_seconds": 0.25,
            "recording_cycles": 3,
        },
    }
    assert condition.writes == []
    assert start_condition.__dict__ == {
        "Enabled": True,
        "RecordingCycles": 3,
        "TriggerDelay": 0.25,
        "Trigger": start_condition.Trigger,
    }


def test_get_stop_condition_reports_start_property_com_failure() -> None:
    error = Exception(-2147352567, "Exception occurred.", (None, None, "Could not read trigger delay"))

    class StartCondition:
        Enabled = False
        RecordingCycles = 1
        Trigger = None

        def __getattr__(self, name: str) -> object:
            if name == "TriggerDelay":
                raise error
            raise AttributeError(name)

    app = _stop_condition_app(_RecordingStopCondition())
    app.MeasurementDataManagement.MainRecorder.StartCondition = StartCondition()

    with pytest.raises(BridgeError) as caught:
        get_stop_condition(app)

    assert caught.value.__cause__ is error
    assert caught.value.hresult == 0x80020009
    assert caught.value.com_interface == "IXaStartCondition"
    assert caught.value.com_method == "TriggerDelay"
    assert "Could not read trigger delay" in str(caught.value)


def test_get_stop_condition_reports_when_main_recorder_is_unavailable() -> None:
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=None))

    with pytest.raises(BridgeError, match="Main recorder is unavailable"):
        get_stop_condition(app)


def test_disabling_time_limit_updates_limit_and_preserves_trigger_type() -> None:
    condition = _RecordingStopCondition()
    object.__setattr__(condition, "Type", 1)

    result = configure_time_limit_condition(_stop_condition_app(condition), False, 6.6)

    assert condition.writes == [("TimeLimit", 6.6), ("Enabled", False)]
    assert condition.Type == 1
    assert condition.TimeLimit == 6.6
    assert result["condition_type"] == "Trigger"
    assert result["enabled"] is False
    assert result["time_limit_seconds"] == 6.6


def test_time_limit_readback_failure_is_non_retryable_unknown_outcome() -> None:
    class ReadbackFailureCondition(_RecordingStopCondition):
        def __getattribute__(self, name: str) -> object:
            if name == "TimeLimit" and object.__getattribute__(self, "writes"):
                raise RuntimeError("Read-back failed")
            return object.__getattribute__(self, name)

    condition = ReadbackFailureCondition()

    with pytest.raises(BridgeError) as caught:
        configure_time_limit_condition(_stop_condition_app(condition), False, 6.6)

    assert caught.value.error_code == "RECORDER_STOP_CONDITION_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert "inspect the stop condition" in caught.value.recovery_hint


def test_time_limit_partial_write_is_non_retryable_unknown_outcome() -> None:
    condition = _RecordingStopCondition(fail_on="Enabled")

    with pytest.raises(BridgeError) as caught:
        configure_time_limit_condition(_stop_condition_app(condition), True, 6.6)

    assert caught.value.error_code == "RECORDER_STOP_CONDITION_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert "3600.0" in caught.value.recovery_hint


def _data_logger_app(logger: object) -> SimpleNamespace:
    loggers = SimpleNamespace(Count=1, Contains=lambda name: name == "DL1", Item=lambda key: logger)
    platform = SimpleNamespace(Name="MABX3", DataLoggers=loggers)
    platforms = SimpleNamespace(Count=1, Contains=lambda name: name == "MABX3", Item=lambda key: platform)
    config = SimpleNamespace(DataLoggingPlatforms=platforms)
    return SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MeasurementConfiguration=config))


def test_list_data_loggers_without_data_logging_platforms_is_empty() -> None:
    platforms = SimpleNamespace(Count=0)
    config = SimpleNamespace(DataLoggingPlatforms=platforms)
    app = SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MeasurementConfiguration=config))

    assert list_data_loggers(app) == {"total_platforms": 0, "total_loggers": 0, "loggers": []}


def test_list_data_loggers_rejects_non_boolean_state() -> None:
    logger = SimpleNamespace(Name="DL1", GUID="g", IsActive=1, IsKnown=True)

    with pytest.raises(BridgeError) as exc_info:
        list_data_loggers(_data_logger_app(logger))

    assert exc_info.value.com_method == "IsActive"


def test_remove_data_logger_reports_no_active_state() -> None:
    logger = MagicMock()

    result = run_data_logger_action(_data_logger_app(logger), "MABX3", "DL1", "remove")

    logger.Remove.assert_called_once_with()
    assert result["is_active"] is None
    assert result["warnings"] == []


def test_data_logger_action_warns_when_state_is_unreadable() -> None:
    logger = MagicMock()
    type(logger).IsActive = PropertyMock(side_effect=RuntimeError("COM read failed"))

    result = run_data_logger_action(_data_logger_app(logger), "MABX3", "DL1", "stop")

    logger.Stop.assert_called_once_with()
    assert result["is_active"] is None
    assert result["warnings"] == ["stop was sent, but IsActive could not be read afterward."]
