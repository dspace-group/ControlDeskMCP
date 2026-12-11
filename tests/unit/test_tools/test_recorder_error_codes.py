"""Recorder error-code declaration contracts."""

from __future__ import annotations

from dataclasses import replace

from controldesk_mcp.tools.recorder.error_codes import (
    RECORDER_ERROR_DECLARATIONS,
    RECORDER_TOOL_ACTIONS,
    ActionErrorDeclaration,
    ToolErrorDeclaration,
    error_code_declaration_metadata,
    inline_error_code_declaration_metadata,
    validate_error_code_declarations,
)


def test_recorder_declarations_cover_every_expected_action() -> None:
    assert validate_error_code_declarations() == []


def test_unknown_recorder_action_is_rejected() -> None:
    declarations = dict(RECORDER_ERROR_DECLARATIONS)
    tool_name = "controldesk_recorder_query"
    declarations[tool_name] = replace(
        declarations[tool_name],
        actions={**declarations[tool_name].actions, "unknown": ActionErrorDeclaration()},
    )
    problems = validate_error_code_declarations(declarations, RECORDER_TOOL_ACTIONS)
    assert f"{tool_name}: unknown action 'unknown'" in problems


def test_missing_recorder_action_is_rejected() -> None:
    declarations = dict(RECORDER_ERROR_DECLARATIONS)
    tool_name = "controldesk_recorder_query"
    declarations[tool_name] = replace(
        declarations[tool_name],
        actions={
            action: declaration
            for action, declaration in declarations[tool_name].actions.items()
            if action != "get_state"
        },
    )
    problems = validate_error_code_declarations(declarations, RECORDER_TOOL_ACTIONS)
    assert f"{tool_name}: missing declaration for action 'get_state'" in problems


def test_unknown_error_code_and_group_are_rejected() -> None:
    declarations = dict(RECORDER_ERROR_DECLARATIONS)
    tool_name = "controldesk_recorder_main_start"
    declarations[tool_name] = ToolErrorDeclaration(
        groups=("not_a_group",),
        actions={"default": ActionErrorDeclaration(codes=("NOT_A_CODE",))},
    )
    problems = validate_error_code_declarations(declarations, RECORDER_TOOL_ACTIONS)
    assert f"{tool_name}: unknown error-code group 'not_a_group'" in problems
    assert f"{tool_name}: unknown error code 'NOT_A_CODE'" in problems


def test_inline_metadata_expands_group_and_code_definitions() -> None:
    tool_name = "controldesk_recorder_main_start"
    referenced = error_code_declaration_metadata(tool_name)
    inline = inline_error_code_declaration_metadata(tool_name)

    assert referenced["catalogue_resource_uri"] == "controldesk://server/error-catalogue"
    assert "catalogue_resource_uri" not in inline
    assert "TOOL_OUTCOME_UNKNOWN" in inline["groups"]["mutation"]
    assert inline["codes"]["RECORDER_ALREADY_STARTED"]["summary"] == "Recorder already started."
    assert inline["actions"]["default"]["codes"] == list(
        RECORDER_ERROR_DECLARATIONS[tool_name].actions["default"].codes
    )
