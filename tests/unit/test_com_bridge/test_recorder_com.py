"""Offline tests for the main recorder COM bridge."""

from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock

import pytest

from controldesk_mcp.com_bridge.domains.recorder_com import list_signals
from controldesk_mcp.com_bridge.errors import BridgeError


def _app_with_signals(signals: list[object]) -> SimpleNamespace:
    collection = SimpleNamespace(Count=len(signals), Item=signals.__getitem__)
    recorder = SimpleNamespace(Signals=collection)
    return SimpleNamespace(MeasurementDataManagement=SimpleNamespace(MainRecorder=recorder))


def _signal() -> SimpleNamespace:
    return SimpleNamespace(
        Identifier=SimpleNamespace(Path="Platform(10ms)://Folder/Signal"),
        VariableName="Signal",
        PlatformName="Platform",
        RasterName="10ms",
        Active=False,
        RecordingEnabled=False,
    )


def test_list_signals_uses_the_documented_connection_path() -> None:
    result = list_signals(_app_with_signals([_signal()]))

    assert result == {
        "total_count": 1,
        "signals": [
            {
                "connection_path": "Platform(10ms)://Folder/Signal",
                "variable_name": "Signal",
                "platform_name": "Platform",
                "raster_name": "10ms",
                "active": False,
                "recording_enabled": False,
            }
        ],
    }


@pytest.mark.parametrize("member", ["PlatformName", "Active", "RecordingEnabled"])
def test_list_signals_does_not_guess_missing_properties(member: str) -> None:
    signal = _signal()
    delattr(signal, member)

    with pytest.raises(BridgeError) as caught:
        list_signals(_app_with_signals([signal]))

    assert caught.value.com_interface == "IXaMeasurementSignal"
    assert caught.value.com_method == member


def test_list_signals_preserves_path_com_error() -> None:
    error = Exception(-2147312566, "Type library cannot be loaded")
    identifier = MagicMock()
    setattr(type(identifier), "Path", PropertyMock(side_effect=error))
    signal = _signal()
    signal.Identifier = identifier

    with pytest.raises(BridgeError) as caught:
        list_signals(_app_with_signals([signal]))

    assert caught.value.__cause__ is error
    assert caught.value.error_code == "COM_TYPE_LIBRARY_UNAVAILABLE"
    assert caught.value.hresult == 0x80029C4A
    assert caught.value.com_interface == "IXaVariableIdentifier"
    assert caught.value.com_method == "Path"


def test_list_signals_does_not_fabricate_an_unavailable_item() -> None:
    with pytest.raises(BridgeError, match="Signal at index 0 is unavailable"):
        list_signals(_app_with_signals([None]))
