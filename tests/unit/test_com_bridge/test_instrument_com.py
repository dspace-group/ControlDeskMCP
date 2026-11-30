"""Unit tests for controldesk_mcp.com_bridge.domains.instrument_com."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock

import pytest

from controldesk_mcp.com_bridge.domains.instrument_com import (
    instrument_connect_signal,
    instrument_disconnect_signal,
    instrument_get_info,
    instrument_list,
)
from controldesk_mcp.com_bridge.errors import BridgeError


class _OpaqueMainVariableWithPath:
    @property
    def Path(self):  # noqa: N802
        return "XCP()://air_mass"

    @property
    def Connection(self):  # noqa: N802
        raise Exception("connection unavailable")

    def __str__(self) -> str:
        return "<COMObject <unknown>>"


class _OpaqueMainVariableWithConnectionPath:
    @property
    def Path(self):  # noqa: N802
        raise Exception("path unavailable")

    @property
    def Connection(self):  # noqa: N802
        connection = MagicMock()
        variable = MagicMock()
        type(variable).Path = PropertyMock(return_value="XCP(5ms)://control_out")
        type(connection).Variable = PropertyMock(return_value=variable)
        return connection

    def __str__(self) -> str:
        return "<COMObject <unknown>>"


class _OpaqueMainVariableUnresolved:
    @property
    def Path(self):  # noqa: N802
        raise Exception("path unavailable")

    @property
    def Connection(self):  # noqa: N802
        raise Exception("connection unavailable")

    def __str__(self) -> str:
        return "<COMObject <unknown>>"


def _make_position() -> MagicMock:
    pos = MagicMock()
    type(pos).X = PropertyMock(return_value=10)
    type(pos).Y = PropertyMock(return_value=20)
    type(pos).Width = PropertyMock(return_value=300)
    type(pos).Height = PropertyMock(return_value=200)
    return pos


def _make_app_with_instruments(instruments_list: list[MagicMock]) -> MagicMock:
    app = MagicMock()
    layout = MagicMock()
    type(layout).Name = PropertyMock(return_value="ControlLayout")

    instruments = MagicMock()
    type(instruments).Count = PropertyMock(return_value=len(instruments_list))

    def _item(key):
        if isinstance(key, int):
            return instruments_list[key]
        for instr in instruments_list:
            if str(instr.Name) == str(key):
                return instr
        raise Exception(f"Instrument '{key}' not found")

    instruments.Item.side_effect = _item
    layout.Instruments = instruments

    layout_mgmt = MagicMock()
    layout_mgmt.ActiveLayout = layout
    app.LayoutManagement = layout_mgmt
    return app


def test_instrument_list_extracts_main_variable_path_from_mainvariable_path() -> None:
    instr = MagicMock()
    type(instr).Name = PropertyMock(return_value="Display1")
    type(instr).TypeString = PropertyMock(return_value="Display")
    type(instr).Position = PropertyMock(return_value=_make_position())
    type(instr).MainVariable = PropertyMock(return_value=_OpaqueMainVariableWithPath())

    app = _make_app_with_instruments([instr])
    result = instrument_list(app)

    assert result["layout_name"] == "ControlLayout"
    assert len(result["instruments"]) == 1
    assert result["instruments"][0]["main_variable"] == "XCP()://air_mass"
    assert result["instruments"][0]["main_variable_source"] == "main_variable.path"


def test_instrument_get_info_uses_connection_variable_path_fallback_for_plotter_signal() -> None:
    signal = MagicMock()
    type(signal).MainVariable = PropertyMock(return_value=_OpaqueMainVariableWithConnectionPath())

    signals = MagicMock()
    type(signals).Count = PropertyMock(return_value=1)
    signals.Item.return_value = signal

    axis = MagicMock()
    axis.Signals = signals

    y_axes = MagicMock()
    type(y_axes).Count = PropertyMock(return_value=1)
    y_axes.Item.return_value = axis

    plot = MagicMock()
    plot.YAxes = y_axes

    instr = MagicMock()
    type(instr).Name = PropertyMock(return_value="TimePlotter1")
    type(instr).TypeString = PropertyMock(return_value="Time Plotter")
    type(instr).Position = PropertyMock(return_value=_make_position())
    type(instr).ActivePlot = PropertyMock(return_value=plot)

    app = _make_app_with_instruments([instr])
    result = instrument_get_info(app, "TimePlotter1")

    assert len(result["signal_connections"]) == 1
    assert result["signal_connections"][0]["variable_path"] == "XCP(5ms)://control_out"
    assert result["signal_connections"][0]["variable_path_source"] == "connection.variable.path"


def test_instrument_get_info_emits_unresolved_sentinel_for_opaque_mainvariable() -> None:
    instr = MagicMock()
    type(instr).Name = PropertyMock(return_value="Display1")
    type(instr).TypeString = PropertyMock(return_value="Display")
    type(instr).Position = PropertyMock(return_value=_make_position())
    type(instr).MainVariable = PropertyMock(return_value=_OpaqueMainVariableUnresolved())

    app = _make_app_with_instruments([instr])
    result = instrument_get_info(app, "Display1")

    assert len(result["signal_connections"]) == 1
    assert result["signal_connections"][0]["variable_path"] == "<unresolved>"
    assert result["signal_connections"][0]["variable_path_unavailable_reason"] == "opaque_main_variable"


def test_targeted_disconnect_does_not_clear_a_different_main_variable() -> None:
    class _Instrument:
        TypeString = "Knob"

        def __init__(self) -> None:
            self._main_variable = "Platform://signal_B"

        @property
        def MainVariable(self) -> str:  # noqa: N802
            return self._main_variable

        @MainVariable.setter
        def MainVariable(self, value: str) -> None:  # noqa: N802
            self._main_variable = value

    instrument = _Instrument()
    instruments = SimpleNamespace(Item=lambda _name: instrument)
    layout = SimpleNamespace(Instruments=instruments)
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=layout))

    result = instrument_disconnect_signal(
        app,
        instrument_name="Knob1",
        variable_path="Platform://signal_A",
        axis_index=0,
    )

    assert instrument.MainVariable == "Platform://signal_B"
    assert result["disconnected"] is False


def test_disconnect_without_path_clears_main_variable() -> None:
    class _Instrument:
        TypeString = "Knob"
        MainVariable = "Platform://signal_B"

    instrument = _Instrument()
    instruments = SimpleNamespace(Item=lambda _name: instrument)
    layout = SimpleNamespace(Instruments=instruments)
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=layout))

    result = instrument_disconnect_signal(app, "Knob1", None, 0)

    assert instrument.MainVariable == ""
    assert result["disconnected"] is True


def test_clear_all_disconnect_does_not_require_readable_current_path() -> None:
    class _Instrument:
        TypeString = "Knob"

        def __init__(self) -> None:
            self.written_value = None

        @property
        def MainVariable(self):  # noqa: N802
            raise Exception("current value unavailable")

        @MainVariable.setter
        def MainVariable(self, value) -> None:  # noqa: N802
            self.written_value = value

    instrument = _Instrument()
    instruments = SimpleNamespace(Item=lambda _name: instrument)
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))

    result = instrument_disconnect_signal(app, "Knob1", None, 0)

    assert instrument.written_value == ""
    assert result["disconnected"] is True


def test_targeted_plotter_disconnect_fails_closed_for_unreadable_signal_path() -> None:
    class _Signal:
        @property
        def MainVariable(self):  # noqa: N802
            raise Exception("unavailable")

        def Remove(self) -> None:  # noqa: N802
            raise AssertionError("an unknown signal must not be removed")

    signal = _Signal()
    signals = SimpleNamespace(Count=1, Item=lambda _index: signal)
    axis = SimpleNamespace(Signals=signals)
    y_axes = SimpleNamespace(Count=1, Item=lambda _index: axis)
    instrument = SimpleNamespace(
        TypeString="Time Plotter",
        ActivePlot=SimpleNamespace(YAxes=y_axes),
    )
    instruments = SimpleNamespace(Item=lambda _name: instrument)
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))

    with pytest.raises(BridgeError) as error:
        instrument_disconnect_signal(app, "Plotter1", "Platform://signal_A", 0)

    assert error.value.error_code == "INSTRUMENT_SIGNAL_STATE_UNKNOWN"
    assert error.value.retryable is False


def test_targeted_plotter_disconnect_does_not_remove_a_different_path() -> None:
    class _Signal:
        MainVariable = "Platform://signal_B"

        def __init__(self) -> None:
            self.removed = False

        def Remove(self) -> None:  # noqa: N802
            self.removed = True

    signal = _Signal()
    signals = SimpleNamespace(Count=1, Item=lambda _index: signal)
    axis = SimpleNamespace(Signals=signals)
    y_axes = SimpleNamespace(Count=1, Item=lambda _index: axis)
    instrument = SimpleNamespace(
        TypeString="Time Plotter",
        ActivePlot=SimpleNamespace(YAxes=y_axes),
    )
    instruments = SimpleNamespace(Item=lambda _name: instrument)
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))

    result = instrument_disconnect_signal(app, "Plotter1", "Platform://signal_A", 0)

    assert signal.removed is False
    assert result["disconnected"] is False


def test_disconnect_failure_after_remove_attempt_is_non_retryable() -> None:
    class _Signal:
        MainVariable = "Platform://signal_A"

        def Remove(self) -> None:  # noqa: N802
            raise RuntimeError(-2147417848, "connection lost during removal")

    signal = _Signal()
    signals = SimpleNamespace(Count=1, Item=lambda _index: signal)
    axis = SimpleNamespace(Signals=signals)
    y_axes = SimpleNamespace(Count=1, Item=lambda _index: axis)
    instrument = SimpleNamespace(
        TypeString="Time Plotter",
        ActivePlot=SimpleNamespace(YAxes=y_axes),
    )
    instruments = SimpleNamespace(Item=lambda _name: instrument)
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))

    with pytest.raises(BridgeError) as error:
        instrument_disconnect_signal(app, "Plotter1", "Platform://signal_A", 0)

    assert error.value.error_code == "INSTRUMENT_DISCONNECT_OUTCOME_UNKNOWN"
    assert error.value.retryable is False
    assert error.value.hresult == 0x80010108


def test_partial_plotter_connect_failure_is_non_retryable() -> None:
    class _ConnectionLostError(Exception):
        pass

    def add_signal() -> None:
        raise _ConnectionLostError(-2147417848, "connection lost after axis was created")

    instruments = SimpleNamespace(Item=lambda _name: instrument)
    instrument = SimpleNamespace(
        TypeString="Time Plotter",
        ActivePlot=SimpleNamespace(
            YAxes=SimpleNamespace(
                Add=lambda: SimpleNamespace(Signals=SimpleNamespace(Add=add_signal)),
            )
        ),
    )
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))

    with pytest.raises(BridgeError) as error:
        instrument_connect_signal(
            app,
            instrument_name="Plotter1",
            variable_path="Platform://signal_A",
            signal_color=None,
            axis_index=0,
        )

    assert error.value.error_code == "INSTRUMENT_CONNECT_OUTCOME_UNKNOWN"
    assert error.value.retryable is False
    assert error.value.hresult == 0x80010108
