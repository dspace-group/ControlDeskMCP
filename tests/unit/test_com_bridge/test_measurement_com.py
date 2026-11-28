"""Offline tests for the measurement-state COM bridge."""

from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock

import pytest

from controldesk_mcp.com_bridge.domains.measurement_com import (
    get_configuration,
    get_measurement_state,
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
