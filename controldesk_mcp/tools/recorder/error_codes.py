"""Recorder tool/action error-code declarations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Mapping

from controldesk_mcp.models.error_catalogue import ERROR_CODE_CATALOGUE, ERROR_CODE_CATALOGUE_URI, ERROR_CODE_GROUPS


@dataclass(frozen=True)
class ActionErrorDeclaration:
    """Error groups and specific codes for one recorder action."""

    groups: tuple[str, ...] = ()
    codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ToolErrorDeclaration:
    """Shared groups and action-specific errors for one tool."""

    groups: tuple[str, ...]
    actions: Mapping[str, ActionErrorDeclaration]


_COMMON_GROUPS: Final[tuple[str, ...]] = ("request", "tool_access", "connection", "bridge", "system")
_MUTATING_GROUPS: Final[tuple[str, ...]] = (*_COMMON_GROUPS, "mutation")

RECORDER_TOOL_ACTIONS: Final[dict[str, frozenset[str]]] = {
    "controldesk_recorder_main_start": frozenset({"default"}),
    "controldesk_recorder_main_stop": frozenset({"default"}),
    "controldesk_recorder_main_manage": frozenset({"configure", "invoke_trigger"}),
    "controldesk_recorder_query": frozenset({"get_state", "get_config", "get_condition"}),
    "controldesk_recorder_signal_manage": frozenset({"add_signal", "remove_signal", "list_signals"}),
    "controldesk_recorder_config_manage": frozenset({"export", "import_signals"}),
}

RECORDER_ERROR_DECLARATIONS: Final[dict[str, ToolErrorDeclaration]] = {
    "controldesk_recorder_main_start": ToolErrorDeclaration(
        groups=_MUTATING_GROUPS,
        actions={
            "default": ActionErrorDeclaration(
                codes=(
                    "BRIDGE_NO_EXPERIMENT",
                    "BRIDGE_NO_PROJECT",
                    "RECORDER_ALREADY_STARTED",
                    "RECORDER_OPERATION_OUTCOME_UNKNOWN",
                    "RECORDER_START_REFUSED",
                    "RECORDER_STATE_UNKNOWN",
                )
            )
        },
    ),
    "controldesk_recorder_main_stop": ToolErrorDeclaration(
        groups=_MUTATING_GROUPS,
        actions={
            "default": ActionErrorDeclaration(
                codes=(
                    "BRIDGE_NO_EXPERIMENT",
                    "BRIDGE_NO_PROJECT",
                    "RECORDER_NOT_STARTED",
                    "RECORDER_OPERATION_OUTCOME_UNKNOWN",
                    "RECORDER_STATE_UNKNOWN",
                )
            )
        },
    ),
    "controldesk_recorder_main_manage": ToolErrorDeclaration(
        groups=_MUTATING_GROUPS,
        actions={
            "configure": ActionErrorDeclaration(
                codes=(
                    "BRIDGE_NO_EXPERIMENT",
                    "BRIDGE_NO_PROJECT",
                    "MISSING_PARAM",
                    "RECORDER_CONFIGURE_OUTCOME_UNKNOWN",
                )
            ),
            "invoke_trigger": ActionErrorDeclaration(
                codes=(
                    "BRIDGE_NO_EXPERIMENT",
                    "BRIDGE_NO_PROJECT",
                    "RECORDER_NOT_WAITING_FOR_TRIGGER",
                    "RECORDER_OPERATION_OUTCOME_UNKNOWN",
                    "RECORDER_STATE_UNKNOWN",
                )
            ),
        },
    ),
    "controldesk_recorder_query": ToolErrorDeclaration(
        groups=_COMMON_GROUPS,
        actions={
            "get_state": ActionErrorDeclaration(
                codes=("BRIDGE_NO_EXPERIMENT", "BRIDGE_NO_PROJECT", "RECORDER_STATE_UNKNOWN")
            ),
            "get_config": ActionErrorDeclaration(codes=("BRIDGE_NO_EXPERIMENT", "BRIDGE_NO_PROJECT")),
            "get_condition": ActionErrorDeclaration(codes=("BRIDGE_NO_EXPERIMENT", "BRIDGE_NO_PROJECT")),
        },
    ),
    "controldesk_recorder_signal_manage": ToolErrorDeclaration(
        groups=_MUTATING_GROUPS,
        actions={
            "add_signal": ActionErrorDeclaration(codes=("BRIDGE_NO_EXPERIMENT", "BRIDGE_NO_PROJECT", "MISSING_PARAM")),
            "remove_signal": ActionErrorDeclaration(
                codes=("BRIDGE_NO_EXPERIMENT", "BRIDGE_NO_PROJECT", "MISSING_PARAM")
            ),
            "list_signals": ActionErrorDeclaration(codes=("BRIDGE_NO_EXPERIMENT", "BRIDGE_NO_PROJECT")),
        },
    ),
    "controldesk_recorder_config_manage": ToolErrorDeclaration(
        groups=_MUTATING_GROUPS,
        actions={
            "export": ActionErrorDeclaration(codes=("BRIDGE_NO_EXPERIMENT", "BRIDGE_NO_PROJECT", "MISSING_PARAM")),
            "import_signals": ActionErrorDeclaration(
                codes=("BRIDGE_NO_EXPERIMENT", "BRIDGE_NO_PROJECT", "MISSING_PARAM")
            ),
        },
    ),
}


def validate_error_code_declarations(
    declarations: Mapping[str, ToolErrorDeclaration] = RECORDER_ERROR_DECLARATIONS,
    expected_actions: Mapping[str, frozenset[str]] = RECORDER_TOOL_ACTIONS,
) -> list[str]:
    """Return missing, unknown, or invalid recorder declarations."""
    problems: list[str] = []
    for group, codes in ERROR_CODE_GROUPS.items():
        for code in sorted(set(codes) - set(ERROR_CODE_CATALOGUE)):
            problems.append(f"error-code group {group!r}: unknown error code {code!r}")

    for tool_name in sorted(set(expected_actions) - set(declarations)):
        problems.append(f"{tool_name}: missing error-code declaration")
    for tool_name in sorted(set(declarations) - set(expected_actions)):
        problems.append(f"{tool_name}: declaration does not match an opted-in recorder tool")

    for tool_name, expected in expected_actions.items():
        declaration = declarations.get(tool_name)
        if declaration is None:
            continue
        declared_actions = set(declaration.actions)
        for action in sorted(expected - declared_actions):
            problems.append(f"{tool_name}: missing declaration for action {action!r}")
        for action in sorted(declared_actions - expected):
            problems.append(f"{tool_name}: unknown action {action!r}")

        group_refs = set(declaration.groups)
        for action in declaration.actions.values():
            group_refs.update(action.groups)
        for group in sorted(group_refs - set(ERROR_CODE_GROUPS)):
            problems.append(f"{tool_name}: unknown error-code group {group!r}")

        declared_codes = {code for action in declaration.actions.values() for code in action.codes}
        for code in sorted(declared_codes - set(ERROR_CODE_CATALOGUE)):
            problems.append(f"{tool_name}: unknown error code {code!r}")

    return problems


def error_code_declaration_metadata(tool_name: str) -> dict[str, object]:
    """Return the compact group-reference declaration for a recorder tool."""
    declaration = RECORDER_ERROR_DECLARATIONS[tool_name]
    return {
        "catalogue_resource_uri": ERROR_CODE_CATALOGUE_URI,
        "groups": list(declaration.groups),
        "actions": {
            action: {"groups": list(definition.groups), "codes": list(definition.codes)}
            for action, definition in declaration.actions.items()
        },
    }


def inline_error_code_declaration_metadata(tool_name: str) -> dict[str, object]:
    """Return a self-contained alternative to the resource-reference metadata."""
    declaration = RECORDER_ERROR_DECLARATIONS[tool_name]
    actions = {
        action: {"groups": list(definition.groups), "codes": list(definition.codes)}
        for action, definition in declaration.actions.items()
    }
    group_names = set(declaration.groups)
    codes = {code for action in declaration.actions.values() for code in action.codes}
    for action in declaration.actions.values():
        group_names.update(action.groups)
    for group in group_names:
        codes.update(ERROR_CODE_GROUPS[group])

    return {
        "groups": {group: list(ERROR_CODE_GROUPS[group]) for group in sorted(group_names)},
        "codes": {
            code: {
                "categories": list(ERROR_CODE_CATALOGUE[code].categories),
                "retryable": ERROR_CODE_CATALOGUE[code].retryable,
                "summary": ERROR_CODE_CATALOGUE[code].summary,
            }
            for code in sorted(codes)
        },
        "actions": actions,
    }
