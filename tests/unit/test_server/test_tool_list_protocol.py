"""Wire-level tests for dynamic tool-list behavior across MCP protocol eras."""

from __future__ import annotations

import anyio
import pytest
from mcp import Client
from mcp.server.mcpserver import Context
from mcp.types import ToolAnnotations

from controldesk_mcp.models.tooldecorator.metainfo import MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.server import MCPServer, MCPToolCategory

_MODERN = "2026-07-28"
_META = MetaInfo(ToolDomain.LAYOUT, ToolGroup.LIFECYCLE)
_ANN = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def _make_server() -> MCPServer:
    srv = MCPServer(name="tool-list-test")

    @srv.tool(name="zeta_main", tool_category=MCPToolCategory.MAIN, meta=_META, annotations=_ANN)
    def zeta_main() -> str:
        return "z"

    @srv.tool(name="alpha_main", tool_category=MCPToolCategory.MAIN, meta=_META, annotations=_ANN)
    def alpha_main() -> str:
        return "a"

    @srv.tool(
        name="layout_addon",
        tool_category=MCPToolCategory.ADD_ON,
        lazy_loading=True,
        meta=_META,
        annotations=_ANN,
    )
    def layout_addon() -> str:
        return "addon"

    @srv.tool(name="layout_discover", tool_category=MCPToolCategory.SEARCH, meta=_META, annotations=_ANN)
    async def layout_discover(ctx: Context) -> str:
        await srv.activate_domain_tools(ToolDomain.LAYOUT, ctx)
        return "ok"

    return srv


async def _names(client: Client) -> list[str]:
    return [t.name for t in (await client.list_tools()).tools]


@pytest.mark.asyncio
async def test_tools_list_is_sorted_by_name() -> None:
    async with Client(_make_server(), mode=_MODERN) as client:
        names = await _names(client)

    assert names == sorted(names)


@pytest.mark.asyncio
async def test_modern_listen_stream_receives_tools_changed_on_activation() -> None:
    async with Client(_make_server(), mode=_MODERN) as client:
        assert "layout_addon" not in await _names(client)

        async with client.listen(tools_list_changed=True) as sub:
            await client.call_tool("layout_discover", {})
            with anyio.fail_after(5):
                event = await sub.__anext__()

        assert type(event).__name__ == "ToolsListChanged"
        assert "layout_addon" in await _names(client)


@pytest.mark.asyncio
async def test_legacy_session_receives_tools_changed_on_activation() -> None:
    received: list[str] = []

    async def _on_message(message) -> None:
        root = getattr(message, "root", message)
        method = getattr(root, "method", None)
        if method:
            received.append(method)

    async with Client(_make_server(), mode="legacy", message_handler=_on_message) as client:
        await client.call_tool("layout_discover", {})
        with anyio.fail_after(5):
            while "notifications/tools/list_changed" not in received:
                await anyio.sleep(0.01)

        assert "layout_addon" in await _names(client)
