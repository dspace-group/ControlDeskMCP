"""Every prompt renders, and the tool calls it describes would be accepted.

Prompt arguments arrive as strings (MCP), so each prompt is rendered with its
defaults and with every argument set to a valid string. In the rendered text,
each "`controldesk_x` with a='…', b='…'" clause may only name parameters the
tool accepts, and action values the tool knows (review audit 12.6, O5).
"""

from __future__ import annotations

import asyncio
import re
import typing
from typing import Any

import pytest
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS

import controldesk_mcp.server.registry  # noqa: F401  (registers all tools and prompts)
from controldesk_mcp.server.app import mcp

# A valid string for each typed prompt argument; any other argument gets a placeholder.
VALID_STRINGS = {bool: "true", int: "1", float: "10"}

# "`controldesk_x`" followed by the rest of its clause, up to a sentence or step end.
TOOL_CLAUSE = re.compile(r"`(controldesk_\w+)`((?:[^`\n.;]|\.\w)*)")
ARGUMENT = re.compile(r"\b(\w+)=")
ACTION = re.compile(r"\baction='(\w+)'")


def _prompts() -> list[Any]:
    return sorted(mcp._prompt_manager.list_prompts(), key=lambda prompt: prompt.name)


def _all_arguments(prompt: Any) -> dict[str, str]:
    hints = typing.get_type_hints(prompt.fn)
    return {
        argument.name: VALID_STRINGS.get(hints.get(argument.name), f"Example_{argument.name}")
        for argument in prompt.arguments or []
    }


async def _render(name: str, arguments: dict[str, str]) -> str:
    result = await mcp.get_prompt(name, arguments)
    return "\n".join(message.content.text for message in result.messages)


def _schema_names(schema: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Return every property name and every ``action`` value in a tool's input schema."""
    definitions = schema.get("$defs", {})
    properties: set[str] = set()
    actions: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        if "$ref" in node:
            walk(definitions[node["$ref"].rsplit("/", 1)[-1]])
        for name, prop in node.get("properties", {}).items():
            properties.add(name)
            if name == "action":
                actions.update(_literal_values(prop, definitions))
            walk(prop)
        for key in ("anyOf", "oneOf", "allOf", "items"):
            walk(node.get(key))

    walk(schema)
    return properties, actions


def _literal_values(prop: dict[str, Any], definitions: dict[str, Any]) -> set[str]:
    if "$ref" in prop:
        prop = definitions[prop["$ref"].rsplit("/", 1)[-1]]
    values = set(prop.get("enum", []))
    if "const" in prop:
        values.add(prop["const"])
    for alternative in prop.get("anyOf", []) + prop.get("oneOf", []):
        values |= _literal_values(alternative, definitions)
    return values


def _schemas() -> dict[str, tuple[set[str], set[str]]]:
    return {tool.name: _schema_names(tool.parameters) for tool in mcp._tool_manager.list_tools()}


@pytest.mark.parametrize("prompt", _prompts(), ids=lambda prompt: prompt.name)
def test_prompt_renders_with_defaults(prompt: Any) -> None:
    assert asyncio.run(_render(prompt.name, {})).strip()


@pytest.mark.parametrize("prompt", _prompts(), ids=lambda prompt: prompt.name)
def test_prompt_renders_with_every_argument(prompt: Any) -> None:
    arguments = _all_arguments(prompt)
    text = asyncio.run(_render(prompt.name, arguments))
    for value in arguments.values():
        if value.startswith("Example_"):
            assert value in text, f"{prompt.name} drops argument value {value}"


def test_typed_prompt_argument_rejects_a_non_value() -> None:
    with pytest.raises(MCPError, match="sample_time_ms") as error:
        asyncio.run(_render("run_measurement_workflow", {"sample_time_ms": "fast"}))
    assert error.value.code == INVALID_PARAMS


@pytest.mark.parametrize("prompt", _prompts(), ids=lambda prompt: prompt.name)
def test_prompt_tool_calls_use_real_parameters_and_actions(prompt: Any) -> None:
    schemas = _schemas()
    problems: list[str] = []
    for arguments in ({}, _all_arguments(prompt)):
        text = asyncio.run(_render(prompt.name, arguments))
        for match in TOOL_CLAUSE.finditer(text):
            tool, clause = match.groups()
            if tool not in schemas:
                continue  # unknown names are checked by test_tool_contract
            properties, actions = schemas[tool]
            for name in set(ARGUMENT.findall(clause)) - properties:
                problems.append(f"{tool} has no parameter {name!r}: {clause.strip()[:80]}")
            for action in set(ACTION.findall(clause)) - actions:
                problems.append(f"{tool} has no action {action!r}")
    assert not problems, "\n".join(sorted(set(problems)))
