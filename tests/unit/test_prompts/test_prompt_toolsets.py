"""Prompts follow the toolsets: a prompt for a disabled module is not listed or rendered (O11)."""

from __future__ import annotations

import asyncio
import re
import typing

import anyio
import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS

import controldesk_mcp.server.registry  # noqa: F401  (registers all tools and prompts)
from controldesk_mcp.config.toolsets import ALL_TOOLSETS, CORE, PROMPT_TOOLSETS, prompt_toolset, toolset_of
from controldesk_mcp.server.app import mcp

TOOL_NAME = re.compile(r"controldesk_\w+")
VALID_STRINGS = {bool: "true", int: "1", float: "10"}


def _prompt_names() -> list[str]:
    return sorted(prompt.name for prompt in mcp._prompt_manager.list_prompts())


def _named_toolsets(name: str) -> set[str]:
    """Toolsets of the tools a prompt names, rendered with defaults and with every argument."""
    prompt = mcp._prompt_manager.get_prompt(name)
    hints = typing.get_type_hints(prompt.fn)
    every = {argument.name: VALID_STRINGS.get(hints.get(argument.name), "x") for argument in prompt.arguments or []}
    tools = {tool.name: toolset_of(tool.meta) for tool in mcp._tool_manager.list_tools()}
    found: set[str] = set()
    for arguments in ({}, every):
        result = asyncio.run(prompt.render(arguments, None))
        text = "\n".join(message.content.text for message in result)
        found |= {tools[match] for match in TOOL_NAME.findall(text) if match in tools}
    return found


def test_prompt_toolsets_name_registered_prompts_and_licensed_toolsets() -> None:
    assert set(PROMPT_TOOLSETS) <= set(_prompt_names())
    assert set(PROMPT_TOOLSETS.values()) <= ALL_TOOLSETS - {CORE}


@pytest.mark.parametrize("name", _prompt_names())
def test_prompt_names_only_tools_of_its_toolset(name: str) -> None:
    toolset = prompt_toolset(name)
    named = _named_toolsets(name)
    assert named <= {CORE, toolset}, f"{name} is '{toolset}' but names tools of {sorted(named - {CORE, toolset})}"
    if toolset != CORE:
        assert toolset in named


@pytest.fixture
def core_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp, "toolsets", frozenset({CORE}))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_disabled_toolset_prompts_are_not_listed_or_rendered(mode: str, core_only) -> None:
    async with Client(mcp, mode=mode) as client:
        listed = {prompt.name for prompt in (await client.list_prompts()).prompts}
        core_prompt = await client.get_prompt("start_automation_session", {})
        with pytest.raises(MCPError, match="'bus' toolset .*CONTROLDESK_TOOLSETS"):
            await client.get_prompt("configure_bus_logging", {})

    assert listed == set(_prompt_names()) - set(PROMPT_TOOLSETS)
    assert core_prompt.messages
    assert {prompt.name for prompt in mcp.listed_prompts()} == listed


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
async def test_prompt_errors_reach_the_client_as_invalid_params(mode: str, core_only) -> None:
    async with Client(mcp, mode=mode) as client:
        with pytest.raises(MCPError, match="Unknown prompt: no_such_prompt") as unknown:
            await client.get_prompt("no_such_prompt", {})
        with pytest.raises(MCPError, match="fullscreen") as invalid:
            await client.get_prompt("manage_application_window", {"fullscreen": "sometimes"})

    assert unknown.value.code == invalid.value.code == INVALID_PARAMS


@pytest.mark.asyncio
async def test_enabling_a_toolset_lists_its_prompts_and_says_so(core_only) -> None:
    async with (
        Client(mcp, mode="2026-07-28") as client,
        client.listen(tools_list_changed=True, prompts_list_changed=True) as subscription,
    ):
        with anyio.fail_after(2):
            await anext(subscription)  # the enable tool is now listed
        await client.call_tool("controldesk_toolset_enable", {"params": {"toolsets": ["bus"]}})
        with anyio.fail_after(2):
            events = {type(await anext(subscription)).__name__ for _ in range(2)}
        listed = {prompt.name for prompt in (await client.list_prompts()).prompts}

    assert events == {"ToolsListChanged", "PromptsListChanged"}
    assert {name for name, toolset in PROMPT_TOOLSETS.items() if toolset == "bus"} <= listed
    assert "run_calibration_workflow" not in listed
