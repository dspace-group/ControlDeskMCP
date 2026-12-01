"""Unit tests for controldesk_mcp.com_bridge.domains.instrument_com."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock

import pytest

from controldesk_mcp.com_bridge.domains.instrument_com import (
    instrument_add,
    instrument_arrange,
    instrument_configure,
    instrument_connect_signal,
    instrument_disconnect_signal,
    instrument_get_info,
    instrument_list,
    instrument_move,
    instrument_remove,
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

    __repr__ = __str__


class _NamedComMainVariable:
    Path = "XCP()://air_mass"

    def __str__(self) -> str:
        return "<COMObject Visualization.Variable>"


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


def test_instrument_list_marks_unreadable_main_variable_as_unknown() -> None:
    class Instrument:
        Name = "Display1"
        TypeString = "Display"
        Position = _make_position()

        @property
        def MainVariable(self):  # noqa: N802
            raise RuntimeError(-2147417848, "COM disconnected")

    result = instrument_list(_make_app_with_instruments([Instrument()]))

    assert result["instruments"][0]["main_variable"] is None
    assert result["instruments"][0]["main_variable_unavailable_reason"] == "main_variable_read_failed"


def test_named_com_object_representation_is_not_a_variable_path() -> None:
    instr = MagicMock()
    type(instr).Name = PropertyMock(return_value="Display1")
    type(instr).TypeString = PropertyMock(return_value="Display")
    type(instr).Position = PropertyMock(return_value=_make_position())
    type(instr).MainVariable = PropertyMock(return_value=_NamedComMainVariable())

    result = instrument_list(_make_app_with_instruments([instr]))

    assert result["instruments"][0]["main_variable"] == "XCP()://air_mass"
    assert result["instruments"][0]["main_variable_source"] == "main_variable.path"


def test_query_does_not_invoke_the_main_variable_com_default_method() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    ole = MagicMock()
    ole.GetIDsOfNames.return_value = 7

    def invoke(dispid, _lcid, _flags, _result):
        if dispid == pythoncom.DISPID_VALUE:
            raise pythoncom.com_error(-2147352573, "No default property", None, None)
        return "XCP()://air_mass"

    ole.Invoke.side_effect = invoke
    variable = dynamic.CDispatch(ole, build.DispatchItem())
    instrument = SimpleNamespace(TypeString="Display", Position=_make_position(), MainVariable=variable)

    result = instrument_get_info(_app_with_instrument(instrument), "Display1")

    assert result["signal_connections"][0]["variable_path"] == "XCP()://air_mass"
    assert [c.args[0] for c in ole.Invoke.call_args_list] == [7]


def test_empty_main_variable_string_is_a_known_empty_connection() -> None:
    instrument = SimpleNamespace(TypeString="Display", Position=_make_position(), MainVariable="")

    result = instrument_get_info(_app_with_instrument(instrument), "Display1")

    assert result["signal_connections"] == []


def test_unreadable_variable_object_string_is_not_treated_as_its_path() -> None:
    class Variable:
        def __str__(self) -> str:
            return "XCP()://looks_like_a_path"

    instrument = SimpleNamespace(TypeString="Display", Position=_make_position(), MainVariable=Variable())

    result = instrument_get_info(_app_with_instrument(instrument), "Display1")

    assert result["signal_connections"][0]["variable_path"] == "<unresolved>"
    assert result["signal_connections"][0]["variable_path_unavailable_reason"] == "path_not_available"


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


@pytest.mark.parametrize("plotter", [False, True])
def test_instrument_get_info_reports_unreadable_connections_instead_of_an_empty_list(plotter: bool) -> None:
    class UnreadableVariable:
        @property
        def MainVariable(self):  # noqa: N802
            raise RuntimeError(-2147417848, "COM disconnected")

    if plotter:
        signals = SimpleNamespace(Count=1, Item=lambda _index: UnreadableVariable())
        axes = SimpleNamespace(Count=1, Item=lambda _index: SimpleNamespace(Signals=signals))
        instrument = SimpleNamespace(
            TypeString="Time Plotter", Position=_make_position(), ActivePlot=SimpleNamespace(YAxes=axes)
        )
    else:
        instrument = UnreadableVariable()
        instrument.TypeString = "Display"
        instrument.Position = _make_position()

    with pytest.raises(BridgeError) as caught:
        instrument_get_info(_app_with_instrument(instrument), "Instrument1")

    assert caught.value.hresult == 0x80010108


def test_instrument_get_info_lists_every_table_editor_connection() -> None:
    items = [SimpleNamespace(MainVariable="XCP()://first"), SimpleNamespace(MainVariable="XCP()://second")]
    sub_instruments = SimpleNamespace(Count=len(items), Item=lambda index: items[index])
    instrument = SimpleNamespace(
        TypeString="Table Editor",
        Position=_make_position(),
        ActiveSubInstrument=items[0],
        SubInstruments=sub_instruments,
    )

    result = instrument_get_info(_app_with_instrument(instrument), "Table1")

    assert [entry["variable_path"] for entry in result["signal_connections"]] == [
        "XCP()://first",
        "XCP()://second",
    ]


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

        def Delete(self) -> None:  # noqa: N802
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

        def Delete(self) -> None:  # noqa: N802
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

        def Delete(self) -> None:  # noqa: N802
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
            axis_index=None,
        )

    assert error.value.error_code == "INSTRUMENT_CONNECT_OUTCOME_UNKNOWN"
    assert error.value.retryable is False
    assert error.value.hresult == 0x80010108


def _dynamic_add_collection(value):
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    ole = MagicMock()
    ole.GetIDsOfNames.return_value = 1
    ole.Invoke.return_value = value
    return dynamic.CDispatch(ole, build.DispatchItem()), ole


def _app_with_instrument(instrument):
    instruments = SimpleNamespace(Item=lambda _name: instrument)
    return SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))


def test_dynamic_instrument_add_invokes_add_as_method() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    ole = MagicMock()
    ole.GetIDsOfNames.return_value = 1
    instruments = dynamic.CDispatch(ole, build.DispatchItem())
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))

    result = instrument_add(app, "Time Plotter", "Plotter1", 10, 20, 300, 200)

    assert result["instrument_name"] == "Plotter1"
    assert [call.args[2] for call in ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]


def test_instrument_add_failure_after_call_is_non_retryable_unknown_outcome() -> None:
    class _ConnectionLostError(Exception):
        pass

    instruments = SimpleNamespace(
        Add=MagicMock(side_effect=_ConnectionLostError(-2147417848, "connection lost after add"))
    )
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=SimpleNamespace(Instruments=instruments)))

    with pytest.raises(BridgeError) as caught:
        instrument_add(app, "Time Plotter", "Plotter1", 10, 20, 300, 200)

    assert caught.value.error_code == "INSTRUMENT_ADD_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108
    instruments.Add.assert_called_once()


def test_dynamic_instrument_remove_invokes_delete_as_method() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    ole = MagicMock()
    ole.GetIDsOfNames.return_value = 1
    instrument = dynamic.CDispatch(ole, build.DispatchItem())

    result = instrument_remove(_app_with_instrument(instrument), "Plotter1")

    assert result == {"instrument_name": "Plotter1"}
    assert [call.args[2] for call in ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]


def test_instrument_remove_failure_after_call_is_non_retryable_unknown_outcome() -> None:
    class _ConnectionLostError(Exception):
        pass

    instrument = SimpleNamespace(
        Delete=MagicMock(side_effect=_ConnectionLostError(-2147417848, "connection lost after deletion"))
    )

    with pytest.raises(BridgeError) as caught:
        instrument_remove(_app_with_instrument(instrument), "Plotter1")

    assert caught.value.error_code == "INSTRUMENT_REMOVE_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108
    instrument.Delete.assert_called_once()


def test_instrument_move_partial_failure_is_non_retryable_unknown_outcome() -> None:
    class _ConnectionLostError(Exception):
        pass

    class _Position:
        def __init__(self) -> None:
            self.x = 10
            self.writes = []

        @property
        def X(self):  # noqa: N802
            return self.x

        @X.setter
        def X(self, value):  # noqa: N802
            self.x = value
            self.writes.append(("X", value))

        @property
        def Y(self):  # noqa: N802
            return 20

        @Y.setter
        def Y(self, _value):  # noqa: N802
            raise _ConnectionLostError(-2147417848, "connection lost during move")

        Width = 300
        Height = 200

    position = _Position()
    instrument = SimpleNamespace(Position=position)

    with pytest.raises(BridgeError) as caught:
        instrument_move(_app_with_instrument(instrument), "Plotter1", 99, 88, None, None)

    assert caught.value.error_code == "INSTRUMENT_MOVE_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108
    assert position.writes == [("X", 99)]


def test_instrument_configure_partial_failure_is_non_retryable_unknown_outcome() -> None:
    class _ConnectionLostError(Exception):
        pass

    class _Instrument:
        def __init__(self) -> None:
            self.caption = "Before"

        @property
        def Caption(self):  # noqa: N802
            return self.caption

        @Caption.setter
        def Caption(self, value):  # noqa: N802
            self.caption = value

        @property
        def BackColor(self):  # noqa: N802
            return 0

        @BackColor.setter
        def BackColor(self, _value):  # noqa: N802
            raise _ConnectionLostError(-2147417848, "connection lost during configure")

    instrument = _Instrument()

    with pytest.raises(BridgeError) as caught:
        instrument_configure(_app_with_instrument(instrument), "Display1", "After", "#112233", None, None)

    assert caught.value.error_code == "INSTRUMENT_CONFIGURE_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108
    assert instrument.caption == "After"


def test_instrument_configure_rejects_invalid_color_before_writing() -> None:
    class _Instrument:
        def __init__(self) -> None:
            self.writes = []

        @property
        def Caption(self):  # noqa: N802
            return ""

        @Caption.setter
        def Caption(self, value):  # noqa: N802
            self.writes.append(value)

    instrument = _Instrument()

    with pytest.raises(BridgeError) as caught:
        instrument_configure(_app_with_instrument(instrument), "Display1", "After", "#123", None, None)

    assert caught.value.error_code == "BRIDGE_BAD_INPUT"
    assert instrument.writes == []


def test_instrument_arrange_partial_failure_is_non_retryable_unknown_outcome() -> None:
    class _ConnectionLostError(Exception):
        pass

    class _Instrument:
        selected = False

        def SelectMulti(self):  # noqa: N802
            self.selected = True

    class _Selection:
        def AlignTop(self):  # noqa: N802
            raise _ConnectionLostError(-2147417848, "connection lost during arrange")

    instrument = _Instrument()
    layout = SimpleNamespace(
        Instruments=SimpleNamespace(Item=lambda _name: instrument),
        Selection=_Selection(),
    )
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=layout))

    with pytest.raises(BridgeError) as caught:
        instrument_arrange(app, ["Plotter1"], "align_top")

    assert caught.value.error_code == "INSTRUMENT_ARRANGE_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108
    assert instrument.selected is True


def test_instrument_arrange_resolves_all_names_before_selection() -> None:
    class _Instrument:
        selected = False

        def SelectMulti(self):  # noqa: N802
            self.selected = True

    instrument = _Instrument()

    def item(name):
        if name == "Plotter1":
            return instrument
        raise Exception("missing instrument")

    layout = SimpleNamespace(
        Instruments=SimpleNamespace(Item=item),
        Selection=SimpleNamespace(AlignTop=lambda: None),
    )
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=layout))

    with pytest.raises(BridgeError) as caught:
        instrument_arrange(app, ["Plotter1", "Missing"], "align_top")

    assert caught.value.error_code == "BRIDGE_INSTRUMENT_NOT_FOUND"
    assert instrument.selected is False


def test_instrument_arrange_uses_one_active_layout_for_selection_and_targets() -> None:
    class _Instrument:
        def __init__(self) -> None:
            self.selected = False

        def SelectMulti(self):  # noqa: N802
            self.selected = True

    class _Selection:
        def __init__(self) -> None:
            self.aligned = False

        def AlignTop(self):  # noqa: N802
            self.aligned = True

    first_instrument = _Instrument()
    second_instrument = _Instrument()
    first_selection = _Selection()
    second_selection = _Selection()
    first_layout = SimpleNamespace(
        Instruments=SimpleNamespace(Item=lambda _name: first_instrument),
        Selection=first_selection,
    )
    second_layout = SimpleNamespace(
        Instruments=SimpleNamespace(Item=lambda _name: second_instrument),
        Selection=second_selection,
    )

    class _LayoutManagement:
        reads = 0

        @property
        def ActiveLayout(self):  # noqa: N802
            self.reads += 1
            return first_layout if self.reads == 1 else second_layout

    app = SimpleNamespace(LayoutManagement=_LayoutManagement())

    instrument_arrange(app, ["Plotter1"], "align_top")

    assert app.LayoutManagement.reads == 1
    assert first_instrument.selected is True
    assert first_selection.aligned is True
    assert second_instrument.selected is False
    assert second_selection.aligned is False


def test_dynamic_instrument_arrange_invokes_selection_methods_as_methods() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    instrument_ole = MagicMock()
    instrument_ole.GetIDsOfNames.return_value = 1
    selection_ole = MagicMock()
    selection_ole.GetIDsOfNames.return_value = 1
    instrument = dynamic.CDispatch(instrument_ole, build.DispatchItem())
    selection = dynamic.CDispatch(selection_ole, build.DispatchItem())
    layout = SimpleNamespace(
        Instruments=SimpleNamespace(Item=lambda _name: instrument),
        Selection=selection,
    )
    app = SimpleNamespace(LayoutManagement=SimpleNamespace(ActiveLayout=layout))

    result = instrument_arrange(app, ["Plotter1"], "align_top")

    assert result["action"] == "align_top"
    assert [call.args[2] for call in instrument_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]
    assert [call.args[2] for call in selection_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]


def test_dynamic_main_variable_connect_and_disconnect_use_property_putref() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    ole = MagicMock()
    ole.GetIDsOfNames.side_effect = lambda _lcid, name: {"MainVariable": 1}[name]
    current_value = [""]
    writes = []

    def invoke(_dispid, _lcid, flags, _result, *args):
        if flags == pythoncom.INVOKE_PROPERTYGET:
            return current_value[0]
        if flags == pythoncom.INVOKE_PROPERTYPUTREF:
            current_value[0] = args[0]
            writes.append(args[0])
            return None
        raise pythoncom.com_error(-2147352573, "Unsupported property invocation", None, None)

    ole.Invoke.side_effect = invoke
    instrument = dynamic.CDispatch(ole, build.DispatchItem())
    instrument.__dict__["TypeString"] = "Knob"
    app = _app_with_instrument(instrument)

    result = instrument_connect_signal(app, "Knob1", "Platform()://signal_A", None, 0)
    disconnected = instrument_disconnect_signal(app, "Knob1", "Platform()://signal_A", 0)

    assert result["connection_mode"] == "main_variable"
    assert disconnected["disconnected"] is True
    assert writes == ["Platform()://signal_A", ""]


def test_dynamic_main_variable_failure_is_not_retried() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    ole = MagicMock()
    ole.GetIDsOfNames.return_value = 1
    ole.Invoke.side_effect = pythoncom.com_error(-2147417848, "connection lost", None, None)
    instrument = dynamic.CDispatch(ole, build.DispatchItem())
    instrument.__dict__["TypeString"] = "Knob"

    with pytest.raises(BridgeError) as error:
        instrument_connect_signal(_app_with_instrument(instrument), "Knob1", "Platform()://signal_A", None, 0)

    assert error.value.error_code == "INSTRUMENT_CONNECT_OUTCOME_UNKNOWN"
    assert error.value.retryable is False
    assert error.value.hresult == 0x80010108
    assert ole.Invoke.call_count == 1


@pytest.mark.parametrize("array", [False, True])
def test_dynamic_signal_disconnect_calls_delete_as_a_method(array: bool) -> None:
    pythoncom = pytest.importorskip("pythoncom")
    dynamic = pytest.importorskip("win32com.client.dynamic")
    build = pytest.importorskip("win32com.client.build")
    ole = MagicMock()
    ole.GetIDsOfNames.return_value = 1
    ole.Invoke.return_value = None
    item = dynamic.CDispatch(ole, build.DispatchItem())
    item.__dict__["MainVariable"] = "XCP()://signal"
    collection = SimpleNamespace(Count=1, Item=lambda _index: item)
    if array:
        instrument = SimpleNamespace(TypeString="Variable Array", Rows=collection)
    else:
        axis = SimpleNamespace(Signals=collection)
        instrument = SimpleNamespace(
            TypeString="Time Plotter",
            ActivePlot=SimpleNamespace(YAxes=SimpleNamespace(Count=1, Item=lambda _index: axis)),
        )

    result = instrument_disconnect_signal(_app_with_instrument(instrument), "Instrument1", "XCP()://signal", 0)

    assert result["disconnected"] is True
    assert ole.GetIDsOfNames.call_args.args[-1] == "Delete"
    assert [c.args[2] for c in ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]


@pytest.mark.parametrize("variable_path", [None, "XCP()://second"])
def test_table_editor_disconnect_checks_all_sub_instruments(variable_path: str | None) -> None:
    items = [SimpleNamespace(MainVariable="XCP()://first"), SimpleNamespace(MainVariable="XCP()://second")]
    sub_instruments = SimpleNamespace(Count=len(items), Item=lambda index: items[index])
    instrument = SimpleNamespace(
        TypeString="Table Editor",
        ActiveSubInstrument=items[0],
        SubInstruments=sub_instruments,
    )

    result = instrument_disconnect_signal(_app_with_instrument(instrument), "Table1", variable_path, 0)

    assert result["disconnected"] is True
    assert items[0].MainVariable == ("" if variable_path is None else "XCP()://first")
    assert items[1].MainVariable == ""


@pytest.mark.parametrize("array", [False, True])
def test_clear_all_deletes_each_plotter_signal_or_array_row(array: bool) -> None:
    items = []

    class Item:
        def Delete(self) -> None:  # noqa: N802
            items.remove(self)

    class Collection:
        @property
        def Count(self) -> int:  # noqa: N802
            return len(items)

        def Item(self, index: int) -> Item:  # noqa: N802
            return items[index]

    items.extend([Item(), Item()])
    collection = Collection()
    if array:
        instrument = SimpleNamespace(TypeString="Variable Array", Rows=collection)
    else:
        axis = SimpleNamespace(Signals=collection)
        instrument = SimpleNamespace(
            TypeString="Time Plotter",
            ActivePlot=SimpleNamespace(YAxes=SimpleNamespace(Count=1, Item=lambda _index: axis)),
        )

    result = instrument_disconnect_signal(_app_with_instrument(instrument), "Instrument1", None, 0)

    assert result["disconnected"] is True
    assert items == []


@pytest.mark.parametrize("operation", ["query", "connect", "disconnect"])
def test_xy_plotter_operations_fail_explicitly_without_mutating(operation: str) -> None:
    instrument = SimpleNamespace(
        TypeString="XY Plotter", Position=_make_position(), Curves=SimpleNamespace(Add=MagicMock())
    )
    app = _app_with_instrument(instrument)

    with pytest.raises(BridgeError) as caught:
        if operation == "query":
            instrument_get_info(app, "XY1")
        elif operation == "connect":
            instrument_connect_signal(app, "XY1", "XCP()://signal", None, 0)
        else:
            instrument_disconnect_signal(app, "XY1", None, 0)

    assert caught.value.error_code == "INSTRUMENT_XY_PLOTTER_UNSUPPORTED"
    assert caught.value.retryable is False
    instrument.Curves.Add.assert_not_called()


def test_dynamic_plotter_without_axis_index_adds_axis_and_signal_as_methods_once() -> None:
    pythoncom = pytest.importorskip("pythoncom")
    signal = SimpleNamespace(MainVariable=None)
    signals, signal_ole = _dynamic_add_collection(signal)
    axes, axis_ole = _dynamic_add_collection(SimpleNamespace(Signals=signals))
    instrument = SimpleNamespace(TypeString="Time Plotter", ActivePlot=SimpleNamespace(YAxes=axes))

    result = instrument_connect_signal(
        _app_with_instrument(instrument), "Plotter1", "Platform()://signal_A", None, None
    )

    assert result["connection_mode"] == "plotter_signal"
    assert signal.MainVariable == "Platform()://signal_A"
    assert [call.args[2] for call in axis_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]
    assert [call.args[2] for call in signal_ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]


def test_plotter_connect_uses_requested_existing_axis() -> None:
    signal = SimpleNamespace(MainVariable=None)
    signals = SimpleNamespace(Add=MagicMock(return_value=signal))
    axis = SimpleNamespace(Signals=signals)
    axes = SimpleNamespace(Count=2, Item=MagicMock(return_value=axis), Add=MagicMock())
    instrument = SimpleNamespace(TypeString="Time Plotter", ActivePlot=SimpleNamespace(YAxes=axes))

    result = instrument_connect_signal(_app_with_instrument(instrument), "Plotter1", "Platform()://signal_A", None, 1)

    assert result["connection_mode"] == "plotter_signal"
    assert axes.Item.call_args.args == (1,)
    axes.Add.assert_not_called()
    assert signal.MainVariable == "Platform()://signal_A"


def test_plotter_connect_rejects_out_of_range_axis_before_mutation() -> None:
    axes = SimpleNamespace(Count=1, Item=MagicMock(), Add=MagicMock())
    instrument = SimpleNamespace(TypeString="Time Plotter", ActivePlot=SimpleNamespace(YAxes=axes))

    with pytest.raises(BridgeError) as caught:
        instrument_connect_signal(_app_with_instrument(instrument), "Plotter1", "Platform()://signal_A", None, 1)

    assert caught.value.error_code == "BRIDGE_BAD_INPUT"
    assert caught.value.retryable is False
    axes.Item.assert_not_called()
    axes.Add.assert_not_called()


def test_plotter_color_failure_reports_an_unknown_connection_outcome() -> None:
    class Signal:
        MainVariable = None

        @property
        def Color(self):  # noqa: N802
            return None

        @Color.setter
        def Color(self, value) -> None:  # noqa: N802
            raise RuntimeError(-2147417848, "color write failed")

    signal = Signal()
    axis = SimpleNamespace(Signals=SimpleNamespace(Add=lambda: signal))
    instrument = SimpleNamespace(
        TypeString="Time Plotter", ActivePlot=SimpleNamespace(YAxes=SimpleNamespace(Add=lambda: axis))
    )

    with pytest.raises(BridgeError) as caught:
        instrument_connect_signal(_app_with_instrument(instrument), "Plotter1", "XCP()://signal", "#0000FF", None)

    assert signal.MainVariable == "XCP()://signal"
    assert caught.value.error_code == "INSTRUMENT_CONNECT_OUTCOME_UNKNOWN"
    assert caught.value.retryable is False
    assert caught.value.hresult == 0x80010108


@pytest.mark.parametrize("color", ["#GG0000", "#123", "#1234567", "FF0000"])
def test_invalid_plotter_color_is_rejected_before_mutation(color: str) -> None:
    axes = SimpleNamespace(Add=MagicMock())
    instrument = SimpleNamespace(TypeString="Time Plotter", ActivePlot=SimpleNamespace(YAxes=axes))

    with pytest.raises(BridgeError) as caught:
        instrument_connect_signal(_app_with_instrument(instrument), "Plotter1", "XCP()://signal", color, 0)

    assert caught.value.error_code == "BRIDGE_BAD_INPUT"
    axes.Add.assert_not_called()


@pytest.mark.parametrize("type_string", ["variable Array", "Variable Array"])
def test_variable_array_assignment_uses_a_row_for_both_type_spellings(type_string: str) -> None:
    row = SimpleNamespace(MainVariable=None)
    instrument = SimpleNamespace(TypeString=type_string, Rows=SimpleNamespace(Add=lambda: row))

    result = instrument_connect_signal(_app_with_instrument(instrument), "Array1", "Platform()://signal_A", None, 0)

    assert result["connection_mode"] == "array_row"
    assert row.MainVariable == "Platform()://signal_A"


def test_table_editor_assignment_uses_the_new_sub_instrument() -> None:
    existing = SimpleNamespace(MainVariable="Platform()://existing")
    added = SimpleNamespace(MainVariable=None)
    instrument = SimpleNamespace(
        TypeString="Table Editor",
        ActiveSubInstrument=existing,
        SubInstruments=SimpleNamespace(Add=lambda: added),
    )

    result = instrument_connect_signal(_app_with_instrument(instrument), "Table1", "Platform()://signal_A", None, 0)

    assert result["connection_mode"] == "sub_instrument"
    assert added.MainVariable == "Platform()://signal_A"
    assert existing.MainVariable == "Platform()://existing"


@pytest.mark.parametrize("type_string", ["variable Array", "Table Editor"])
def test_dynamic_array_and_table_adds_are_methods(type_string: str) -> None:
    pythoncom = pytest.importorskip("pythoncom")
    added = SimpleNamespace(MainVariable=None)
    collection, ole = _dynamic_add_collection(added)
    instrument = SimpleNamespace(
        TypeString=type_string,
        Rows=collection,
        SubInstruments=collection,
        ActiveSubInstrument=added,
    )

    instrument_connect_signal(_app_with_instrument(instrument), "Instrument1", "Platform()://signal_A", None, 0)

    assert added.MainVariable == "Platform()://signal_A"
    assert [call.args[2] for call in ole.Invoke.call_args_list] == [pythoncom.DISPATCH_METHOD]


def test_dynamic_add_resolution_failure_before_mutation_is_not_unknown_outcome() -> None:
    collection, ole = _dynamic_add_collection(SimpleNamespace(MainVariable=None))
    ole.GetIDsOfNames.side_effect = RuntimeError(-2147417848, "connection lost before Add")
    instrument = SimpleNamespace(TypeString="variable Array", Rows=collection)

    with pytest.raises(BridgeError) as error:
        instrument_connect_signal(_app_with_instrument(instrument), "Array1", "Platform()://signal_A", None, 0)

    assert error.value.error_code == "COM_DISCONNECTED"
    ole.Invoke.assert_not_called()
