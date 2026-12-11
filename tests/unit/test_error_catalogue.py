"""Tests for the authoritative error-code catalogue."""

from __future__ import annotations

from controldesk_mcp.models.error_catalogue import ERROR_CODE_CATALOGUE
from scripts.audit_error_codes import audit_error_codes


def test_catalogue_matches_code_producers() -> None:
    report = audit_error_codes()
    assert not report.errors, "\n".join(report.errors)


def test_retryable_errors_are_explicit_and_limited() -> None:
    retryable = {code for code, definition in ERROR_CODE_CATALOGUE.items() if definition.retryable}
    assert retryable == {"BRIDGE_OUT_OF_MEMORY", "COM_SERVER_FAULT"}


def test_catalogue_preserves_observed_category_variants() -> None:
    assert ERROR_CODE_CATALOGUE["BRIDGE_INVALID_ARGUMENT"].categories == ("OPERATION", "PRECONDITION")
    assert ERROR_CODE_CATALOGUE["EXPERIMENT_INACTIVE_CREATION_UNSUPPORTED"].categories == (
        "INPUT_VALIDATION",
        "PRECONDITION",
    )
