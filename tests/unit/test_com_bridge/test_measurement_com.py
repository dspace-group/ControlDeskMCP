"""Offline tests for the measurement-state COM bridge."""

from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock

import pytest

from controldesk_mcp.com_bridge.domains.measurement_com import get_measurement_state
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
