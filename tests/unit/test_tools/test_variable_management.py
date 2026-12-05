"""Unit tests for variable management MCP tools.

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
from controldesk_mcp.models.variable import (
    DataSetActivateReferencePageResult,
    DataSetActivateWorkingPageResult,
    DataSetManageAction,
    DataSetManageInput,
    VariableDescriptionActivateResult,
    VariableDescriptionListResult,
    VariableDescriptionManageAction,
    VariableDescriptionManageInput,
    VariableDescriptionRemoveResult,
    VariableDiscoverResult,
    VariableFindInput,
    VariableFindResult,
    VariableListAction,
    VariableListAllResult,
    VariableListArrayElementsResult,
    VariableListGroupVariablesResult,
    VariableListInput,
    VariableReadArrayElementResult,
    VariableReadCurveResult,
    VariableReadInput,
    VariableReadMapResult,
    VariableReadScalarResult,
    VariableReadStringResult,
    VariableReadType,
    VariableWriteAction,
    VariableWriteArrayElementResult,
    VariableWriteCurveResult,
    VariableWriteDryRunResult,
    VariableWriteInput,
    VariableWriteMapResult,
    VariableWriteScalarResult,
    VariableWriteStringResult,
)

_TS = "2024-01-01T00:00:00Z"
_ERROR = ErrorEnvelope(error_code="E001", category="UNKNOWN", message="fail", retryable=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize("action", ["scalar", "array_element"])
@pytest.mark.parametrize(
    ("has_sub_platforms", "error_code"),
    [(False, "VARIABLE_INIT_ONLY_LOCKED"), (True, "VARIABLE_APPLICATION_STATE_UNKNOWN")],
)
async def test_runtime_lock_reaches_mcp_without_writing(
    mode: str, action: str, has_sub_platforms: bool, error_code: str
) -> None:
    from controldesk_mcp.server.app import mcp

    parent = MagicMock()
    parent.Identifier = SimpleNamespace(UniqueName="Fixed", Path="VEOS()://Fixed", PlatformName="VEOS")
    parent.IsWritable = True
    parent.IsChangeableOnlyDuringInitialization = True
    parent.Type = "Parameter"
    type(parent).ValueConverted = PropertyMock(return_value=1.0)
    element = MagicMock()
    element.Identifier = SimpleNamespace(Path="VEOS()://Fixed[0]")
    element.IsWritable = True
    type(element).ValueConverted = PropertyMock(return_value=1.0)
    parent.SubElements.Item.return_value = element
    variables = SimpleNamespace(ItemByPath=lambda path: {"VEOS()://Fixed": parent, "VEOS()://Fixed[0]": element}[path])
    platform = SimpleNamespace(
        ActiveVariableDescription=SimpleNamespace(Variables=variables),
        RealTimeApplication=SimpleNamespace(State=2 if has_sub_platforms else 1),
        Platforms=SimpleNamespace(Count=int(has_sub_platforms), Item=lambda _: SimpleNamespace()),
    )
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Count=1, Item=lambda _: platform)))
    connection = SimpleNamespace(get_app=lambda: app)

    async def dispatch_fake(fn, *args):
        return fn(*args)

    params = (
        {"action": action, "variable_name": "VEOS()://Fixed", "value": 2.0}
        if action == "scalar"
        else {"action": action, "element_path": "VEOS()://Fixed[0]", "value": 2.0}
    )
    with (
        patch("controldesk_mcp.com_bridge.get_connection", return_value=connection),
        patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
    ):
        async with Client(mcp, mode=mode) as client:
            result = await client.call_tool("controldesk_variable_write", {"params": params})

    assert result.is_error
    assert len(result.content) == 1 and isinstance(result.content[0], TextContent)
    text = result.content[0].text
    payload = json.loads(text)
    assert payload["error_code"] == error_code
    assert payload["retryable"] is False
    type(parent).__dict__["ValueConverted"].assert_not_called()
    type(element).__dict__["ValueConverted"].assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_offline_setter_failure_reaches_mcp_as_unknown_outcome(mode: str) -> None:
    from controldesk_mcp.server.app import mcp

    path = "VEOS()://Parameter"
    variable = MagicMock()
    variable.Identifier = SimpleNamespace(UniqueName="Parameter", Path=path, PlatformName="VEOS")
    variable.IsWritable = True
    variable.IsChangeableOnlyDuringInitialization = False
    variable.Type = "Parameter"
    exc = Exception(-2147352567, "Exception occurred", (None, None, "The device must be in online mode."))
    type(variable).ValueConverted = PropertyMock(side_effect=exc)
    variables = SimpleNamespace(ItemByPath=lambda _path: variable)
    platform = SimpleNamespace(Name="VEOS", ActiveVariableDescription=SimpleNamespace(Variables=variables))
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Count=1, Item=lambda _: platform)))
    connection = SimpleNamespace(get_app=lambda: app)

    async def dispatch_fake(fn, *args):
        return fn(*args)

    with (
        patch("controldesk_mcp.com_bridge.get_connection", return_value=connection),
        patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
    ):
        async with Client(mcp, mode=mode) as client:
            result = await client.call_tool(
                "controldesk_variable_write", {"params": {"action": "scalar", "variable_name": path, "value": 1.0}}
            )

    assert result.is_error
    assert len(result.content) == 1 and isinstance(result.content[0], TextContent)
    text = result.content[0].text
    payload = json.loads(text)
    assert payload["error_code"] == "VARIABLE_WRITE_OUTCOME_UNKNOWN"
    assert payload["category"] == "OPERATION"
    assert "DEVICE_NOT_ONLINE" in payload["message"]
    assert "may have changed" in payload["message"]
    assert payload["retryable"] is False
    assert "before retry" in payload["recovery_hint"].lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_variable_tool_contract_discloses_mirrored_memory(mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from controldesk_mcp.server.app import mcp

    monkeypatch.setattr(mcp, "output_schemas", True)  # the "written" caveat is also in the output schema
    async with Client(mcp, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    assert "mirrored-memory" in tools["controldesk_variable_read"].description
    write = tools["controldesk_variable_write"]
    assert "mirrored memory" in write.description
    assert "does not independently confirm" in write.description
    assert "VARIABLE_APPLICATION_STATE_UNKNOWN" in write.description
    assert "VARIABLE_WRITE_OUTCOME_UNKNOWN" in write.description
    assert "online calibration is not required" in tools["controldesk_variable_list"].description
    for kind in ("Scalar", "ArrayElement", "String", "Curve", "Map"):
        description = write.output_schema["$defs"][f"VariableWrite{kind}Result"]["properties"]["written"]["description"]
        assert "does not confirm" in description
        assert "mirrored memory" in description


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize("action", ["curve", "map"])
async def test_curve_and_map_write_receipts_reach_mcp(mode: str, action: str) -> None:
    from controldesk_mcp.server.app import mcp

    path = f"VEOS()://{action}"
    variable = SimpleNamespace(
        Identifier=SimpleNamespace(UniqueName=action, Path=path, ConnectionPath=path, PlatformName="VEOS"),
        Type="Curve" if action == "curve" else "Map",
        IsWritable=True,
        IsChangeableOnlyDuringInitialization=False,
        FunctionValues=SimpleNamespace(ValueConverted=()),
        Axis=SimpleNamespace(AxisType=0, ValueConverted=()),
        XAxis=SimpleNamespace(AxisType=0, ValueConverted=()),
        YAxis=SimpleNamespace(AxisType=0, ValueConverted=()),
    )
    variables = SimpleNamespace(ItemByPath=lambda _path: variable)
    platform = SimpleNamespace(Name="VEOS", ActiveVariableDescription=SimpleNamespace(Variables=variables))
    app = SimpleNamespace(ActiveExperiment=SimpleNamespace(Platforms=SimpleNamespace(Count=1, Item=lambda _: platform)))
    connection = SimpleNamespace(get_app=lambda: app)

    async def dispatch_fake(fn, *args):
        return fn(*args)

    params = (
        {"action": action, "variable_name": path, "function_values": [1.0, 2.0], "axis_values": [3.0, 4.0]}
        if action == "curve"
        else {"action": action, "variable_name": path, "function_values": [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]}
    )
    with (
        patch("controldesk_mcp.com_bridge.get_connection", return_value=connection),
        patch("controldesk_mcp.com_bridge.dispatch", side_effect=dispatch_fake),
    ):
        async with Client(mcp, mode=mode) as client:
            result = await client.call_tool("controldesk_variable_write", {"params": params})

    assert not result.is_error, result.content
    assert len(result.content) == 1 and isinstance(result.content[0], TextContent)
    payload = json.loads(result.content[0].text)
    assert payload["written"] is True
    if action == "curve":
        assert payload["function_values_count"] == 2
        assert payload["axis_values_count"] == 2
        assert variable.FunctionValues.ValueConverted == (1.0, 2.0)
        assert variable.Axis.ValueConverted == (3.0, 4.0)
    else:
        assert (payload["rows"], payload["cols"]) == (2, 3)
        assert variable.FunctionValues.ValueConverted == [[1.0, 4.0], [2.0, 5.0], [3.0, 6.0]]


def _patch_svc(method: str, *, return_value):
    return patch(
        f"controldesk_mcp.services.variable_service.{method}",
        new_callable=AsyncMock,
        return_value=return_value,
    )


# ── TestVariableFind ──────────────────────────────────────────────────────────


class TestVariableFind:
    @pytest.mark.asyncio
    async def test_calls_service(self) -> None:
        expected = VariableFindResult(
            found=True,
            name="f_Kp_1",
            variable_type="Parameter",
            is_readable=True,
            is_writable=True,
        )
        with _patch_svc("find_variable", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_find

            result = await variable_find(VariableFindInput(identifier="f_Kp_1"))

        assert isinstance(result, VariableFindResult)
        assert result["found"] is True
        assert result["name"] == "f_Kp_1"

    @pytest.mark.asyncio
    async def test_returns_error_envelope(self) -> None:
        with _patch_svc("find_variable", return_value=_ERROR):
            from controldesk_mcp.tools.variable_management.management import variable_find

            result = await variable_find(VariableFindInput(identifier="missing"))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "E001"


# ── TestVariableRead ──────────────────────────────────────────────────────────


class TestVariableRead:
    @pytest.mark.asyncio
    async def test_scalar_calls_service(self) -> None:
        expected = VariableReadScalarResult(
            variable_name="f_Kp_1",
            variable_type="Parameter",
            value=0.5,
            value_format="Converted",
            unit="deg",
            timestamp_utc=_TS,
        )
        with _patch_svc("read_scalar_variable", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_read

            result = await variable_read(VariableReadInput(read_type=VariableReadType.scalar, variable_name="f_Kp_1"))

        assert isinstance(result, VariableReadScalarResult)
        assert result["value"] == 0.5

    @pytest.mark.asyncio
    async def test_scalar_missing_variable_name(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_read

        result = await variable_read(VariableReadInput(read_type=VariableReadType.scalar))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_curve_calls_service(self) -> None:
        expected = VariableReadCurveResult(
            variable_name="FuelCurve",
            variable_type="Curve",
            axis={"size": 3, "values": [0.0, 1.0, 2.0], "unit": "rpm"},
            function_values={"size": 3, "values": [1.5, 1.6, 1.7], "unit": "V"},
            value_format="Converted",
            timestamp_utc=_TS,
        )
        with _patch_svc("read_curve_variable", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_read

            result = await variable_read(VariableReadInput(read_type=VariableReadType.curve, variable_name="FuelCurve"))

        assert isinstance(result, VariableReadCurveResult)
        assert result["variable_type"] == "Curve"

    @pytest.mark.asyncio
    async def test_curve_missing_variable_name(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_read

        result = await variable_read(VariableReadInput(read_type=VariableReadType.curve))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_map_calls_service(self) -> None:
        expected = VariableReadMapResult(
            variable_name="FuelMap",
            variable_type="Map",
            x_axis={"size": 3, "values": [0.0, 50.0, 100.0], "unit": "percent"},
            y_axis={"size": 2, "values": [0, 3000], "unit": "rpm"},
            function_values={"rows": 2, "cols": 3, "values": [[1.0, 1.1, 1.2], [1.3, 1.4, 1.5]]},
            value_format="Converted",
            timestamp_utc=_TS,
        )
        with _patch_svc("read_map_variable", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_read

            result = await variable_read(VariableReadInput(read_type=VariableReadType.map, variable_name="FuelMap"))

        assert isinstance(result, VariableReadMapResult)
        assert result["variable_type"] == "Map"

    @pytest.mark.asyncio
    async def test_map_missing_variable_name(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_read

        result = await variable_read(VariableReadInput(read_type=VariableReadType.map))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_array_element_calls_service(self) -> None:
        expected = VariableReadArrayElementResult(
            variable_name="ParamVector",
            array_path="XCP()://ParamVector",
            index=0,
            value=12.34,
            unit="V",
            timestamp_utc=_TS,
        )
        with _patch_svc("read_array_element", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_read

            result = await variable_read(
                VariableReadInput(
                    read_type=VariableReadType.array_element,
                    element_path="XCP()://ParamVector[0]",
                )
            )

        assert isinstance(result, VariableReadArrayElementResult)
        assert result["index"] == 0

    @pytest.mark.asyncio
    async def test_array_element_missing_element_path(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_read

        result = await variable_read(VariableReadInput(read_type=VariableReadType.array_element))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_string_calls_service(self) -> None:
        expected = VariableReadStringResult(
            variable_name="ECU_Label",
            variable_type="String",
            value="Calibration_v1.2.3",
            timestamp_utc=_TS,
        )
        with _patch_svc("read_string_variable", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_read

            result = await variable_read(
                VariableReadInput(read_type=VariableReadType.string, variable_name="ECU_Label")
            )

        assert isinstance(result, VariableReadStringResult)
        assert result["value"] == "Calibration_v1.2.3"

    @pytest.mark.asyncio
    async def test_string_missing_variable_name(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_read

        result = await variable_read(VariableReadInput(read_type=VariableReadType.string))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_returns_error_envelope(self) -> None:
        with _patch_svc("read_scalar_variable", return_value=_ERROR):
            from controldesk_mcp.tools.variable_management.management import variable_read

            result = await variable_read(VariableReadInput(read_type=VariableReadType.scalar, variable_name="f_Kp_1"))

        assert isinstance(result, ErrorEnvelope)


# ── TestVariableWrite ─────────────────────────────────────────────────────────


class TestVariableWrite:
    @pytest.mark.asyncio
    async def test_scalar_calls_service(self) -> None:
        expected = VariableWriteScalarResult(
            written=True,
            variable_name="f_Kp_1",
            variable_type="Parameter",
            value_written=0.12,
            value_format="Converted",
            unit="deg",
            timestamp_utc=_TS,
        )
        with _patch_svc("write_scalar_variable", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_write

            result = await variable_write(
                VariableWriteInput(
                    action=VariableWriteAction.scalar,
                    variable_name="f_Kp_1",
                    value=0.12,
                )
            )

        assert isinstance(result, VariableWriteScalarResult)
        assert result["written"] is True
        assert result["value_written"] == 0.12

    @pytest.mark.asyncio
    async def test_scalar_missing_params(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_write

        result = await variable_write(VariableWriteInput(action=VariableWriteAction.scalar, variable_name="f_Kp_1"))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_array_element_calls_service(self) -> None:
        expected = VariableWriteArrayElementResult(
            written=True,
            variable_name="ParamVector",
            array_path="XCP()://ParamVector",
            index=0,
            value_written=15.0,
            timestamp_utc=_TS,
        )
        with _patch_svc("write_array_element", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_write

            result = await variable_write(
                VariableWriteInput(
                    action=VariableWriteAction.array_element,
                    element_path="XCP()://ParamVector[0]",
                    value=15.0,
                )
            )

        assert isinstance(result, VariableWriteArrayElementResult)
        assert result["written"] is True

    @pytest.mark.asyncio
    async def test_array_element_missing_params(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_write

        result = await variable_write(VariableWriteInput(action=VariableWriteAction.array_element, value=1.0))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_string_calls_service(self) -> None:
        expected = VariableWriteStringResult(
            written=True,
            variable_name="ECU_Label",
            value_written="Calibration_v2.0.0",
            timestamp_utc=_TS,
        )
        with _patch_svc("write_string_variable", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_write

            result = await variable_write(
                VariableWriteInput(
                    action=VariableWriteAction.string,
                    variable_name="ECU_Label",
                    value="Calibration_v2.0.0",
                )
            )

        assert isinstance(result, VariableWriteStringResult)
        assert result["value_written"] == "Calibration_v2.0.0"

    @pytest.mark.asyncio
    async def test_string_missing_params(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_write

        result = await variable_write(VariableWriteInput(action=VariableWriteAction.string, value="test"))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_curve_calls_service(self) -> None:
        expected = VariableWriteCurveResult(
            written=True,
            variable_name="FuelCurve",
            function_values_count=3,
            axis_values_count=0,
            value_format="Converted",
            timestamp_utc=_TS,
        )
        with _patch_svc("write_curve_variable", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_write

            result = await variable_write(
                VariableWriteInput(
                    action=VariableWriteAction.curve,
                    variable_name="FuelCurve",
                    function_values=[1.4, 1.5, 1.6],
                )
            )

        assert isinstance(result, VariableWriteCurveResult)
        assert result["function_values_count"] == 3

    @pytest.mark.asyncio
    async def test_curve_missing_params(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_write

        result = await variable_write(VariableWriteInput(action=VariableWriteAction.curve, variable_name="FuelCurve"))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_map_calls_service(self) -> None:
        expected = VariableWriteMapResult(
            written=True,
            variable_name="FuelMap",
            rows=2,
            cols=3,
            value_format="Converted",
            timestamp_utc=_TS,
        )
        with _patch_svc("write_map_variable", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_write

            result = await variable_write(
                VariableWriteInput(
                    action=VariableWriteAction.map,
                    variable_name="FuelMap",
                    function_values=[[1.0, 1.1, 1.2], [1.3, 1.4, 1.5]],
                )
            )

        assert isinstance(result, VariableWriteMapResult)
        assert result["rows"] == 2

    @pytest.mark.asyncio
    async def test_map_missing_params(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_write

        result = await variable_write(VariableWriteInput(action=VariableWriteAction.map, variable_name="FuelMap"))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_returns_error_envelope(self) -> None:
        with _patch_svc("write_scalar_variable", return_value=_ERROR):
            from controldesk_mcp.tools.variable_management.management import variable_write

            result = await variable_write(
                VariableWriteInput(
                    action=VariableWriteAction.scalar,
                    variable_name="f_Kp_1",
                    value=0.5,
                )
            )

        assert isinstance(result, ErrorEnvelope)

    @pytest.mark.asyncio
    async def test_dry_run_returns_diff_without_writing(self) -> None:
        expected = VariableWriteDryRunResult(
            action="scalar",
            variable_name="f_Kp_1",
            current_value=0.10,
            proposed_value=0.12,
            value_format="Converted",
            unit="deg",
            would_change=True,
        )
        with _patch_svc("dry_run_write", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_write

            result = await variable_write(
                VariableWriteInput(
                    action=VariableWriteAction.scalar,
                    variable_name="f_Kp_1",
                    value=0.12,
                    dry_run=True,
                )
            )

        assert isinstance(result, VariableWriteDryRunResult)
        assert result["dry_run"] is True
        assert result["would_change"] is True
        assert result["current_value"] == 0.10
        assert result["proposed_value"] == 0.12

    @pytest.mark.asyncio
    async def test_dry_run_no_change_when_value_same(self) -> None:
        expected = VariableWriteDryRunResult(
            action="scalar",
            variable_name="f_Kp_1",
            current_value=0.12,
            proposed_value=0.12,
            value_format="Converted",
            unit="deg",
            would_change=False,
        )
        with _patch_svc("dry_run_write", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_write

            result = await variable_write(
                VariableWriteInput(
                    action=VariableWriteAction.scalar,
                    variable_name="f_Kp_1",
                    value=0.12,
                    dry_run=True,
                )
            )

        assert isinstance(result, VariableWriteDryRunResult)
        assert result["would_change"] is False

    @pytest.mark.asyncio
    async def test_dry_run_missing_params_returns_error(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_write

        result = await variable_write(
            VariableWriteInput(
                action=VariableWriteAction.scalar,
                dry_run=True,
                # no variable_name, no value
            )
        )

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("action", "expected_name", "expected_value"),
        [
            (VariableWriteAction.scalar, "f_Kp_1", 0.5),
            (VariableWriteAction.string, "f_Kp_1", "0.5"),
            (VariableWriteAction.array_element, "XCP()://Vec[1]", 0.5),
            (VariableWriteAction.curve, "f_Kp_1", [1.0, 2.0]),
            (VariableWriteAction.map, "f_Kp_1", [1.0, 2.0]),
        ],
    )
    async def test_dry_run_previews_the_fields_the_action_writes(self, action, expected_name, expected_value) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_write

        with _patch_svc("dry_run_write", return_value=_ERROR) as preview:
            await variable_write(
                VariableWriteInput(
                    action=action,
                    variable_name="f_Kp_1",
                    element_path="XCP()://Vec[1]",
                    value=0.5,
                    function_values=[1.0, 2.0],
                    dry_run=True,
                )
            )

        assert preview.await_args.kwargs["variable_name"] == expected_name
        assert preview.await_args.kwargs["proposed_value"] == expected_value

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("action", "fields", "missing"),
        [
            (VariableWriteAction.array_element, {"variable_name": "f_Kp_1", "value": 0.5}, "element_path"),
            (VariableWriteAction.curve, {"variable_name": "f_Kp_1", "value": 0.5}, "function_values"),
            (VariableWriteAction.scalar, {"element_path": "XCP()://Vec[1]", "value": 0.5}, "variable_name"),
        ],
    )
    async def test_dry_run_rejects_fields_the_action_does_not_write(self, action, fields, missing) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_write

        with _patch_svc("dry_run_write", return_value=_ERROR) as preview:
            result = await variable_write(VariableWriteInput(action=action, dry_run=True, **fields))

        assert result["error_code"] == "MISSING_PARAM"
        assert missing in result["message"]
        preview.assert_not_awaited()


# ── TestVariableList ──────────────────────────────────────────────────────────


class TestVariableList:
    @pytest.mark.asyncio
    async def test_list_all_calls_service(self) -> None:
        expected = VariableListAllResult(
            total_count=2,
            by_type={"Parameter": [{"name": "f_Kp_1"}], "Measurement": [{"name": "control_out"}]},
        )
        with _patch_svc("list_all_variables", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_list

            result = await variable_list(VariableListInput(action=VariableListAction.list_all))

        assert isinstance(result, VariableListAllResult)
        assert result["total_count"] == 2

    @pytest.mark.asyncio
    async def test_list_all_paginates_flattened_entries(self) -> None:
        expected = VariableListAllResult(
            total_count=3,
            by_type={"Parameter": [{"name": "a"}, {"name": "b"}], "Measurement": [{"name": "c"}]},
        )
        with _patch_svc("list_all_variables", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_list

            first = await variable_list(VariableListInput(action=VariableListAction.list_all, limit=2))
            second = await variable_list(VariableListInput(action=VariableListAction.list_all, offset=2, limit=2))

        assert first["by_type"] == {"Parameter": [{"name": "a"}, {"name": "b"}]}
        assert first["total_count"] == 3
        assert first["has_more"] is True
        assert first["next_offset"] == 2
        assert second["by_type"] == {"Measurement": [{"name": "c"}]}
        assert second["has_more"] is False
        assert second["next_offset"] is None

    @pytest.mark.asyncio
    async def test_list_array_elements_calls_service(self) -> None:
        expected = VariableListArrayElementsResult(
            total_count=3,
            elements=[
                {"index": 0, "path": "XCP()://ParamVector[0]"},
                {"index": 1, "path": "XCP()://ParamVector[1]"},
                {"index": 2, "path": "XCP()://ParamVector[2]"},
            ],
        )
        with _patch_svc("list_array_elements", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_list

            result = await variable_list(
                VariableListInput(
                    action=VariableListAction.list_array_elements,
                    variable_name="ParamVector",
                )
            )

        assert isinstance(result, VariableListArrayElementsResult)
        assert result["total_count"] == 3

    @pytest.mark.asyncio
    async def test_list_array_elements_missing_variable_name(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_list

        result = await variable_list(VariableListInput(action=VariableListAction.list_array_elements))

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_list_group_variables_calls_service(self) -> None:
        expected = VariableListGroupVariablesResult(
            total_count=1,
            group_path="Engine Control",
            variables=[{"name": "fuel_pressure_target", "type": "Parameter"}],
        )
        with _patch_svc("list_group_variables", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_list

            result = await variable_list(
                VariableListInput(
                    action=VariableListAction.list_group_variables,
                    group_path="Engine Control",
                )
            )

        assert isinstance(result, VariableListGroupVariablesResult)
        assert result["group_path"] == "Engine Control"

    @pytest.mark.asyncio
    async def test_returns_error_envelope(self) -> None:
        with _patch_svc("list_all_variables", return_value=_ERROR):
            from controldesk_mcp.tools.variable_management.management import variable_list

            result = await variable_list(VariableListInput(action=VariableListAction.list_all))

        assert isinstance(result, ErrorEnvelope)


# ── TestDataSetManage ─────────────────────────────────────────────────────────


class TestDataSetManage:
    @pytest.mark.asyncio
    async def test_activate_working_page_calls_service(self) -> None:
        expected = DataSetActivateWorkingPageResult(activated=True, data_set="WorkingDataSet")
        with _patch_svc("activate_working_page", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import data_set_manage

            result = await data_set_manage(DataSetManageInput(action=DataSetManageAction.activate_working_page))

        assert isinstance(result, DataSetActivateWorkingPageResult)
        assert result["activated"] is True
        assert result["data_set"] == "WorkingDataSet"

    @pytest.mark.asyncio
    async def test_activate_reference_page_calls_service(self) -> None:
        expected = DataSetActivateReferencePageResult(activated=True, data_set="ReferenceDataSet")
        with _patch_svc("activate_reference_page", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import data_set_manage

            result = await data_set_manage(DataSetManageInput(action=DataSetManageAction.activate_reference_page))

        assert isinstance(result, DataSetActivateReferencePageResult)
        assert result["activated"] is True

    @pytest.mark.asyncio
    async def test_returns_error_envelope(self) -> None:
        with _patch_svc("activate_working_page", return_value=_ERROR):
            from controldesk_mcp.tools.variable_management.management import data_set_manage

            result = await data_set_manage(DataSetManageInput(action=DataSetManageAction.activate_working_page))

        assert isinstance(result, ErrorEnvelope)


# ── TestVariableDescriptionManage ─────────────────────────────────────────────


class TestVariableDescriptionManage:
    @pytest.mark.asyncio
    async def test_list_calls_service(self) -> None:
        expected = VariableDescriptionListResult(
            platform_name="XCP",
            total_count=1,
            variable_descriptions=[{"name": "myecu", "is_active": True}],
        )
        with _patch_svc("list_variable_descriptions", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_description_manage

            result = await variable_description_manage(
                VariableDescriptionManageInput(
                    action=VariableDescriptionManageAction.list,
                    platform_name="XCP",
                )
            )

        assert isinstance(result, VariableDescriptionListResult)
        assert result["total_count"] == 1

    @pytest.mark.asyncio
    async def test_activate_calls_service(self) -> None:
        expected = VariableDescriptionActivateResult(
            activated=True,
            platform_name="XCP",
            variable_description_name="myecu_v2",
        )
        with _patch_svc("activate_variable_description", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_description_manage

            result = await variable_description_manage(
                VariableDescriptionManageInput(
                    action=VariableDescriptionManageAction.activate,
                    platform_name="XCP",
                    variable_description_name="myecu_v2",
                )
            )

        assert isinstance(result, VariableDescriptionActivateResult)
        assert result["activated"] is True
        assert result["variable_description_name"] == "myecu_v2"

    @pytest.mark.asyncio
    async def test_remove_calls_service(self) -> None:
        expected = VariableDescriptionRemoveResult(
            removed=True,
            platform_name="XCP",
            variable_description_name="myecu",
            timestamp_utc=_TS,
        )
        with _patch_svc("remove_variable_description", return_value=expected):
            from controldesk_mcp.tools.variable_management.management import variable_description_manage

            result = await variable_description_manage(
                VariableDescriptionManageInput(
                    action=VariableDescriptionManageAction.remove,
                    platform_name="XCP",
                    variable_description_name="myecu",
                )
            )

        assert isinstance(result, VariableDescriptionRemoveResult)
        assert result["removed"] is True

    @pytest.mark.asyncio
    async def test_missing_platform_name_returns_error(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_description_manage

        result = await variable_description_manage(
            VariableDescriptionManageInput(
                action=VariableDescriptionManageAction.list,
                platform_name=None,
            )
        )

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_missing_description_name_returns_error(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_description_manage

        result = await variable_description_manage(
            VariableDescriptionManageInput(
                action=VariableDescriptionManageAction.activate,
                platform_name="XCP",
                variable_description_name=None,
            )
        )

        assert isinstance(result, ErrorEnvelope)
        assert result["error_code"] == "MISSING_PARAM"

    @pytest.mark.asyncio
    async def test_returns_error_envelope(self) -> None:
        with _patch_svc("list_variable_descriptions", return_value=_ERROR):
            from controldesk_mcp.tools.variable_management.management import variable_description_manage

            result = await variable_description_manage(
                VariableDescriptionManageInput(
                    action=VariableDescriptionManageAction.list,
                    platform_name="Unknown",
                )
            )

        assert isinstance(result, ErrorEnvelope)


# ── TestVariableDiscover ──────────────────────────────────────────────────────


class TestVariableDiscover:
    @pytest.mark.asyncio
    async def test_returns_discover_result(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_discover

        result = await variable_discover(AsyncMock())

        assert isinstance(result, VariableDiscoverResult)
        assert result["status"] == "ok"
        assert len(result["tools"]) == 3

    @pytest.mark.asyncio
    async def test_discover_has_variable_list_tool(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_discover

        result = await variable_discover(AsyncMock())

        tool_names = [t["tool_name"] for t in result["tools"]]
        assert "controldesk_variable_list" in tool_names

    @pytest.mark.asyncio
    async def test_discover_has_data_set_manage_tool(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_discover

        result = await variable_discover(AsyncMock())

        tool_names = [t["tool_name"] for t in result["tools"]]
        assert "controldesk_variable_data_set_manage" in tool_names

    @pytest.mark.asyncio
    async def test_discover_has_variable_description_manage_tool(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_discover

        result = await variable_discover(AsyncMock())

        tool_names = [t["tool_name"] for t in result["tools"]]
        assert "controldesk_variable_description_manage" in tool_names

    @pytest.mark.asyncio
    async def test_variable_list_actions(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_discover

        result = await variable_discover(AsyncMock())

        variable_list_tool = next(t for t in result["tools"] if t["tool_name"] == "controldesk_variable_list")
        assert "list_all" in variable_list_tool["actions"]
        assert "list_array_elements" in variable_list_tool["actions"]
        assert "list_group_variables" in variable_list_tool["actions"]

    @pytest.mark.asyncio
    async def test_data_set_manage_actions(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_discover

        result = await variable_discover(AsyncMock())

        ds_tool = next(t for t in result["tools"] if t["tool_name"] == "controldesk_variable_data_set_manage")
        assert "activate_working_page" in ds_tool["actions"]
        assert "activate_reference_page" in ds_tool["actions"]

    @pytest.mark.asyncio
    async def test_variable_description_manage_actions(self) -> None:
        from controldesk_mcp.tools.variable_management.management import variable_discover

        result = await variable_discover(AsyncMock())

        vd_tool = next(t for t in result["tools"] if t["tool_name"] == "controldesk_variable_description_manage")
        assert "list" in vd_tool["actions"]
        assert "activate" in vd_tool["actions"]
        assert "remove" in vd_tool["actions"]


# ── TestVariableInputModels ───────────────────────────────────────────────────


class TestVariableInputModels:
    def test_variable_write_input_instantiates(self) -> None:
        assert (
            VariableWriteInput(
                action=VariableWriteAction.scalar,
                variable_name="f_Kp_1",
                value=0.5,
            )
            is not None
        )

    def test_variable_list_input_instantiates(self) -> None:
        assert VariableListInput(action=VariableListAction.list_all) is not None

    def test_variable_list_input_defaults(self) -> None:
        params = VariableListInput(action=VariableListAction.list_all)
        assert params.limit == 200
        assert params.offset == 0
        assert params.group_path == ""

    def test_data_set_manage_input_instantiates(self) -> None:
        assert DataSetManageInput(action=DataSetManageAction.activate_working_page) is not None

    def test_variable_description_manage_input_instantiates(self) -> None:
        assert (
            VariableDescriptionManageInput(
                action=VariableDescriptionManageAction.list,
                platform_name="XCP",
            )
            is not None
        )

    def test_variable_description_manage_pagination_defaults(self) -> None:
        params = VariableDescriptionManageInput(
            action=VariableDescriptionManageAction.list,
            platform_name="XCP",
        )
        assert params.limit == 200
        assert params.offset == 0
