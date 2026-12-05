"""Toolsets and read-only mode decide which tools the server lists and runs."""

from __future__ import annotations

import json

import anyio
import pytest
from mcp import Client

import controldesk_mcp.server.registry  # noqa: F401  (registers all tools)
from controldesk_mcp.config.toolsets import (
    ALL_TOOLSETS,
    CORE,
    TOOLSET_DOMAINS,
    format_toolsets,
    parse_toolsets,
    toolset_of,
)
from controldesk_mcp.models.tooldecorator.metainfo import AnnotationInfo, MetaInfo, ToolDomain, ToolGroup
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import MCPServer

READ_ONLY = AnnotationInfo(read_only=True, destructive=False, idempotent=True)
WRITES = AnnotationInfo(read_only=False, destructive=False, idempotent=False)

# ── Parsing ───────────────────────────────────────────────────────────────────


class TestParseToolsets:
    def test_core_alone(self) -> None:
        assert parse_toolsets("core") == {CORE}

    def test_core_is_always_included(self) -> None:
        assert parse_toolsets("bus") == {CORE, "bus"}
        assert parse_toolsets("") == {CORE}

    def test_names_are_trimmed_and_case_insensitive(self) -> None:
        assert parse_toolsets(" Bus , ECU ") == {CORE, "bus", "ecu"}

    def test_all(self) -> None:
        assert parse_toolsets("all") == ALL_TOOLSETS
        assert parse_toolsets("core,all") == ALL_TOOLSETS

    def test_unknown_name_is_rejected_with_the_valid_names(self) -> None:
        with pytest.raises(ValueError, match="Unknown toolset 'can'.*core, diagnostics, ecu, all"):
            parse_toolsets("core,can")

    def test_format_is_canonical(self) -> None:
        assert format_toolsets(parse_toolsets("diagnostics, bus")) == "core,bus,diagnostics"


# ── Mapping ───────────────────────────────────────────────────────────────────


def test_every_domain_is_in_exactly_one_toolset() -> None:
    owners: dict[str, list[str]] = {}
    for name, domains in TOOLSET_DOMAINS.items():
        for domain in domains:
            owners.setdefault(domain, []).append(name)
    assert {domain.value for domain in ToolDomain} == set(owners)
    assert all(len(names) == 1 for names in owners.values()), owners


def test_every_registered_tool_has_a_toolset_domain() -> None:
    known = {domain for domains in TOOLSET_DOMAINS.values() for domain in domains}
    missing = sorted(t.name for t in mcp._tool_manager.list_tools() if (t.meta or {}).get("domain") not in known)
    assert missing == []


def test_tool_without_domain_belongs_to_core() -> None:
    assert toolset_of(None) == CORE
    assert toolset_of({"domain": "something_new"}) == CORE


# ── Server behaviour (small server) ───────────────────────────────────────────


def _server(**kwargs) -> MCPServer:
    server = MCPServer(name="toolsets", **kwargs)

    @server.tool(
        name="controldesk_measurement_query",
        annotations=READ_ONLY,
        meta=MetaInfo(ToolDomain.MEASUREMENT, ToolGroup.RECORDING),
    )
    def measurement_query() -> str:
        return "state"

    @server.tool(
        name="controldesk_measurement_manage",
        annotations=WRITES,
        meta=MetaInfo(ToolDomain.MEASUREMENT, ToolGroup.RECORDING),
    )
    def measurement_manage() -> str:
        return "started"

    @server.tool(
        name="controldesk_bus_monitor_query",
        annotations=READ_ONLY,
        meta=MetaInfo(ToolDomain.BUS_MONITOR, ToolGroup.MONITOR_MANAGEMENT),
    )
    def bus_monitor_query() -> str:
        return "monitors"

    return server


@pytest.mark.asyncio
async def test_library_default_lists_every_tool() -> None:
    names = [tool.name for tool in await _server().list_tools()]
    assert names == ["controldesk_bus_monitor_query", "controldesk_measurement_manage", "controldesk_measurement_query"]


@pytest.mark.asyncio
async def test_disabled_toolset_is_not_listed() -> None:
    names = [tool.name for tool in await _server(toolsets={CORE}).list_tools()]
    assert names == ["controldesk_measurement_manage", "controldesk_measurement_query"]


@pytest.mark.asyncio
async def test_read_only_lists_only_read_only_tools() -> None:
    names = [tool.name for tool in await _server(read_only=True).list_tools()]
    assert names == ["controldesk_bus_monitor_query", "controldesk_measurement_query"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_calling_a_disabled_toolset_explains_how_to_enable_it(mode: str) -> None:
    async with Client(_server(toolsets={CORE}), mode=mode) as client:
        result = await client.call_tool("controldesk_bus_monitor_query", {})

    assert result.is_error is True
    error = json.loads(result.content[0].text)
    assert error["error_code"] == "TOOLSET_DISABLED"
    assert error["retryable"] is False
    assert "'bus'" in error["message"]
    assert "CONTROLDESK_TOOLSETS" in error["recovery_hint"]
    assert "Bus Navigator" in error["recovery_hint"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_read_only_mode_refuses_state_changes(mode: str) -> None:
    async with Client(_server(read_only=True), mode=mode) as client:
        refused = await client.call_tool("controldesk_measurement_manage", {})
        allowed = await client.call_tool("controldesk_measurement_query", {})

    assert refused.is_error is True
    error = json.loads(refused.content[0].text)
    assert error["error_code"] == "READ_ONLY_MODE"
    assert error["retryable"] is False
    assert "CONTROLDESK_READ_ONLY" in error["recovery_hint"]
    assert allowed.is_error is False


# ── Registered server ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_core_toolset_lists_no_licensed_module_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp, "toolsets", frozenset({CORE}))
    domains = {(tool.meta or {}).get("domain") for tool in await mcp.list_tools()}
    assert domains == TOOLSET_DOMAINS[CORE]


@pytest.mark.asyncio
async def test_read_only_mode_lists_only_read_only_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp, "read_only", True)
    tools = await mcp.list_tools()
    assert tools
    assert all(tool.annotations.read_only_hint for tool in tools)


def test_catalog_resources_follow_the_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    from controldesk_mcp.resources.domain_resources import get_domain_list, get_domain_tools
    from controldesk_mcp.resources.server_resources import get_tool_catalog

    monkeypatch.setattr(mcp, "toolsets", frozenset({CORE}))
    domains = json.loads(get_domain_list())["domains"]
    assert "bus_monitor" not in domains
    assert "measurement" in domains
    assert json.loads(get_domain_tools("bus_monitor"))["count"] == 0
    names = [tool["name"] for tool in json.loads(get_tool_catalog())["tools"]]
    assert not [name for name in names if name.startswith("controldesk_bus_")]


# ── Enabling toolsets in a session ────────────────────────────────────────────

ENABLE = "controldesk_toolset_enable"
BUS_QUERY = "controldesk_bus_monitor_query"


async def _next_event(subscription) -> object:
    with anyio.fail_after(2):
        return await anext(subscription)


async def _names(client) -> set[str]:
    return {tool.name for tool in (await client.list_tools()).tools}


@pytest.fixture
def core_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp, "toolsets", frozenset({CORE}))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_enable_tool_is_not_listed_without_a_tool_list_subscription(mode: str, core_only) -> None:
    async with Client(mcp, mode=mode) as client:
        assert ENABLE not in await _names(client)
        result = await client.call_tool(ENABLE, {"params": {"toolsets": ["bus"]}})
        disabled = await client.call_tool(BUS_QUERY, {"params": {"action": "list"}})

    error = json.loads(result.content[0].text)
    assert error["error_code"] == "TOOLSET_ENABLE_UNAVAILABLE"
    assert "CONTROLDESK_TOOLSETS" in error["recovery_hint"]
    assert mcp.toolsets == {CORE}
    assert json.loads(disabled.content[0].text)["next_tool"] is None


@pytest.mark.asyncio
async def test_subscribed_client_can_enable_a_toolset(core_only) -> None:
    async with (
        Client(mcp, mode="2026-07-28") as client,
        client.listen(tools_list_changed=True) as subscription,
    ):
        await _next_event(subscription)  # the enable tool is now listed
        before = await _names(client)
        assert ENABLE in before
        assert BUS_QUERY not in before

        disabled = json.loads((await client.call_tool(BUS_QUERY, {"params": {"action": "list"}})).content[0].text)
        assert disabled["error_code"] == "TOOLSET_DISABLED"
        assert disabled["next_tool"] == ENABLE

        result = await client.call_tool(ENABLE, {"params": {"toolsets": ["bus"]}})
        assert result.is_error is False
        body = json.loads(result.content[0].text)
        assert body["enabled_toolsets"] == ["core", "bus"]
        assert BUS_QUERY in body["added_tools"]
        assert not [name for name in body["added_tools"] if not name.startswith("controldesk_bus_")]

        await _next_event(subscription)
        assert BUS_QUERY in await _names(client)

        again = json.loads((await client.call_tool(ENABLE, {"params": {"toolsets": ["bus"]}})).content[0].text)
        assert again["added_tools"] == []

    assert mcp.can_enable_toolsets is False


@pytest.mark.asyncio
async def test_enabling_in_read_only_mode_adds_only_read_only_tools(core_only, monkeypatch) -> None:
    monkeypatch.setattr(mcp, "read_only", True)
    async with (
        Client(mcp, mode="2026-07-28") as client,
        client.listen(tools_list_changed=True) as subscription,
    ):
        await _next_event(subscription)
        body = json.loads((await client.call_tool(ENABLE, {"params": {"toolsets": ["bus"]}})).content[0].text)
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    assert body["added_tools"]
    assert all(tools[name].annotations.read_only_hint for name in body["added_tools"])


@pytest.mark.asyncio
@pytest.mark.parametrize("toolsets", [[], ["core"], ["can"], "bus"])
async def test_enable_rejects_unknown_or_empty_toolsets(toolsets, core_only) -> None:
    async with (
        Client(mcp, mode="2026-07-28") as client,
        client.listen(tools_list_changed=True) as subscription,
    ):
        await _next_event(subscription)
        result = await client.call_tool(ENABLE, {"params": {"toolsets": toolsets}})

    assert result.is_error is True
    assert json.loads(result.content[0].text)["error_code"] == "INVALID_ARGUMENT"
    assert mcp.toolsets == {CORE}
