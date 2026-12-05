"""Unknown tool names get a suggestion of the registered name, without echoing the input."""

from __future__ import annotations

import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS

from controldesk_mcp.server.server import MCPServer, _suggest_tool_name, _unknown_tool_message

KNOWN = ["controldesk_measurement_query", "controldesk_measurement_manage", "controldesk_app_start_or_attach"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("measurement_query", "controldesk_measurement_query"),
        ("controldesk_measurment_query", "controldesk_measurement_query"),
        ("app_start_or_atach", "controldesk_app_start_or_attach"),
        ("delete_everything", None),
        ("", None),
    ],
)
def test_suggest_tool_name(name: str, expected: str | None) -> None:
    assert _suggest_tool_name(name, KNOWN) == expected


def test_message_never_contains_the_requested_name() -> None:
    message = _unknown_tool_message("measurement_query", KNOWN)
    assert "controldesk_measurement_query" in message
    assert message.count("measurement_query") == 1  # only inside the suggested full name


def test_message_without_suggestion_is_generic() -> None:
    assert "Did you mean" not in _unknown_tool_message("secret-sensitive-name", KNOWN)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_unprefixed_name_suggests_registered_tool(mode) -> None:
    server = MCPServer(name="unknown-tool")

    @server.tool(name="controldesk_ping")
    def ping() -> str:
        return "pong"

    async with Client(server, mode=mode) as client:
        with pytest.raises(MCPError) as exc:
            await client.call_tool("ping", {})

    assert exc.value.code == INVALID_PARAMS
    assert "controldesk_ping" in str(exc.value)
