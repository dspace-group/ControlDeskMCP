"""Tests for the authoritative error-code catalogue."""

from __future__ import annotations

from controldesk_mcp.models.error_catalogue import (
    ERROR_CODE_CATALOGUE,
    ERROR_CODE_GROUPS,
    expand_error_code_declaration,
)
from scripts.audit_error_codes import audit_error_codes


def test_catalogue_matches_code_producers() -> None:
    report = audit_error_codes()
    assert not report.errors, "\n".join(report.errors)


def test_retryable_errors_are_explicit_and_limited() -> None:
    retryable = {code for code, definition in ERROR_CODE_CATALOGUE.items() if definition.retryable}
    assert retryable == {"BRIDGE_OUT_OF_MEMORY", "COM_BUSY", "COM_SERVER_FAULT"}


def test_catalogue_preserves_observed_category_variants() -> None:
    assert ERROR_CODE_CATALOGUE["BRIDGE_INVALID_ARGUMENT"].categories == ("OPERATION", "PRECONDITION")
    assert ERROR_CODE_CATALOGUE["EXPERIMENT_INACTIVE_CREATION_UNSUPPORTED"].categories == (
        "INPUT_VALIDATION",
        "PRECONDITION",
    )


def test_expansion_lists_each_code_once_under_its_first_source() -> None:
    declaration = {
        "groups": ["connection"],
        "actions": {"run": {"groups": ["request"], "codes": ["COM_TIMEOUT", "MISSING_PARAM"]}},
    }

    (entries,) = expand_error_code_declaration(declaration).values()

    assert [(entry["code"], entry["source"]) for entry in entries[:3]] == [
        ("COM_TIMEOUT", "action"),
        ("MISSING_PARAM", "action"),
        ("INVALID_ARGUMENT", "request"),
    ]
    assert [entry["code"] for entry in entries].count("COM_TIMEOUT") == 1
    assert len(entries) == 2 + 1 + len(ERROR_CODE_GROUPS["connection"]) - 1
