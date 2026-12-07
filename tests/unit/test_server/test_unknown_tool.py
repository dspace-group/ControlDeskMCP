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


def test_removed_discover_tool_is_explained_not_matched() -> None:
    known = ["controldesk_platform_disconnect", "controldesk_platform_query"]
    message = _unknown_tool_message("controldesk_platform_discover", known, frozenset(known[:1]))
    assert "removed" in message
    assert "disconnect" not in message


def test_misspelling_never_suggests_a_state_changing_tool() -> None:
    mutating = frozenset({"controldesk_app_start_or_attach", "controldesk_measurement_manage"})
    assert _suggest_tool_name("app_start_or_atach", KNOWN, mutating) is None
    assert _suggest_tool_name("controldesk_measurment_query", KNOWN, mutating) == "controldesk_measurement_query"
    # Adding only the missing prefix is exact, not a guess, so it is still offered.
    assert _suggest_tool_name("app_start_or_attach", KNOWN, mutating) == "controldesk_app_start_or_attach"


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


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_wire_misspelling_does_not_suggest_state_changing_tool(mode) -> None:
    server = MCPServer(name="unknown-tool")

    @server.tool(name="controldesk_platform_disconnect")
    def disconnect() -> str:
        return "done"

    async with Client(server, mode=mode) as client:
        with pytest.raises(MCPError) as exc:
            await client.call_tool("controldesk_platform_disconect", {})

    assert exc.value.code == INVALID_PARAMS
    assert "controldesk_platform_disconnect" not in str(exc.value)
