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
async def test_no_output_schema_mentions_the_error_envelope() -> None:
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
    server = MCPServer(name="output-schema")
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
