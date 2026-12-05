"""Output schemas list only success types; errors still arrive as isError text."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest
from mcp import Client

import controldesk_mcp.server.registry  # noqa: F401  (registers all tools)
from controldesk_mcp.models.errors import ErrorEnvelope
from controldesk_mcp.models.measurement import MeasurementGetStateResult
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPServer


@pytest.mark.asyncio
async def test_output_schemas_are_off_by_default() -> None:
    server = MCPServer(name="default")

    @server.tool(name="ping")
    def ping() -> dict[str, str]:
        return {"pong": "yes"}

    async with Client(server) as client:
        (tool,) = (await client.list_tools()).tools
        result = await client.call_tool("ping", {})

    assert tool.output_schema is None
    assert result.structured_content is None
    assert json.loads(result.content[0].text) == {"pong": "yes"}


@pytest.mark.asyncio
async def test_no_output_schema_mentions_the_error_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp, "output_schemas", True)
    offenders = [
        tool.name for tool in await mcp.list_tools() if "ErrorEnvelope" in json.dumps(tool.output_schema or {})
    ]
    assert offenders == []


@pytest.fixture
def measurement_server(monkeypatch: pytest.MonkeyPatch) -> tuple[MCPServer, AsyncMock]:
    from controldesk_mcp.services import measurement_service
    from controldesk_mcp.tools.measurement.management import measurement_query

    service = AsyncMock()
    monkeypatch.setattr(measurement_service, "get_measurement_state", service)
    server = MCPServer(name="output-schema", output_schemas=True)
    read_only = AnnotationInfo(read_only=True, destructive=False, idempotent=True)
    server.tool(name="measurement_query", annotations=read_only)(measurement_query)
    return server, service


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_success_keeps_result_wrapper(mode, measurement_server) -> None:
    server, service = measurement_server
    service.return_value = MeasurementGetStateResult(
        state="NotMeasuring", is_measuring=False, timestamp_utc="2026-01-01T00:00:00Z"
    )
    async with Client(server, mode=mode) as client:
        result = await client.call_tool("measurement_query", {"params": {"action": "get_state"}})

    assert result.is_error is False
    assert result.structured_content["result"]["state"] == "NotMeasuring"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_error_is_still_reported_as_is_error_text(mode, measurement_server) -> None:
    server, service = measurement_server
    service.return_value = ErrorEnvelope(
        error_code="COM_DISCONNECTED",
        category="CONNECTION",
        message="Not connected.",
        recovery_hint="Call controldesk_app_start_or_attach.",
    )
    async with Client(server, mode=mode) as client:
        result = await client.call_tool("measurement_query", {"params": {"action": "get_state"}})

    assert result.is_error is True
    assert json.loads(result.content[0].text)["error_code"] == "COM_DISCONNECTED"


def test_strip_schema_titles_keeps_a_property_named_title() -> None:
    from controldesk_mcp.server.server import _strip_schema_titles

    schema = {
        "title": "Input",
        "properties": {
            "title": {"title": "Title", "type": "string"},
            "name": {"title": "Name", "type": "string"},
        },
        "$defs": {"Inner": {"title": "Inner", "properties": {"x": {"title": "X", "type": "integer"}}}},
    }
    assert _strip_schema_titles(schema) == {
        "properties": {"title": {"type": "string"}, "name": {"type": "string"}},
        "$defs": {"Inner": {"properties": {"x": {"type": "integer"}}}},
    }


@pytest.mark.asyncio
async def test_published_schemas_have_no_generated_titles() -> None:
    def titles(node, is_map=False):
        if isinstance(node, dict):
            found = 0 if is_map or "title" not in node else 1
            return found + sum(titles(v, k in {"properties", "$defs"} and not is_map) for k, v in node.items())
        if isinstance(node, list):
            return sum(titles(v) for v in node)
        return 0

    tools = await mcp.list_tools()
    assert sum(titles(t.input_schema) + titles(t.output_schema or {}) for t in tools) == 0
