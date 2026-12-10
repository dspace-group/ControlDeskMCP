"""Unit tests for controldesk_mcp.com_bridge.domains.variable_com."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, PropertyMock

import pytest

from controldesk_mcp.com_bridge.domains.variable_com import (
    activate_reference_page,
    activate_variable_description,
    activate_working_page,
    find_variable,
    get_variable_info,
    list_all_variables,
    list_array_elements,
    list_group_variables,
    list_variable_descriptions,
    read_array_element,
    read_curve_variable,
    read_map_variable,
    read_scalar_variable,
    read_string_variable,
    remove_variable_description,
    write_array_element,
    write_curve_variable,
    write_map_variable,
    write_scalar_variable,
    write_string_variable,
)
from controldesk_mcp.com_bridge.errors import BridgeConnectionError, BridgeOperationError, BridgePreconditionError

# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_identifier(
    unique_name: str = "f_Kp_1",
    connection_path: str = "XCP()://f_Kp_1",
    path: str = "Model Root/f_Kp_1",
) -> MagicMock:
    ident = MagicMock()
    type(ident).UniqueName = PropertyMock(return_value=unique_name)
    type(ident).ConnectionPath = PropertyMock(return_value=connection_path)
    type(ident).Path = PropertyMock(return_value=path)
    type(ident).URI = PropertyMock(return_value=f"dspace://XCP/{path}")
    type(ident).RasterName = PropertyMock(return_value="")
    type(ident).PlatformName = PropertyMock(return_value="XCP")
    plat = MagicMock()
    type(plat).Name = PropertyMock(return_value="XCP")
    type(ident).Platform = PropertyMock(return_value=plat)
    return ident


def _make_variable(
    name: str = "f_Kp_1",
    var_type: str | int = "Parameter",
    is_readable: bool = True,
    is_writable: bool = True,
    unit: str = "deg",
    value_converted: float = 0.5,
) -> MagicMock:
    var = MagicMock()
    ident = _make_identifier(unique_name=name)
    type(var).Identifier = PropertyMock(return_value=ident)
    type(var).Type = PropertyMock(return_value=var_type)
    type(var).IsReadable = PropertyMock(return_value=is_readable)
    type(var).IsWritable = PropertyMock(return_value=is_writable)
    type(var).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=False)
    type(var).Unit = PropertyMock(return_value=unit)
    type(var).Description = PropertyMock(return_value="")
    type(var).ValueConverted = PropertyMock(return_value=value_converted)
    type(var).ValueSource = PropertyMock(return_value=int(value_converted))

    hard = MagicMock()
    type(hard).Minimum = PropertyMock(return_value=-100.0)
    type(hard).Maximum = PropertyMock(return_value=100.0)
    type(var).HardLimits = PropertyMock(return_value=hard)

    weak = MagicMock()
    type(weak).Minimum = PropertyMock(return_value=-50.0)
    type(weak).Maximum = PropertyMock(return_value=50.0)
    type(var).WeakLimits = PropertyMock(return_value=weak)
    return var


def _make_variables_collection(var_list: list[MagicMock]) -> MagicMock:
    col = MagicMock()
    type(col).Count = PropertyMock(return_value=len(var_list))

    def _item(key):
        if isinstance(key, int):
            return var_list[key - 1]
        for v in var_list:
            try:
                if str(v.Identifier.UniqueName) == str(key):
                    return v
            except Exception:
                pass
        raise Exception(f"Variable '{key}' not found")

    def _item_by_path(key):
        for v in var_list:
            try:
                if str(v.Identifier.ConnectionPath) == str(key):
                    return v
            except Exception:
                pass
        raise Exception(f"Variable path '{key}' not found")

    col.Item.side_effect = _item
    col.ItemByPath.side_effect = _item_by_path

    root_group = MagicMock()
    sg_col = MagicMock()
    type(sg_col).Count = PropertyMock(return_value=0)
    root_group.Groups = sg_col
    var_group_col = MagicMock()
    type(var_group_col).Count = PropertyMock(return_value=0)
    root_group.Variables = var_group_col
    col.RootGroup = root_group
    return col


def _make_app_with_variables(var_list: list[MagicMock]) -> MagicMock:
    """Return a mock IXaApplication with one platform and given variables."""
    app = MagicMock()
    exp = MagicMock()
    plats = MagicMock()
    type(plats).Count = PropertyMock(return_value=1)

    plat = MagicMock()
    type(plat).Name = PropertyMock(return_value="XCP")
    plat.Platforms = SimpleNamespace(Count=0)
    var_desc = MagicMock()
    variables = _make_variables_collection(var_list)
    var_desc.Variables = variables

    # DataSets for working/reference page tests
    working_ds = MagicMock()
    reference_ds = MagicMock()
    datasets = MagicMock()
    datasets.WorkingDataSet = working_ds
    datasets.ReferenceDataSet = reference_ds
    var_desc.DataSets = datasets

    plat.ActiveVariableDescription = var_desc

    # RootGroup on the active variable description (for list_group_variables)
    root_group = MagicMock()
    root_grp_groups = MagicMock()
    type(root_grp_groups).Count = PropertyMock(return_value=0)
    root_group.Groups = root_grp_groups
    root_grp_vars = MagicMock()
    type(root_grp_vars).Count = PropertyMock(return_value=0)
    root_group.Variables = root_grp_vars
    var_desc.RootGroup = root_group

    # VariableDescriptions collection on platform
    vd_col = MagicMock()
    type(vd_col).Count = PropertyMock(return_value=1)
    vd_item = MagicMock()
    type(vd_item).Name = PropertyMock(return_value="myecu")
    type(vd_item).Active = PropertyMock(return_value=True)
    type(vd_item).FullName = PropertyMock(return_value="C:\\ECU\\myecu.a2l")
    vd_col.Contains.return_value = True
    vd_col.Item.return_value = vd_item
    plat.VariableDescriptions = vd_col

    def _plat_item(key):
        return plat

    plats.Item.side_effect = _plat_item

    exp.Platforms = plats
    app.ActiveExperiment = exp
    return app


def _make_no_experiment_app() -> MagicMock:
    app = MagicMock()
    app.ActiveExperiment = None
    return app


def _make_app_no_var_desc() -> MagicMock:
    """App with one platform but no active variable description."""
    app = MagicMock()
    exp = MagicMock()
    plats = MagicMock()
    type(plats).Count = PropertyMock(return_value=1)
    plat = MagicMock()
    plat.ActiveVariableDescription = None
    plats.Item.return_value = plat
    exp.Platforms = plats
    app.ActiveExperiment = exp
    return app


# ── find_variable ─────────────────────────────────────────────────────────────


class TestFindVariable:
    def test_list_all_variables_reads_path_from_strict_com_objects(self) -> None:
        variable = SimpleNamespace(
            Type="Parameter",
            Identifier=SimpleNamespace(UniqueName="f_Kp_1", Path="Model/f_Kp_1"),
            IsReadable=True,
            IsWritable=False,
            Unit="deg",
        )
        variables = SimpleNamespace(Count=1, Item=lambda index: variable)
        platform = SimpleNamespace(ActiveVariableDescription=SimpleNamespace(Variables=variables))
        platforms = SimpleNamespace(Count=1, Item=lambda index: platform)
        app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=platforms))

        result = list_all_variables(app)

        assert result == {
            "total_count": 1,
            "by_type": {
                "Parameter": [
                    {
                        "name": "f_Kp_1",
                        "is_readable": True,
                        "is_writable": False,
                        "unit": "deg",
                        "connection_path": "Model/f_Kp_1",
                    }
                ]
            },
        }

    def test_found_by_name_returns_metadata(self) -> None:
        var = _make_variable(name="f_Kp_1")
        app = _make_app_with_variables([var])
        result = find_variable(app, "f_Kp_1")
        assert result["found"] is True
        assert result["name"] == "f_Kp_1"
        assert result["variable_type"] == "Parameter"
        assert result["is_readable"] is True
        assert result["is_writable"] is True

    def test_not_found_returns_found_false(self) -> None:
        app = _make_app_with_variables([])
        result = find_variable(app, "missing_var")
        assert result["found"] is False

    def test_raises_precondition_when_no_experiment(self) -> None:
        app = _make_no_experiment_app()
        with pytest.raises(BridgePreconditionError):
            find_variable(app, "f_Kp_1")

    def test_raises_precondition_when_no_var_desc(self) -> None:
        app = _make_app_no_var_desc()
        with pytest.raises(BridgePreconditionError):
            find_variable(app, "f_Kp_1")

    def test_found_by_path_search_mode(self) -> None:
        var = _make_variable(name="f_Kp_1")
        app = _make_app_with_variables([var])
        result = find_variable(app, "XCP()://f_Kp_1", search_mode="path")
        assert result["found"] is True

    def test_has_hard_limits(self) -> None:
        var = _make_variable(name="f_Kp_1")
        app = _make_app_with_variables([var])
        result = find_variable(app, "f_Kp_1")
        assert "hard_limits" in result
        assert result["hard_limits"]["min"] == -100.0
        assert result["hard_limits"]["max"] == 100.0

    def test_has_unit(self) -> None:
        var = _make_variable(name="f_Kp_1", unit="deg")
        app = _make_app_with_variables([var])
        result = find_variable(app, "f_Kp_1")
        assert result["unit"] == "deg"


# ── get_variable_info ─────────────────────────────────────────────────────────


class TestGetVariableInfo:
    def test_returns_same_as_find_variable(self) -> None:
        var = _make_variable(name="f_Kp_1")
        app = _make_app_with_variables([var])
        result = get_variable_info(app, "f_Kp_1")
        assert result["found"] is True
        assert result["name"] == "f_Kp_1"


# ── list_all_variables ────────────────────────────────────────────────────────


class TestListAllVariables:
    def test_returns_total_count(self) -> None:
        vars_ = [
            _make_variable(name="f_Kp_1", var_type="Parameter"),
            _make_variable(name="control_out", var_type="Measurement"),
        ]
        app = _make_app_with_variables(vars_)
        result = list_all_variables(app)
        assert result["total_count"] == 2

    def test_groups_by_type(self) -> None:
        vars_ = [
            _make_variable(name="f_Kp_1", var_type="Parameter"),
            _make_variable(name="control_out", var_type="Measurement"),
        ]
        app = _make_app_with_variables(vars_)
        result = list_all_variables(app)
        assert "Parameter" in result["by_type"]
        assert "Measurement" in result["by_type"]
        assert len(result["by_type"]["Parameter"]) == 1
        assert len(result["by_type"]["Measurement"]) == 1

    def test_empty_when_no_variables(self) -> None:
        app = _make_app_with_variables([])
        result = list_all_variables(app)
        assert result["total_count"] == 0
        assert result["by_type"] == {}

    def test_raises_precondition_when_no_var_desc(self) -> None:
        app = _make_app_no_var_desc()
        with pytest.raises(BridgePreconditionError):
            list_all_variables(app)

    def test_maps_com_type_enum_to_names(self) -> None:
        vars_ = [
            _make_variable(name="f_Kp_1", var_type=0),
            _make_variable(name="control_out", var_type=7),
            _make_variable(name="future_kind", var_type=99),
        ]
        app = _make_app_with_variables(vars_)
        result = list_all_variables(app)
        assert set(result["by_type"]) == {"Parameter", "Measurement", "99"}

    def test_find_maps_type_and_null_description(self) -> None:
        var = _make_variable(name="f_Kp_1", var_type=0)
        type(var).Description = PropertyMock(return_value=None)
        app = _make_app_with_variables([var])
        result = find_variable(app, "f_Kp_1")
        assert result["variable_type"] == "Parameter"
        assert result["description"] == ""


class TestReadScalarVariable:
    def test_reads_converted_value(self) -> None:
        var = _make_variable(name="f_Kp_1", value_converted=0.5)
        app = _make_app_with_variables([var])
        result = read_scalar_variable(app, "f_Kp_1")
        assert result["variable_name"] == "f_Kp_1"
        assert result["value_format"] == "Converted"
        assert "value" in result
        assert "timestamp_utc" in result

    def test_reads_source_value(self) -> None:
        var = _make_variable(name="f_Kp_1", value_converted=1.0)
        app = _make_app_with_variables([var])
        result = read_scalar_variable(app, "f_Kp_1", value_format="Source")
        assert result["value_format"] == "Source"
        assert result["unit"] == "raw"

    def test_raises_precondition_for_missing_variable(self) -> None:
        app = _make_app_with_variables([])
        with pytest.raises(BridgePreconditionError):
            read_scalar_variable(app, "nonexistent")

    def test_includes_timestamp(self) -> None:
        var = _make_variable(name="f_Kp_1")
        app = _make_app_with_variables([var])
        result = read_scalar_variable(app, "f_Kp_1")
        assert result["timestamp_utc"].endswith("Z")

    def test_warns_when_measurement_value_is_empty_and_measurement_is_stopped(self) -> None:
        var = _make_variable(name="Engine_rpm", var_type=7)
        type(var).ValueConverted = PropertyMock(return_value=None)
        app = _make_app_with_variables([var])
        app.MeasurementDataManagement = SimpleNamespace(IsMeasuring=False)

        result = read_scalar_variable(app, "Engine_rpm")

        assert result["value"] is None
        assert result["warnings"] == [
            {
                "code": "MEASUREMENT_NOT_RUNNING",
                "message": "Measurement is not running; the measurement signal value is unavailable.",
            }
        ]

    def test_does_not_warn_or_query_state_for_an_empty_parameter_value(self, monkeypatch) -> None:
        from controldesk_mcp.com_bridge.domains import variable_com

        var = _make_variable(name="empty_parameter")
        type(var).ValueConverted = PropertyMock(return_value=None)
        app = _make_app_with_variables([var])
        state_read = MagicMock(side_effect=AssertionError("measurement state must not be queried"))
        monkeypatch.setattr(variable_com, "is_measurement_running", state_read)

        result = read_scalar_variable(app, "empty_parameter")

        assert result["value"] is None
        assert result["warnings"] == []
        state_read.assert_not_called()

    def test_does_not_query_state_for_a_nonempty_measurement_value(self, monkeypatch) -> None:
        from controldesk_mcp.com_bridge.domains import variable_com

        var = _make_variable(name="Engine_rpm", var_type=7, value_converted=0.0)
        app = _make_app_with_variables([var])
        state_read = MagicMock(side_effect=AssertionError("measurement state must not be queried"))
        monkeypatch.setattr(variable_com, "is_measurement_running", state_read)

        result = read_scalar_variable(app, "Engine_rpm")

        assert result["value"] == 0
        assert result["warnings"] == []
        state_read.assert_not_called()

    def test_does_not_warn_when_empty_measurement_value_is_observed_running(self, monkeypatch) -> None:
        from controldesk_mcp.com_bridge.domains import variable_com

        var = _make_variable(name="Engine_rpm", var_type=7)
        type(var).ValueConverted = PropertyMock(return_value=None)
        app = _make_app_with_variables([var])
        monkeypatch.setattr(variable_com, "is_measurement_running", lambda _app: True)

        result = read_scalar_variable(app, "Engine_rpm")

        assert result["value"] is None
        assert result["warnings"] == []

    def test_surfaces_measurement_state_query_errors(self, monkeypatch) -> None:
        from controldesk_mcp.com_bridge.domains import variable_com

        var = _make_variable(name="Engine_rpm", var_type=7)
        type(var).ValueConverted = PropertyMock(return_value=None)
        app = _make_app_with_variables([var])
        monkeypatch.setattr(
            variable_com,
            "is_measurement_running",
            MagicMock(side_effect=BridgeConnectionError("ControlDesk disconnected")),
        )

        with pytest.raises(BridgeConnectionError, match="ControlDesk disconnected"):
            read_scalar_variable(app, "Engine_rpm")


# ── write_scalar_variable ─────────────────────────────────────────────────────


class TestWriteScalarVariable:
    def test_writes_converted_value(self) -> None:
        var = _make_variable(name="f_Kp_1")
        app = _make_app_with_variables([var])
        result = write_scalar_variable(app, "f_Kp_1", 0.12)
        assert result["written"] is True
        assert result["variable_name"] == "f_Kp_1"
        assert result["value_written"] == 0.12
        assert result["value_format"] == "Converted"

    def test_writes_source_value(self) -> None:
        var = _make_variable(name="f_Kp_1")
        app = _make_app_with_variables([var])
        result = write_scalar_variable(app, "f_Kp_1", 2048, value_format="Source")
        assert result["written"] is True
        assert result["unit"] == "raw"

    def test_offline_setter_failure_reports_unknown_outcome_and_cause(self) -> None:
        var = _make_variable()
        exc = Exception(-2147352567, "Exception occurred", (None, None, "The device must be in online mode."))
        type(var).ValueConverted = PropertyMock(side_effect=exc)
        app = _make_app_with_variables([var])

        with pytest.raises(BridgeOperationError) as caught:
            write_scalar_variable(app, "f_Kp_1", 1.0)

        assert caught.value.error_code == "VARIABLE_WRITE_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False
        assert caught.value.hresult == 0x80020009
        assert "DEVICE_NOT_ONLINE" in str(caught.value)
        assert "may have changed" in str(caught.value)
        assert "before retry" in caught.value.recovery_hint.lower()
        assert "controldesk_calibration_start" in caught.value.recovery_hint
        assert caught.value.com_interface == "IXaParameterVariable"
        assert caught.value.com_method == "Value(set)"

    def test_raises_precondition_for_missing_variable(self) -> None:
        app = _make_app_with_variables([])
        with pytest.raises(BridgePreconditionError):
            write_scalar_variable(app, "nonexistent", 1.0)

    def test_includes_timestamp(self) -> None:
        var = _make_variable(name="f_Kp_1")
        app = _make_app_with_variables([var])
        result = write_scalar_variable(app, "f_Kp_1", 0.5)
        assert result["timestamp_utc"].endswith("Z")


# ── read_curve_variable ───────────────────────────────────────────────────────


def _make_curve_variable(name: str = "FuelCurve") -> MagicMock:
    var = MagicMock()
    ident = _make_identifier(unique_name=name)
    type(var).Identifier = PropertyMock(return_value=ident)
    type(var).Type = PropertyMock(return_value="Curve")
    type(var).IsWritable = PropertyMock(return_value=True)
    type(var).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=False)

    axis = MagicMock()
    type(axis).AxisType = PropertyMock(return_value=0)
    type(axis).ValueConverted = PropertyMock(return_value=(0.0, 1.0, 2.0))
    type(axis).ValueSource = PropertyMock(return_value=(0, 1, 2))
    type(axis).Unit = PropertyMock(return_value="rpm")
    var.Axis = axis

    func = MagicMock()
    type(func).ValueConverted = PropertyMock(return_value=(1.5, 1.6, 1.7))
    type(func).ValueSource = PropertyMock(return_value=(100, 110, 120))
    type(func).Unit = PropertyMock(return_value="V")
    var.FunctionValues = func
    return var


class TestReadCurveVariable:
    def test_reads_axis_and_function_values(self) -> None:
        var = _make_curve_variable("FuelCurve")
        app = _make_app_with_variables([var])
        result = read_curve_variable(app, "FuelCurve")
        assert result["variable_type"] == "Curve"
        assert result["axis"]["size"] == 3
        assert len(result["axis"]["values"]) == 3
        assert result["function_values"]["size"] == 3
        assert result["axis"]["unit"] == "rpm"
        assert result["function_values"]["unit"] == "V"

    def test_reads_source_format(self) -> None:
        var = _make_curve_variable("FuelCurve")
        app = _make_app_with_variables([var])
        result = read_curve_variable(app, "FuelCurve", value_format="Source")
        assert result["value_format"] == "Source"

    def test_includes_timestamp(self) -> None:
        var = _make_curve_variable("FuelCurve")
        app = _make_app_with_variables([var])
        result = read_curve_variable(app, "FuelCurve")
        assert result["timestamp_utc"].endswith("Z")


# ── write_curve_variable ──────────────────────────────────────────────────────


class TestWriteCurveVariable:
    def test_writes_function_values(self) -> None:
        var = _make_curve_variable("FuelCurve")
        app = _make_app_with_variables([var])
        result = write_curve_variable(app, "FuelCurve", [1.4, 1.5, 1.6])
        assert result["written"] is True
        assert result["function_values_written"] == 3
        assert result["axis_values_written"] == 0

    def test_writes_function_and_axis_values(self) -> None:
        var = _make_curve_variable("FuelCurve")
        app = _make_app_with_variables([var])
        result = write_curve_variable(app, "FuelCurve", [1.4, 1.5, 1.6], axis_values=[0.0, 1.5, 3.0])
        assert result["written"] is True
        assert result["axis_values_written"] == 3

    def test_includes_timestamp(self) -> None:
        var = _make_curve_variable("FuelCurve")
        app = _make_app_with_variables([var])
        result = write_curve_variable(app, "FuelCurve", [1.4, 1.5, 1.6])
        assert result["timestamp_utc"].endswith("Z")


# ── read_map_variable ─────────────────────────────────────────────────────────


def _make_map_variable(name: str = "FuelMap") -> MagicMock:
    var = MagicMock()
    ident = _make_identifier(unique_name=name)
    type(var).Identifier = PropertyMock(return_value=ident)
    type(var).Type = PropertyMock(return_value="Map")
    type(var).IsWritable = PropertyMock(return_value=True)
    type(var).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=False)

    x_axis = MagicMock()
    type(x_axis).AxisType = PropertyMock(return_value=0)
    type(x_axis).ValueConverted = PropertyMock(return_value=(0.0, 50.0, 100.0))
    type(x_axis).ValueSource = PropertyMock(return_value=(0, 50, 100))
    type(x_axis).Unit = PropertyMock(return_value="percent")
    var.XAxis = x_axis

    y_axis = MagicMock()
    type(y_axis).AxisType = PropertyMock(return_value=0)
    type(y_axis).ValueConverted = PropertyMock(return_value=(0, 3000))
    type(y_axis).ValueSource = PropertyMock(return_value=(0, 3000))
    type(y_axis).Unit = PropertyMock(return_value="rpm")
    var.YAxis = y_axis

    func = MagicMock()
    # COM format: [x_count][y_count] = 3 outer × 2 inner (x-major)
    # x=0,y=0→1.0  x=0,y=1→1.3 | x=1,y=0→1.1  x=1,y=1→1.4 | x=2,y=0→1.2  x=2,y=1→1.5
    type(func).ValueConverted = PropertyMock(return_value=((1.0, 1.3), (1.1, 1.4), (1.2, 1.5)))
    type(func).ValueSource = PropertyMock(return_value=((10, 13), (11, 14), (12, 15)))
    type(func).Unit = PropertyMock(return_value="mg")
    var.FunctionValues = func
    return var


class TestReadMapVariable:
    def test_reads_axes_and_matrix(self) -> None:
        var = _make_map_variable("FuelMap")
        app = _make_app_with_variables([var])
        result = read_map_variable(app, "FuelMap")
        assert result["variable_type"] == "Map"
        assert result["x_axis"]["size"] == 3
        assert result["y_axis"]["size"] == 2
        assert result["function_values"]["rows"] == 2
        assert result["function_values"]["cols"] == 3
        assert len(result["function_values"]["values"]) == 2
        assert len(result["function_values"]["values"][0]) == 3

    def test_reads_source_format(self) -> None:
        var = _make_map_variable("FuelMap")
        app = _make_app_with_variables([var])
        result = read_map_variable(app, "FuelMap", value_format="Source")
        assert result["value_format"] == "Source"

    def test_includes_timestamp(self) -> None:
        var = _make_map_variable("FuelMap")
        app = _make_app_with_variables([var])
        result = read_map_variable(app, "FuelMap")
        assert result["timestamp_utc"].endswith("Z")


# ── write_map_variable ────────────────────────────────────────────────────────


class TestWriteMapVariable:
    def test_writes_function_matrix(self) -> None:
        var = _make_map_variable("FuelMap")
        app = _make_app_with_variables([var])
        matrix = [[1.0, 1.1, 1.2], [1.3, 1.4, 1.5]]
        result = write_map_variable(app, "FuelMap", matrix)
        assert result["written"] is True
        assert result["function_values_written"] == [2, 3]
        assert result["x_axis_written"] is False
        assert result["y_axis_written"] is False

    def test_writes_with_axes(self) -> None:
        var = _make_map_variable("FuelMap")
        app = _make_app_with_variables([var])
        matrix = [[1.0, 1.1, 1.2], [1.3, 1.4, 1.5]]
        result = write_map_variable(app, "FuelMap", matrix, x_axis_values=[0.0, 50.0, 100.0], y_axis_values=[0, 3000])
        assert result["x_axis_written"] is True
        assert result["y_axis_written"] is True

    def test_includes_timestamp(self) -> None:
        var = _make_map_variable("FuelMap")
        app = _make_app_with_variables([var])
        result = write_map_variable(app, "FuelMap", [[1.0, 1.1, 1.2]])
        assert result["timestamp_utc"].endswith("Z")


class TestCurveMapTypeGuard:
    @pytest.mark.parametrize(
        ("operation", "var_type", "expected_hint"),
        [
            (lambda app: read_curve_variable(app, "Block"), "ValueBlock", "array_element"),
            (lambda app: read_map_variable(app, "Block"), "Parameter", "scalar"),
            (lambda app: write_curve_variable(app, "Block", [1.0]), "Map", "'map'"),
            (lambda app: write_map_variable(app, "Block", [[1.0]]), "ValueBlock", "list_array_elements"),
        ],
    )
    def test_rejects_known_mismatched_type_before_value_access(self, operation, var_type, expected_hint) -> None:
        var = _make_variable("Block", var_type=var_type)
        app = _make_app_with_variables([var])
        with pytest.raises(BridgePreconditionError) as exc_info:
            operation(app)
        assert exc_info.value.error_code == "VARIABLE_TYPE_MISMATCH"
        assert exc_info.value.retryable is False
        assert expected_hint in exc_info.value.recovery_hint
        assert "Axis" not in var.__dict__["_mock_children"]
        assert "XAxis" not in var.__dict__["_mock_children"]
        assert "FunctionValues" not in var.__dict__["_mock_children"]

    def test_unknown_type_falls_through_to_com(self) -> None:
        var = _make_curve_variable("FuelCurve")
        type(var).Type = PropertyMock(side_effect=Exception("Type unavailable"))
        app = _make_app_with_variables([var])
        assert read_curve_variable(app, "FuelCurve")["axis"]["size"] == 3


# ── list_array_elements ───────────────────────────────────────────────────────


def _make_array_variable(name: str = "ParamVector", count: int = 3) -> MagicMock:
    var = MagicMock()
    ident = _make_identifier(unique_name=name)
    type(var).Identifier = PropertyMock(return_value=ident)
    type(var).Type = PropertyMock(return_value="MeasurementArray")

    elements = []
    for i in range(count):
        elem = MagicMock()
        elem_ident = _make_identifier(
            unique_name=f"{name}[{i}]",
            connection_path=f"XCP()://{name}[{i}]",
            path=f"XCP()://{name}[{i}]",
        )
        type(elem).Identifier = PropertyMock(return_value=elem_ident)
        type(elem).Type = PropertyMock(return_value="Measurement")
        type(elem).IsReadable = PropertyMock(return_value=True)
        type(elem).IsWritable = PropertyMock(return_value=False)
        type(elem).Unit = PropertyMock(return_value="V")
        elements.append(elem)

    sub_col = MagicMock()
    type(sub_col).Count = PropertyMock(return_value=count)

    def _item(key):
        if isinstance(key, int):
            return elements[key]  # 0-based
        raise Exception(f"Not found: {key}")

    sub_col.Item.side_effect = _item
    var.SubElements = sub_col
    return var


class TestListArrayElements:
    def test_returns_elements_with_paths(self) -> None:
        var = _make_array_variable("ParamVector", count=3)
        app = _make_app_with_variables([var])
        result = list_array_elements(app, "ParamVector")
        assert result["total_count"] == 3
        assert len(result["elements"]) == 3
        assert result["elements"][0]["index"] == 0
        assert result["elements"][0]["path"] == "XCP()://ParamVector[0]"

    def test_result_validates_against_output_model(self) -> None:
        from controldesk_mcp.models.variable import VariableListArrayElementsResult

        app = _make_app_with_variables([_make_array_variable("ParamVector", count=2)])
        result = VariableListArrayElementsResult(**list_array_elements(app, "ParamVector"))
        assert result.total_count == 2

    def test_raises_precondition_for_missing_variable(self) -> None:
        app = _make_app_with_variables([])
        with pytest.raises(BridgePreconditionError):
            list_array_elements(app, "nonexistent")


# ── read_array_element ────────────────────────────────────────────────────────


class TestReadArrayElement:
    def test_reads_element_by_path(self) -> None:
        elem = MagicMock()
        elem_ident = _make_identifier(
            unique_name="ParamVector[0]",
            connection_path="XCP()://ParamVector[0]",
        )
        type(elem).Identifier = PropertyMock(return_value=elem_ident)
        type(elem).Type = PropertyMock(return_value="Measurement")
        type(elem).ValueConverted = PropertyMock(return_value=12.34)
        type(elem).Unit = PropertyMock(return_value="V")

        col = _make_variables_collection([])
        col.ItemByPath.side_effect = None
        col.ItemByPath.return_value = elem

        app = MagicMock()
        exp = MagicMock()
        plats = MagicMock()
        type(plats).Count = PropertyMock(return_value=1)
        plat = MagicMock()
        var_desc = MagicMock()
        var_desc.Variables = col
        plat.ActiveVariableDescription = var_desc
        plats.Item.return_value = plat
        exp.Platforms = plats
        app.ActiveExperiment = exp

        result = read_array_element(app, "XCP()://ParamVector[0]")
        assert result["element_path"] == "XCP()://ParamVector[0]"
        assert result["index"] == 0
        assert "value" in result

    def test_includes_timestamp(self) -> None:
        elem = MagicMock()
        elem_ident = _make_identifier(
            unique_name="P[1]",
            connection_path="XCP()://ParamVector[1]",
        )
        type(elem).Identifier = PropertyMock(return_value=elem_ident)
        type(elem).Type = PropertyMock(return_value="Measurement")
        type(elem).ValueConverted = PropertyMock(return_value=5.0)
        type(elem).Unit = PropertyMock(return_value="V")

        col = _make_variables_collection([])
        col.ItemByPath.side_effect = None
        col.ItemByPath.return_value = elem

        app = MagicMock()
        exp = MagicMock()
        plats = MagicMock()
        type(plats).Count = PropertyMock(return_value=1)
        plat = MagicMock()
        var_desc = MagicMock()
        var_desc.Variables = col
        plat.ActiveVariableDescription = var_desc
        plats.Item.return_value = plat
        exp.Platforms = plats
        app.ActiveExperiment = exp

        result = read_array_element(app, "XCP()://ParamVector[1]")
        assert result["timestamp_utc"].endswith("Z")

    def test_warns_when_measurement_array_element_is_empty_and_measurement_is_stopped(self, monkeypatch) -> None:
        from controldesk_mcp.com_bridge.domains import variable_com

        elem = MagicMock()
        type(elem).Type = PropertyMock(return_value="Measurement")
        type(elem).ValueConverted = PropertyMock(return_value=None)
        type(elem).Unit = PropertyMock(return_value="rpm")
        col = _make_variables_collection([])
        col.ItemByPath.side_effect = None
        col.ItemByPath.return_value = elem
        app = MagicMock()
        exp = MagicMock()
        plats = MagicMock()
        type(plats).Count = PropertyMock(return_value=1)
        plat = MagicMock()
        plat.ActiveVariableDescription = SimpleNamespace(Variables=col)
        plats.Item.return_value = plat
        exp.Platforms = plats
        app.ActiveExperiment = exp
        monkeypatch.setattr(variable_com, "is_measurement_running", lambda _app: False)

        result = read_array_element(app, "XCP()://Engine_rpm[0]")

        assert result["value"] is None
        assert result["warnings"][0]["code"] == "MEASUREMENT_NOT_RUNNING"


# ── write_array_element ───────────────────────────────────────────────────────


class TestWriteArrayElement:
    def test_writes_element_by_path(self) -> None:
        app, _, _ = _make_writable_array()

        result = write_array_element(app, "XCP()://ParamVector[0]", 15.0)
        assert result["written"] is True
        assert result["value_written"] == 15.0
        assert result["index"] == 0


# ── list_group_variables ──────────────────────────────────────────────────────


class TestListGroupVariables:
    def test_returns_root_group_when_path_empty(self) -> None:
        app = _make_app_with_variables([])
        result = list_group_variables(app, "")
        assert result["group_path"] == ""
        assert "variables" in result
        assert "sub_groups" in result

    def test_raises_precondition_for_missing_group(self) -> None:
        app = _make_app_with_variables([])
        # Force Groups.Item to raise to simulate group not found
        plat = app.ActiveExperiment.Platforms.Item(0)
        var_desc = plat.ActiveVariableDescription
        root_group = var_desc.RootGroup
        root_group.Groups.Item.side_effect = Exception("Group not found")
        with pytest.raises(BridgePreconditionError):
            list_group_variables(app, "NonExistentGroup")


# ── activate_working_page ─────────────────────────────────────────────────────


class TestActivateWorkingPage:
    def test_activates_working_page(self) -> None:
        app = _make_app_with_variables([])
        result = activate_working_page(app)
        assert result["activated"] is True
        assert result["data_set"] == "WorkingDataSet"
        assert result["platform_name"] == "XCP"
        assert result["timestamp_utc"].endswith("Z")

    def test_calls_activate_on_working_dataset(self) -> None:
        app = _make_app_with_variables([])
        activate_working_page(app)
        plat = app.ActiveExperiment.Platforms.Item(1)
        var_desc = plat.ActiveVariableDescription
        var_desc.DataSets.WorkingDataSet.Activate.assert_called_once()

    def test_raises_precondition_when_no_var_desc(self) -> None:
        app = _make_app_no_var_desc()
        with pytest.raises(BridgePreconditionError):
            activate_working_page(app)

    def test_raises_no_data_sets_when_working_data_set_is_none(self) -> None:
        app = _make_app_with_variables([])
        var_desc = app.ActiveExperiment.Platforms.Item(1).ActiveVariableDescription
        var_desc.DataSets.WorkingDataSet = None
        with pytest.raises(BridgePreconditionError) as exc_info:
            activate_working_page(app)
        assert exc_info.value.error_code == "BRIDGE_NO_DATA_SETS"


# ── activate_reference_page ───────────────────────────────────────────────────


class TestActivateReferencePage:
    def test_activates_reference_page(self) -> None:
        app = _make_app_with_variables([])
        result = activate_reference_page(app)
        assert result["activated"] is True
        assert result["data_set"] == "ReferenceDataSet"
        assert result["platform_name"] == "XCP"

    def test_calls_activate_on_reference_dataset(self) -> None:
        app = _make_app_with_variables([])
        activate_reference_page(app)
        plat = app.ActiveExperiment.Platforms.Item(1)
        var_desc = plat.ActiveVariableDescription
        var_desc.DataSets.ReferenceDataSet.Activate.assert_called_once()


# ── list_variable_descriptions ────────────────────────────────────────────────


class TestListVariableDescriptions:
    def test_returns_descriptions(self) -> None:
        app = _make_app_with_variables([])
        result = list_variable_descriptions(app, "XCP")
        assert result["platform_name"] == "XCP"
        assert result["total_count"] == 1
        assert result["variable_descriptions"][0]["name"] == "myecu"
        assert result["variable_descriptions"][0]["is_active"] is True

    def test_raises_precondition_for_unknown_platform(self) -> None:
        app = _make_app_with_variables([])
        app.ActiveExperiment.Platforms.Item.side_effect = Exception("Not found")
        with pytest.raises(BridgePreconditionError):
            list_variable_descriptions(app, "Unknown")


# ── activate_variable_description ─────────────────────────────────────────────


class TestActivateVariableDescription:
    def test_activates_description(self) -> None:
        app = _make_app_with_variables([])
        result = activate_variable_description(app, "XCP", "myecu")
        assert result["activated"] is True
        assert result["platform_name"] == "XCP"
        assert result["description_name"] == "myecu"

    def test_raises_precondition_for_missing_description(self) -> None:
        app = _make_app_with_variables([])
        app.ActiveExperiment.Platforms.Item(1).VariableDescriptions.Item.side_effect = Exception("Not found")
        with pytest.raises(BridgePreconditionError):
            activate_variable_description(app, "XCP", "nonexistent")


# ── remove_variable_description ───────────────────────────────────────────────


class TestRemoveVariableDescription:
    def test_removes_description(self) -> None:
        app = _make_app_with_variables([])
        result = remove_variable_description(app, "XCP", "myecu")
        assert result["removed"] is True
        assert result["platform_name"] == "XCP"
        assert result["description_name"] == "myecu"
        # Verify Remove() was called on the individual item, not the collection
        app.ActiveExperiment.Platforms.Item("XCP").VariableDescriptions.Item.assert_called_with("myecu")
        app.ActiveExperiment.Platforms.Item("XCP").VariableDescriptions.Item.return_value.Remove.assert_called_once()

    def test_raises_when_description_not_found(self) -> None:
        app = _make_app_with_variables([])
        app.ActiveExperiment.Platforms.Item("XCP").VariableDescriptions.Contains.return_value = False
        with pytest.raises(BridgePreconditionError):
            remove_variable_description(app, "XCP", "nonexistent")


# ── read_string_variable ──────────────────────────────────────────────────────


def _make_string_variable(name: str = "ECU_Label", value: str = "Calibration_v1") -> MagicMock:
    var = MagicMock()
    ident = _make_identifier(unique_name=name)
    type(var).Identifier = PropertyMock(return_value=ident)
    type(var).Type = PropertyMock(return_value="String")
    type(var).IsWritable = PropertyMock(return_value=True)
    type(var).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=False)
    type(var).Value = PropertyMock(return_value=value)
    type(var).MaxLength = PropertyMock(return_value=64)
    return var


class TestReadStringVariable:
    def test_reads_string_value(self) -> None:
        var = _make_string_variable("ECU_Label", "Calibration_v1")
        app = _make_app_with_variables([var])
        result = read_string_variable(app, "ECU_Label")
        assert result["variable_name"] == "ECU_Label"
        assert result["variable_type"] == "String"
        assert result["value"] == "Calibration_v1"
        assert result["max_length"] == 64
        assert result["timestamp_utc"].endswith("Z")

    def test_raises_precondition_for_missing_variable(self) -> None:
        app = _make_app_with_variables([])
        with pytest.raises(BridgePreconditionError):
            read_string_variable(app, "nonexistent")

    def test_falls_back_to_value_converted_for_string_like_parameter(self) -> None:
        var = _make_variable(name="SignalForm", var_type="Parameter")
        type(var).Value = PropertyMock(side_effect=Exception("no Value"))
        type(var).ValueConverted = PropertyMock(return_value="sine")
        app = _make_app_with_variables([var])

        result = read_string_variable(app, "SignalForm")

        assert result["value"] == "sine"
        assert result["variable_name"] == "SignalForm"

    def test_raises_precondition_when_fallback_is_not_string(self) -> None:
        var = _make_variable(name="f_Kp_1", var_type="Parameter")
        type(var).Value = PropertyMock(side_effect=Exception("no Value"))
        type(var).ValueConverted = PropertyMock(return_value=123)
        app = _make_app_with_variables([var])

        with pytest.raises(BridgePreconditionError):
            read_string_variable(app, "f_Kp_1")


# ── write_string_variable ─────────────────────────────────────────────────────


class TestWriteStringVariable:
    def test_writes_string_value(self) -> None:
        var = _make_string_variable("ECU_Label")
        app = _make_app_with_variables([var])
        result = write_string_variable(app, "ECU_Label", "Calibration_v2.0.0")
        assert result["written"] is True
        assert result["variable_name"] == "ECU_Label"
        assert result["value_written"] == "Calibration_v2.0.0"
        assert result["timestamp_utc"].endswith("Z")

    def test_raises_precondition_for_missing_variable(self) -> None:
        app = _make_app_with_variables([])
        with pytest.raises(BridgePreconditionError):
            write_string_variable(app, "nonexistent", "value")


def _make_writable_array() -> tuple[MagicMock, MagicMock, MagicMock]:
    parent = _make_array_variable()
    type(parent.Identifier).ConnectionPath = PropertyMock(return_value="XCP()://ParamVector")
    type(parent).IsWritable = PropertyMock(return_value=True)
    type(parent).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=False)
    elem = parent.SubElements.Item(0)
    type(elem).IsWritable = PropertyMock(return_value=True)
    type(elem).ValueConverted = PropertyMock(return_value=1.0)
    app = _make_app_with_variables([parent])
    collection = app.ActiveExperiment.Platforms.Item(0).ActiveVariableDescription.Variables
    collection.ItemByPath.side_effect = lambda path: {
        "XCP()://ParamVector": parent,
        "XCP()://ParamVector[0]": elem,
    }[path]
    return app, parent, elem


class TestWriteSafety:
    @pytest.mark.parametrize("kind", ["scalar", "curve", "map", "string"])
    def test_running_application_blocks_initialization_only_writes(self, kind: str) -> None:
        if kind == "scalar":
            variable = _make_variable()
            setter = type(variable).__dict__["ValueConverted"]
            write = lambda app: write_scalar_variable(app, "f_Kp_1", 1.0)  # noqa: E731
        elif kind == "curve":
            variable = _make_curve_variable()
            setter = type(variable.FunctionValues).__dict__["ValueConverted"]
            write = lambda app: write_curve_variable(app, "FuelCurve", [1.0])  # noqa: E731
        elif kind == "map":
            variable = _make_map_variable()
            setter = type(variable.FunctionValues).__dict__["ValueConverted"]
            write = lambda app: write_map_variable(app, "FuelMap", [[1.0]])  # noqa: E731
        else:
            variable = _make_string_variable()
            setter = type(variable).__dict__["Value"]
            write = lambda app: write_string_variable(app, "ECU_Label", "new")  # noqa: E731
        type(variable).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=True)
        app = _make_app_with_variables([variable])
        app.ActiveExperiment.Platforms.Item(0).RealTimeApplication.State = 1

        with pytest.raises(BridgePreconditionError) as caught:
            write(app)

        assert caught.value.error_code == "VARIABLE_INIT_ONLY_LOCKED"
        setter.assert_not_called()

    @pytest.mark.parametrize("state", [2, 7])
    def test_stopped_application_allows_initialization_only_write(self, state: int) -> None:
        variable = _make_variable()
        type(variable).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=True)
        app = _make_app_with_variables([variable])
        app.ActiveExperiment.Platforms.Item(0).RealTimeApplication.State = state

        result = write_scalar_variable(app, "f_Kp_1", 1.0)

        assert result["written"] is True
        type(variable).__dict__["ValueConverted"].assert_called_once_with(1.0)

    @pytest.mark.parametrize("state", [0, 3, 4, 5, 6, 8, 99, None, True, 2.0])
    def test_unconfirmed_application_state_blocks_initialization_only_write(self, state: object) -> None:
        variable = _make_variable()
        type(variable).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=True)
        app = _make_app_with_variables([variable])
        app.ActiveExperiment.Platforms.Item(0).RealTimeApplication.State = state

        with pytest.raises(BridgePreconditionError) as caught:
            write_scalar_variable(app, "f_Kp_1", 1.0)

        assert caught.value.retryable is False
        type(variable).__dict__["ValueConverted"].assert_not_called()

    @pytest.mark.parametrize("flag", [None, "False", 0.0])
    def test_unknown_initialization_flag_fails_closed(self, flag: object) -> None:
        variable = _make_variable()
        type(variable).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=flag)
        app = _make_app_with_variables([variable])

        with pytest.raises(BridgePreconditionError) as caught:
            write_scalar_variable(app, "f_Kp_1", 1.0)

        assert caught.value.error_code == "VARIABLE_WRITE_SAFETY_UNKNOWN"
        type(variable).__dict__["ValueConverted"].assert_not_called()

    def test_failed_initialization_flag_is_exposed_as_unknown(self) -> None:
        variable = _make_variable()
        type(variable).IsChangeableOnlyDuringInitialization = PropertyMock(side_effect=RuntimeError("unavailable"))
        app = _make_app_with_variables([variable])

        metadata = find_variable(app, "f_Kp_1")
        with pytest.raises(BridgePreconditionError) as caught:
            write_scalar_variable(app, "f_Kp_1", 1.0)

        assert metadata["is_changeable_only_during_initialization"] is None
        assert metadata["identifier"]["platform_name"] == "XCP"
        assert caught.value.error_code == "VARIABLE_WRITE_SAFETY_UNKNOWN"
        type(variable).__dict__["ValueConverted"].assert_not_called()

    def test_unavailable_runtime_state_blocks_write(self) -> None:
        variable = _make_variable()
        type(variable).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=True)
        app = _make_app_with_variables([variable])
        platform = app.ActiveExperiment.Platforms.Item(0)
        type(platform).RealTimeApplication = PropertyMock(side_effect=RuntimeError("state unavailable"))

        with pytest.raises(BridgePreconditionError) as caught:
            write_scalar_variable(app, "f_Kp_1", 1.0)

        assert caught.value.error_code == "VARIABLE_APPLICATION_STATE_UNKNOWN"
        type(variable).__dict__["ValueConverted"].assert_not_called()

    def test_missing_platform_name_blocks_write(self) -> None:
        variable = _make_variable()
        type(variable).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=True)
        type(variable.Identifier).PlatformName = PropertyMock(return_value="")
        app = _make_app_with_variables([variable])

        with pytest.raises(BridgePreconditionError) as caught:
            write_scalar_variable(app, "f_Kp_1", 1.0)

        assert caught.value.error_code == "VARIABLE_APPLICATION_STATE_UNKNOWN"
        type(variable).__dict__["ValueConverted"].assert_not_called()

    @pytest.mark.parametrize("writable", [False, None, "True"])
    def test_unwritable_or_unknown_variable_is_not_written(self, writable: object) -> None:
        variable = _make_variable()
        type(variable).IsWritable = PropertyMock(return_value=writable)
        app = _make_app_with_variables([variable])

        with pytest.raises(BridgePreconditionError) as caught:
            write_scalar_variable(app, "f_Kp_1", 1.0)

        assert caught.value.error_code == (
            "VARIABLE_NOT_WRITABLE" if writable is False else "VARIABLE_WRITE_SAFETY_UNKNOWN"
        )
        type(variable).__dict__["ValueConverted"].assert_not_called()

    def test_array_element_uses_parent_initialization_flag(self) -> None:
        app, parent, elem = _make_writable_array()
        type(parent).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=True)
        app.ActiveExperiment.Platforms.Item(0).RealTimeApplication.State = 1

        with pytest.raises(BridgePreconditionError) as caught:
            write_array_element(app, "XCP()://ParamVector[0]", 2.0)

        assert caught.value.error_code == "VARIABLE_INIT_ONLY_LOCKED"
        type(elem).__dict__["ValueConverted"].assert_not_called()

    def test_array_element_rejects_unknown_parent_restriction(self) -> None:
        app, parent, elem = _make_writable_array()
        type(parent).IsChangeableOnlyDuringInitialization = PropertyMock(side_effect=RuntimeError("unavailable"))

        with pytest.raises(BridgePreconditionError) as caught:
            write_array_element(app, "XCP()://ParamVector[0]", 2.0)

        assert caught.value.error_code == "VARIABLE_WRITE_SAFETY_UNKNOWN"
        type(elem).__dict__["ValueConverted"].assert_not_called()

    def test_array_element_rejects_unverified_parent(self) -> None:
        app, parent, elem = _make_writable_array()
        other = _make_array_variable("Different")
        parent.SubElements.Item.side_effect = None
        parent.SubElements.Item.return_value = other.SubElements.Item(0)

        with pytest.raises(BridgePreconditionError) as caught:
            write_array_element(app, "XCP()://ParamVector[0]", 2.0)

        assert caught.value.error_code == "VARIABLE_PARENT_UNVERIFIED"
        type(elem).__dict__["ValueConverted"].assert_not_called()

    def test_array_element_requires_writable_child(self) -> None:
        app, _, elem = _make_writable_array()
        type(elem).IsWritable = PropertyMock(return_value=False)

        with pytest.raises(BridgePreconditionError) as caught:
            write_array_element(app, "XCP()://ParamVector[0]", 2.0)

        assert caught.value.error_code == "VARIABLE_NOT_WRITABLE"
        type(elem).__dict__["ValueConverted"].assert_not_called()

    def test_common_axis_is_checked_before_curve_function_write(self) -> None:
        variable = _make_curve_variable()
        axis = variable.Axis
        type(axis).AxisType = PropertyMock(return_value=2)
        type(axis).IsWritable = PropertyMock(return_value=True)
        type(axis).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=True)
        type(axis).Identifier = PropertyMock(return_value=_make_identifier(unique_name="SharedAxis"))
        app = _make_app_with_variables([variable])
        app.ActiveExperiment.Platforms.Item(0).RealTimeApplication.State = 1

        with pytest.raises(BridgePreconditionError) as caught:
            write_curve_variable(app, "FuelCurve", [1.0], axis_values=[0.0])

        assert caught.value.error_code == "VARIABLE_INIT_ONLY_LOCKED"
        type(variable.FunctionValues).__dict__["ValueConverted"].assert_not_called()
        type(axis).__dict__["ValueConverted"].assert_not_called()

    def test_common_axis_checks_its_own_platform(self) -> None:
        variable = _make_curve_variable()
        axis = variable.Axis
        axis_identifier = _make_identifier(unique_name="SharedAxis")
        type(axis_identifier).PlatformName = PropertyMock(return_value="OtherPlatform")
        type(axis).AxisType = PropertyMock(return_value=2)
        type(axis).IsWritable = PropertyMock(return_value=True)
        type(axis).IsChangeableOnlyDuringInitialization = PropertyMock(return_value=True)
        type(axis).Identifier = PropertyMock(return_value=axis_identifier)
        app = _make_app_with_variables([variable])
        platforms = app.ActiveExperiment.Platforms
        parent_platform = platforms.Item(0)
        parent_platform.RealTimeApplication.State = 2
        axis_platform = SimpleNamespace(RealTimeApplication=SimpleNamespace(State=1))
        platforms.Item.side_effect = lambda key: axis_platform if key == "OtherPlatform" else parent_platform

        with pytest.raises(BridgePreconditionError) as caught:
            write_curve_variable(app, "FuelCurve", [1.0], axis_values=[0.0])

        assert caught.value.error_code == "VARIABLE_INIT_ONLY_LOCKED"
        type(variable.FunctionValues).__dict__["ValueConverted"].assert_not_called()

    def test_map_checks_both_axes_before_first_write(self) -> None:
        variable = _make_map_variable()
        type(variable.YAxis).AxisType = PropertyMock(return_value=1)
        app = _make_app_with_variables([variable])

        with pytest.raises(BridgePreconditionError) as caught:
            write_map_variable(app, "FuelMap", [[1.0]], x_axis_values=[0.0], y_axis_values=[0.0])

        assert caught.value.error_code == "VARIABLE_NOT_WRITABLE"
        type(variable.XAxis).__dict__["ValueConverted"].assert_not_called()
        type(variable.FunctionValues).__dict__["ValueConverted"].assert_not_called()

    def test_missing_axis_does_not_report_success(self) -> None:
        variable = _make_curve_variable()
        variable.Axis = None
        app = _make_app_with_variables([variable])

        with pytest.raises(BridgePreconditionError) as caught:
            write_curve_variable(app, "FuelCurve", [1.0], axis_values=[0.0])

        assert caught.value.error_code == "VARIABLE_WRITE_SAFETY_UNKNOWN"
        type(variable.FunctionValues).__dict__["ValueConverted"].assert_not_called()

    def test_failed_setter_is_non_retryable_and_reports_unknown_outcome(self) -> None:
        variable = _make_variable()
        type(variable).ValueConverted = PropertyMock(side_effect=RuntimeError("connection lost"))
        app = _make_app_with_variables([variable])

        with pytest.raises(BridgeOperationError) as caught:
            write_scalar_variable(app, "f_Kp_1", 1.0)

        assert caught.value.error_code == "VARIABLE_WRITE_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False
        assert "before retry" in caught.value.recovery_hint.lower()

    def test_partial_curve_write_is_non_retryable(self) -> None:
        variable = _make_curve_variable()
        type(variable.Axis).ValueConverted = PropertyMock(side_effect=RuntimeError("connection lost"))
        app = _make_app_with_variables([variable])

        with pytest.raises(BridgeOperationError) as caught:
            write_curve_variable(app, "FuelCurve", [1.0], axis_values=[0.0])

        type(variable.FunctionValues).__dict__["ValueConverted"].assert_called_once_with((1.0,))
        assert caught.value.error_code == "VARIABLE_WRITE_OUTCOME_UNKNOWN"
        assert caught.value.retryable is False

    def test_offline_error_after_curve_function_write_reports_partial_outcome(self) -> None:
        variable = _make_curve_variable()
        type(variable.Axis).ValueConverted = PropertyMock(
            side_effect=RuntimeError("The device must be in online mode.")
        )
        app = _make_app_with_variables([variable])

        with pytest.raises(BridgeOperationError) as caught:
            write_curve_variable(app, "FuelCurve", [1.0], axis_values=[0.0])

        type(variable.FunctionValues).__dict__["ValueConverted"].assert_called_once_with((1.0,))
        assert caught.value.error_code == "VARIABLE_WRITE_OUTCOME_UNKNOWN"
        assert "DEVICE_NOT_ONLINE" in str(caught.value)
        assert caught.value.retryable is False
        assert "before retry" in caught.value.recovery_hint.lower()

    def test_offline_error_after_map_axis_write_reports_partial_outcome(self) -> None:
        variable = _make_map_variable()
        type(variable.YAxis).ValueConverted = PropertyMock(
            side_effect=RuntimeError("The device must be in online mode.")
        )
        app = _make_app_with_variables([variable])

        with pytest.raises(BridgeOperationError) as caught:
            write_map_variable(app, "FuelMap", [[1.0]], x_axis_values=[0.0], y_axis_values=[0.0])

        type(variable.XAxis).__dict__["ValueConverted"].assert_called_once_with((0.0,))
        type(variable.FunctionValues).__dict__["ValueConverted"].assert_not_called()
        assert caught.value.error_code == "VARIABLE_WRITE_OUTCOME_UNKNOWN"
        assert "DEVICE_NOT_ONLINE" in str(caught.value)
        assert caught.value.retryable is False


# ── Multi-application SDF platforms (sub-platforms) ──────────────────────────


class _FakeCollection:
    def __init__(self, items: list[Any]) -> None:
        self._items = items
        self.Count = len(items)

    def Item(self, key: Any) -> Any:  # noqa: N802 - COM name
        if isinstance(key, int):
            return self._items[key]
        for item in self._items:
            if getattr(item, "Name", None) == key or item.Identifier.UniqueName == key:
                return item
        raise LookupError(key)

    def ItemByPath(self, path: str) -> Any:  # noqa: N802 - COM name
        for item in self._items:
            if item.Identifier.ConnectionPath == path:
                return item
        raise LookupError(path)


def _sdf_variable(trc: str, unique_name: str, value: float = 0.0) -> SimpleNamespace:
    return SimpleNamespace(
        Type="Parameter",
        Identifier=SimpleNamespace(
            UniqueName=unique_name,
            Path=f"{trc}/{unique_name}",
            ConnectionPath=f"Platform()://{trc}/{unique_name}",
            PlatformName="Platform",
        ),
        IsReadable=True,
        IsWritable=True,
        IsChangeableOnlyDuringInitialization=False,
        Unit="",
        ValueConverted=value,
    )


def _sub_platform(name: str, variables: list[SimpleNamespace]) -> SimpleNamespace:
    data_sets = SimpleNamespace(WorkingDataSet=MagicMock(), ReferenceDataSet=MagicMock())
    description = SimpleNamespace(Variables=_FakeCollection(variables), DataSets=data_sets)
    return SimpleNamespace(Name=name, ActiveVariableDescription=description, Platforms=_FakeCollection([]))


def _make_sdf_app(io_variables: list[SimpleNamespace], can_variables: list[SimpleNamespace]) -> SimpleNamespace:
    """Mirror a SCALEXIO multi-application SDF: the parent description exposes no variables or data sets."""
    sub_platforms = [_sub_platform("Platform_2", can_variables), _sub_platform("Platform_3", io_variables)]
    parent = SimpleNamespace(
        Name="Platform",
        ActiveVariableDescription=SimpleNamespace(Variables=None, DataSets=None, RootGroup=None),
        Platforms=_FakeCollection(sub_platforms),
    )
    return SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=_FakeCollection([parent])))


_TERM30 = "Model Root/IO/AirSuspension/ECU_Supply/>Term30_AS_Relais/Control/Value"
_TERM30_PATH = f"Platform()://AirSuspension_IOModel/{_TERM30}"


class TestMultiApplicationSdf:
    def test_find_resolves_connection_path_on_sub_platform(self) -> None:
        app = _make_sdf_app([_sdf_variable("AirSuspension_IOModel", _TERM30)], [])

        result = find_variable(app, _TERM30_PATH)

        assert result["found"] is True
        assert result["identifier"]["connection_path"] == _TERM30_PATH

    def test_write_scalar_targets_sub_platform_variable(self) -> None:
        variable = _sdf_variable("AirSuspension_IOModel", _TERM30)
        app = _make_sdf_app([variable], [])

        result = write_scalar_variable(app, _TERM30_PATH, 1)

        assert result["written"] is True
        assert variable.ValueConverted == 1

    @pytest.mark.parametrize("also_in_parent", [False, True])
    @pytest.mark.parametrize("platform_name", ["Platform", "Platform_3"])
    def test_initialization_only_write_does_not_trust_parent_state(
        self, also_in_parent: bool, platform_name: str
    ) -> None:
        variable = _sdf_variable("AirSuspension_IOModel", _TERM30)
        variable.IsChangeableOnlyDuringInitialization = True
        variable.Identifier.PlatformName = platform_name
        app = _make_sdf_app([variable], [])
        parent = app.ActiveExperiment.Platforms.Item(0)
        parent.RealTimeApplication = SimpleNamespace(State=2)
        if also_in_parent:
            parent.ActiveVariableDescription.Variables = _FakeCollection([variable])

        with pytest.raises(BridgePreconditionError) as caught:
            write_scalar_variable(app, _TERM30_PATH, 1)

        assert caught.value.error_code == "VARIABLE_APPLICATION_STATE_UNKNOWN"
        assert variable.ValueConverted == 0

    @pytest.mark.parametrize("kind", ["curve", "map"])
    def test_initialization_only_common_axis_does_not_trust_parent_state(self, kind: str) -> None:
        axis = _sdf_variable("AirSuspension_IOModel", "SharedAxis")
        axis.AxisType = 2
        axis.IsChangeableOnlyDuringInitialization = True
        axis.ValueConverted = (0.0,)
        variable = _sdf_variable("Root", kind)
        variable.Type = kind.title()
        variable.Axis = axis
        variable.XAxis = SimpleNamespace(AxisType=0, ValueConverted=(0.0,))
        variable.YAxis = axis
        variable.FunctionValues = SimpleNamespace(ValueConverted=(1.0,))
        app = _make_sdf_app([axis], [])
        parent = app.ActiveExperiment.Platforms.Item(0)
        parent.RealTimeApplication = SimpleNamespace(State=2)
        parent.ActiveVariableDescription.Variables = _FakeCollection([variable])

        with pytest.raises(BridgePreconditionError) as caught:
            if kind == "curve":
                write_curve_variable(app, variable.Identifier.ConnectionPath, [2.0], axis_values=[1.0])
            else:
                write_map_variable(
                    app, variable.Identifier.ConnectionPath, [[2.0]], x_axis_values=[0.0], y_axis_values=[1.0]
                )

        assert caught.value.error_code == "VARIABLE_APPLICATION_STATE_UNKNOWN"
        assert axis.ValueConverted == (0.0,)
        assert variable.XAxis.ValueConverted == (0.0,)
        assert variable.FunctionValues.ValueConverted == (1.0,)

    def test_initialization_only_write_rejects_unknown_sub_platform_count(self) -> None:
        variable = _sdf_variable("AirSuspension_IOModel", _TERM30)
        variable.IsChangeableOnlyDuringInitialization = True
        app = _make_sdf_app([], [])
        parent = app.ActiveExperiment.Platforms.Item(0)
        parent.RealTimeApplication = SimpleNamespace(State=2)
        parent.ActiveVariableDescription.Variables = _FakeCollection([variable])
        parent.Platforms = SimpleNamespace(Count="unavailable")

        with pytest.raises(BridgePreconditionError) as caught:
            write_scalar_variable(app, _TERM30_PATH, 1)

        assert caught.value.error_code == "VARIABLE_APPLICATION_STATE_UNKNOWN"
        assert variable.ValueConverted == 0

    def test_list_all_enumerates_sub_platforms_with_platform_names(self) -> None:
        app = _make_sdf_app(
            [_sdf_variable("AirSuspension_IOModel", _TERM30)],
            [_sdf_variable("AirSuspension_FlexrayCAN", "Model Root/CAN/Enable")],
        )

        result = list_all_variables(app)

        assert result["total_count"] == 2
        assert {entry["platform_name"] for entry in result["by_type"]["Parameter"]} == {"Platform_2", "Platform_3"}

    def test_ambiguous_unique_name_is_rejected(self) -> None:
        app = _make_sdf_app(
            [_sdf_variable("AirSuspension_IOModel", "Model Root/Enable")],
            [_sdf_variable("AirSuspension_FlexrayCAN", "Model Root/Enable")],
        )

        with pytest.raises(BridgePreconditionError) as exc_info:
            find_variable(app, "Model Root/Enable")

        assert exc_info.value.error_code == "BRIDGE_VARIABLE_AMBIGUOUS"

    def test_activate_working_page_uses_sub_platform_data_sets(self) -> None:
        app = _make_sdf_app([_sdf_variable("AirSuspension_IOModel", _TERM30)], [])

        result = activate_working_page(app)

        parent = app.ActiveExperiment.Platforms.Item(0)
        for sub_platform in (parent.Platforms.Item(0), parent.Platforms.Item(1)):
            sub_platform.ActiveVariableDescription.DataSets.WorkingDataSet.Activate.assert_called_once_with()
        assert result["platform_names"] == ["Platform_2", "Platform_3"]
