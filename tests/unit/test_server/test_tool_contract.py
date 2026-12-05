"""Description lint: tool descriptions, parameter descriptions and prompts as a model reads them.

Each rule is a check a small model needs to pass on the first call (review
finding 11.6). KNOWN_VIOLATIONS lists what was already there when a rule was
added. The test fails on a new violation, and also when a listed tool no
longer violates the rule, so the list can only shrink: remove the entry in the
change that fixes it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest

import controldesk_mcp.server.registry  # noqa: F401  (registers all tools and prompts)
from controldesk_mcp.config.toolsets import ALL_TOOLSETS
from controldesk_mcp.models.errors import NOT_TOOL_NAMES
from controldesk_mcp.server.app import mcp
from controldesk_mcp.server.server import TOOL_NAME_PREFIX

MIN_DESCRIPTION = 150
MAX_DESCRIPTION = 900
MAX_FIRST_SENTENCE = 160

NOISE = {
    "annotation text": re.compile(r"Hint\s*=|readOnly|destructiveHint|idempotentHint"),
    "uncertain wording": re.compile(r"\bmay vary\b"),
    "test anecdote": re.compile(r"\bin one\b.{0,60}\btest\b", re.IGNORECASE),
    "stale lazy-loading text": re.compile(r"Call this tool first|lazy[- ]load", re.IGNORECASE),
}
GENERIC_OPENING = re.compile(r"(Manages|Handles|Performs|Combined|Consolidated|Returns a catalogue)\b")
UNIT_PARAMETER = re.compile(r"(_ms|_seconds|_s|timeout)$")
UNIT_WORD = re.compile(r"\b(ms|milliseconds?|seconds?|s)\b")

# Violations present when each rule was added (2026-12-05). Shrink only.
KNOWN_VIOLATIONS: dict[str, frozenset[str]] = {
    "tool references": frozenset(
        {
            "controldesk_bus_filter_create",
            "controldesk_bus_filter_manage",
            "controldesk_bus_logger_admin_manage",
            "controldesk_bus_logger_configure",
            "controldesk_bus_logger_create",
            "controldesk_bus_logger_manage",
            "controldesk_bus_monitor_configure",
            "controldesk_bus_monitor_create",
            "controldesk_bus_monitor_load_data",
            "controldesk_bus_monitor_manage",
            "controldesk_bus_replay_admin_manage",
            "controldesk_bus_replay_configure",
            "controldesk_bus_replay_create",
            "controldesk_bus_replay_manage",
            "controldesk_calibration_manage",
            "controldesk_calibration_start",
            "controldesk_calibration_stop",
            "controldesk_ecu_diagnostics_link_setup",
            "controldesk_ecu_diagnostics_setup",
            "controldesk_instrument_list",
            "controldesk_instrument_manage",
            "controldesk_instrument_query",
            "controldesk_instrument_signal_manage",
            "controldesk_layout_list",
            "controldesk_layout_manage",
            "controldesk_layout_query",
            "controldesk_measurement_manage",
            "controldesk_measurement_query",
            "controldesk_measurement_start",
            "controldesk_measurement_stop",
            "controldesk_platform_admin_manage",
            "controldesk_platform_connect",
            "controldesk_platform_disconnect",
            "controldesk_platform_hardware_manage",
            "controldesk_platform_manage",
            "controldesk_project_experiment_io_manage",
            "controldesk_project_experiment_manage",
            "controldesk_project_manage",
            "controldesk_project_open",
            "controldesk_recorder_config_manage",
            "controldesk_recorder_main_manage",
            "controldesk_recorder_main_start",
            "controldesk_recorder_main_stop",
            "controldesk_recorder_signal_manage",
            "controldesk_tool_window_list",
            "controldesk_tool_window_manage",
            "controldesk_tool_window_query",
            "controldesk_tool_window_show",
            "controldesk_variable_description_manage",
        }
    ),
    "prompt references": frozenset(
        {
            "discover_variables",
            "ecu_diagnostics_link_configuration",
            "ecu_diagnostics_setup_workflow",
            "manage_instrument_workflow",
            "manage_layout_workflow",
            "read_write_variables",
        }
    ),
    "noise": frozenset(
        {
            "controldesk_bus_logger_query",
            "controldesk_bus_monitor_query",
            "controldesk_bus_replay_query",
            "controldesk_calibration_query",
            "controldesk_instrument_query",
            "controldesk_layout_query",
            "controldesk_measurement_query",
            "controldesk_measurement_start",
            "controldesk_platform_query",
            "controldesk_recorder_query",
            "controldesk_tool_window_query",
            "controldesk_variable_find",
        }
    ),
    "length": frozenset(
        {
            "controldesk_app_start_or_attach",
            "controldesk_calibration_start",
            "controldesk_ecu_diagnostics_link_manage",
            "controldesk_ecu_diagnostics_link_setup",
            "controldesk_ecu_diagnostics_setup",
            "controldesk_instrument_list",
            "controldesk_instrument_manage",
            "controldesk_instrument_signal_manage",
            "controldesk_measurement_start",
            "controldesk_platform_connect",
            "controldesk_platform_manage",
            "controldesk_recorder_main_start",
            "controldesk_variable_find",
            "controldesk_variable_write",
        }
    ),
    "first sentence": frozenset(
        {
            "controldesk_app_window_manage",
            "controldesk_bus_filter_manage",
            "controldesk_bus_logger_admin_manage",
            "controldesk_bus_logger_manage",
            "controldesk_bus_monitor_manage",
            "controldesk_bus_replay_admin_manage",
            "controldesk_bus_replay_manage",
            "controldesk_calibration_manage",
            "controldesk_calibration_page_manage",
            "controldesk_ecu_diagnostics_db_manage",
            "controldesk_ecu_diagnostics_link_manage",
            "controldesk_ecu_diagnostics_link_setup",
            "controldesk_ecu_diagnostics_vehicle_manage",
            "controldesk_instrument_manage",
            "controldesk_layout_io_manage",
            "controldesk_layout_manage",
            "controldesk_measurement_data_logger_manage",
            "controldesk_measurement_manage",
            "controldesk_measurement_raster_manage",
            "controldesk_measurement_recording_manage",
            "controldesk_measurement_trigger_manage",
            "controldesk_platform_admin_manage",
            "controldesk_platform_hardware_manage",
            "controldesk_platform_manage",
            "controldesk_project_backup_manage",
            "controldesk_project_experiment_io_manage",
            "controldesk_project_experiment_manage",
            "controldesk_project_manage",
            "controldesk_project_root_manage",
            "controldesk_proposed_calibration_manage",
            "controldesk_recorder_config_manage",
            "controldesk_recorder_main_manage",
            "controldesk_recorder_signal_manage",
            "controldesk_tool_window_manage",
            "controldesk_variable_description_manage",
        }
    ),
}


# ── Collection ────────────────────────────────────────────────────────────────


async def _tools() -> list[Any]:
    original = mcp.toolsets
    mcp.toolsets = ALL_TOOLSETS
    try:
        return await mcp.list_tools()
    finally:
        mcp.toolsets = original


def _tool_names() -> set[str]:
    return {tool.name for tool in mcp._tool_manager.list_tools()}


def _parameter_descriptions(tool: Any) -> Iterator[tuple[str, str, dict[str, Any]]]:
    schema = tool.input_schema
    for owner in [schema, *schema.get("$defs", {}).values()]:
        for name, prop in owner.get("properties", {}).items():
            yield name, prop.get("description") or "", prop


def _texts(tool: Any) -> Iterator[str]:
    yield tool.description or ""
    for _, description, _ in _parameter_descriptions(tool):
        yield description


async def _prompt_texts() -> dict[str, str]:
    """Render every prompt with placeholder arguments; prompts that fail are covered by the prompt tests."""
    texts: dict[str, str] = {}
    for prompt in await mcp.list_prompts():
        arguments = {argument.name: "Example" for argument in prompt.arguments or [] if argument.required}
        try:
            result = await mcp.get_prompt(prompt.name, arguments)
        except Exception:  # noqa: BLE001 - rendering is tested in tests/unit/test_prompts
            continue
        texts[prompt.name] = (
            "\n".join(getattr(message.content, "text", "") for message in result.messages)
            + "\n"
            + (prompt.description or "")
        )
    return texts


def _reference_problems(text: str, names: set[str]) -> list[str]:
    """Tool references that are not the full registered name, or are written as calls."""
    problems = []
    for match in re.finditer(r"\bcontroldesk_[a-z0-9_]+", text):
        if match.group(0) not in names and match.group(0) not in NOT_TOOL_NAMES:
            problems.append(f"unknown tool {match.group(0)!r}")
    for short in sorted({name.removeprefix(TOOL_NAME_PREFIX) for name in names}):
        if re.search(rf"(?<![a-z0-9_]){re.escape(short)}\b", text):
            problems.append(f"{short!r} without the {TOOL_NAME_PREFIX!r} prefix")
    for match in re.finditer(r"\b([a-z][a-z0-9_]*)\(", text):
        if match.group(1) in names or TOOL_NAME_PREFIX + match.group(1) in names:
            problems.append(f"call syntax {match.group(1)}(...); write the name, then 'with action=...'")
    return problems


def _check(rule: str, found: dict[str, list[str]]) -> None:
    known = KNOWN_VIOLATIONS.get(rule, frozenset())
    new = {name: problems for name, problems in found.items() if name not in known}
    fixed = sorted(known - set(found))
    assert not new, f"{rule}: new violations:\n" + "\n".join(f"  {n}: {p}" for n, p in sorted(new.items()))
    assert not fixed, f"{rule}: fixed, remove from KNOWN_VIOLATIONS: {fixed}"


# ── Rules ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_tool_references_use_full_names() -> None:
    names = _tool_names()
    found = {}
    for tool in await _tools():
        problems = [p for text in _texts(tool) for p in _reference_problems(text, names)]
        if problems:
            found[tool.name] = sorted(set(problems))
    _check("tool references", found)


@pytest.mark.asyncio
async def test_prompt_references_use_full_names() -> None:
    names = _tool_names()
    found = {}
    for prompt, text in (await _prompt_texts()).items():
        problems = _reference_problems(text, names)
        if problems:
            found[prompt] = sorted(set(problems))
    _check("prompt references", found)


@pytest.mark.asyncio
async def test_descriptions_carry_no_noise() -> None:
    found = {}
    for tool in await _tools():
        problems = [label for label, pattern in NOISE.items() for text in _texts(tool) if pattern.search(text)]
        if problems:
            found[tool.name] = sorted(set(problems))
    _check("noise", found)


@pytest.mark.asyncio
async def test_description_length() -> None:
    found = {}
    for tool in await _tools():
        length = len(tool.description or "")
        if not MIN_DESCRIPTION <= length <= MAX_DESCRIPTION:
            found[tool.name] = [f"{length} characters, expected {MIN_DESCRIPTION}-{MAX_DESCRIPTION}"]
    _check("length", found)


@pytest.mark.asyncio
async def test_first_sentence_is_short_and_specific() -> None:
    found = {}
    for tool in await _tools():
        description = tool.description or ""
        first = re.split(r"(?<=[.!?])\s", description, maxsplit=1)[0]
        problems = []
        if len(first) >= MAX_FIRST_SENTENCE:
            problems.append(f"first sentence is {len(first)} characters")
        if GENERIC_OPENING.match(description):
            problems.append(f"generic opening {description.split()[0]!r}")
        if problems:
            found[tool.name] = problems
    _check("first sentence", found)


@pytest.mark.asyncio
async def test_every_action_is_documented() -> None:
    found = {}
    for tool in await _tools():
        description = tool.description or ""
        for name, parameter_description, prop in _parameter_descriptions(tool):
            if name != "action":
                continue
            enum = prop.get("enum")
            if enum is None and "$ref" in prop:
                enum = tool.input_schema["$defs"][prop["$ref"].rsplit("/", 1)[-1]].get("enum")
            missing = [value for value in enum or [] if value not in description + parameter_description]
            if missing:
                found[tool.name] = [f"actions not described: {missing}"]
    _check("actions", found)


@pytest.mark.asyncio
async def test_time_parameters_state_a_unit() -> None:
    found = {}
    for tool in await _tools():
        missing = [
            name
            for name, description, _ in _parameter_descriptions(tool)
            if UNIT_PARAMETER.search(name) and not UNIT_WORD.search(description)
        ]
        if missing:
            found[tool.name] = [f"no unit: {missing}"]
    _check("units", found)


def test_known_violations_name_real_tools_and_prompts() -> None:
    import asyncio  # noqa: PLC0415

    prompts = {prompt.name for prompt in asyncio.run(mcp.list_prompts())}
    known = {name for names in KNOWN_VIOLATIONS.values() for name in names}
    assert known <= _tool_names() | prompts
