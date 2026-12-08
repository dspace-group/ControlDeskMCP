"""Tool arguments in the shapes models commonly send are accepted or explained.

Read-only tools accept flat arguments and stringified ``params``; tools that
change state require the published shape and explain it when it is missing.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest
from mcp import Client

from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo
from controldesk_mcp.server.server import MCPServer, _normalize_arguments

_PARAMS_SCHEMA = {"properties": {"params": {"$ref": "#/$defs/Input"}}, "required": ["params"]}
_NO_ARGS_SCHEMA = {"properties": {}}


class TestNormalizeArguments:
    def test_flat_arguments_are_wrapped(self) -> None:
        wrapped = _normalize_arguments({"action": "get_state"}, _PARAMS_SCHEMA, read_only=True)
        assert wrapped == {"params": {"action": "get_state"}}

    def test_stringified_params_are_decoded(self) -> None:
        arguments = {"params": '{"action": "get_state"}'}
        assert _normalize_arguments(arguments, _PARAMS_SCHEMA, read_only=True) == {"params": {"action": "get_state"}}

    @pytest.mark.parametrize(
        "arguments",
        [
            {"params": {"action": "get_state"}},
            {"params": {}, "dry_run": True},  # misplaced field beside params: never re-wrapped
            {"params": "not json"},
            {"params": "[1, 2]"},
            {},
        ],
    )
    def test_other_shapes_are_unchanged(self, arguments: dict) -> None:
        assert _normalize_arguments(arguments, _PARAMS_SCHEMA, read_only=True) == arguments

    @pytest.mark.parametrize("arguments", [{"action": "get_state"}, {"params": '{"action": "get_state"}'}])
    def test_state_changing_tools_are_unchanged(self, arguments: dict) -> None:
        assert _normalize_arguments(arguments, _PARAMS_SCHEMA, read_only=False) == arguments

    def test_tools_without_params_are_unchanged(self) -> None:
        assert _normalize_arguments({"unexpected": 1}, _NO_ARGS_SCHEMA, read_only=True) == {"unexpected": 1}


@pytest.fixture
def measurement_server(monkeypatch: pytest.MonkeyPatch) -> tuple[MCPServer, AsyncMock]:
    from controldesk_mcp.models.measurement import MeasurementGetStateResult
    from controldesk_mcp.services import measurement_service
    from controldesk_mcp.tools.measurement.management import measurement_query

    service = AsyncMock(
        return_value=MeasurementGetStateResult(
            state="NotMeasuring", is_measuring=False, timestamp_utc="2026-01-01T00:00:00Z"
        )
    )
    monkeypatch.setattr(measurement_service, "get_measurement_state", service)
    server = MCPServer(name="argument-shapes")
    read_only = AnnotationInfo(read_only=True, destructive=False, idempotent=True)
    server.tool(name="measurement_query", annotations=read_only)(measurement_query)
    return server, service


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    "arguments",
    [
        {"params": {"action": "get_state"}},
        {"action": "get_state"},
        {"params": '{"action": "get_state"}'},
    ],
    ids=["wrapped", "flat", "stringified"],
)
async def test_accepted_argument_shapes_reach_the_service(mode, arguments, measurement_server) -> None:
    server, service = measurement_server
    async with Client(server, mode=mode) as client:
        result = await client.call_tool("measurement_query", arguments)

    assert result.is_error is False
    service.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_flat_arguments_with_unknown_field_are_still_rejected(mode, measurement_server) -> None:
    server, service = measurement_server
    async with Client(server, mode=mode) as client:
        result = await client.call_tool("measurement_query", {"action": "get_state", "limti": 10})

    assert result.is_error is True
    payload = json.loads(result.content[0].text)
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert "params.limti" in payload["detail"]
    service.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_missing_params_error_explains_the_wrapper(mode, measurement_server) -> None:
    server, service = measurement_server
    async with Client(server, mode=mode) as client:
        result = await client.call_tool("measurement_query", {})

    assert result.is_error is True
    payload = json.loads(result.content[0].text)
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert '"params"' in payload["recovery_hint"]
    service.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
@pytest.mark.parametrize(
    "arguments",
    [{"dry_run": False}, {"params": '{"dry_run": false}'}],
    ids=["flat", "stringified"],
)
async def test_state_changing_tool_requires_params_object(mode, arguments, monkeypatch) -> None:
    from controldesk_mcp.services import application_service
    from controldesk_mcp.tools.application.lifecycle import stop_controldesk

    quit_service = AsyncMock()
    monkeypatch.setattr(application_service, "quit_application", quit_service)
    server = MCPServer(name="state-changing-shape")
    server.tool(name="app_stop")(stop_controldesk)

    async with Client(server, mode=mode) as client:
        result = await client.call_tool("app_stop", arguments)

    assert result.is_error is True
    payload = json.loads(result.content[0].text)
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert '"params"' in payload["recovery_hint"]
    quit_service.assert_not_awaited()
