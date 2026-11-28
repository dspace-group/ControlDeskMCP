"""Offline tests for the measurement-state COM bridge."""

from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock

import pytest

from controldesk_mcp.com_bridge.domains.measurement_com import (
    get_configuration,
    get_measurement_state,
    list_recordings,
    list_signals,
    signal_add,
)
from controldesk_mcp.com_bridge.errors import BridgeError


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
