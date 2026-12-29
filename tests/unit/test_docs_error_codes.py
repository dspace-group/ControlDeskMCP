"""Error-code documentation remains complete and its generated catalogue current.

The error-code tables had drifted into codes that never existed (``CD_*``)
and retryable flags the code had changed. These tests keep the tables honest:

1. the generated table exactly matches the authoritative catalogue;
2. every code in a table's error-code column appears in the registry;
3. every HRESULT-mapped code and every server-level code is documented;
4. the Retryable column agrees with the HRESULT table in ``hresult.py``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from controldesk_mcp.com_bridge.error_handling.hresult import _HRESULT_MAP
from controldesk_mcp.models.error_catalogue import ERROR_CODE_CATALOGUE
from scripts.generate_error_code_docs import (
    BEGIN_MARKER,
    END_MARKER,
    render_catalogue_table,
)

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "error-handling.md"

SERVER_CODES = {
    "INVALID_ARGUMENT",
    "TOOLSET_DISABLED",
    "READ_ONLY_MODE",
    "TOOLSET_ENABLE_UNAVAILABLE",
    "TOOL_OUTCOME_UNKNOWN",
}
# Codes the classifier produces outside the HRESULT table.
CLASSIFIER_CODES = {
    "DEVICE_NOT_ONLINE",
    "COM_DISCONNECTED",
    "COM_DISPATCH_ERROR",
    "COM_SERVER_EXEC_FAILED",
    "BRIDGE_UNKNOWN",
    "COM_TIMEOUT",
    "COM_BUSY",
}

CODE = re.compile(r"^`([A-Z][A-Z0-9_]+)`$")


def _table_rows() -> list[tuple[str, dict[str, str]]]:
    """Return (code, row) for every row of a table whose header has an error-code column."""
    rows: list[tuple[str, dict[str, str]]] = []
    header: list[str] | None = None
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            header = None
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if set("".join(cells)) <= set("-: "):
            continue  # separator row
        row = dict(zip(header, cells, strict=False))
        column = next((name for name in header if name in ("`error_code`", "Error Code")), None)
        if column and (match := CODE.match(row.get(column, ""))):
            rows.append((match.group(1), row))
    return rows


def test_generated_catalogue_matches_registry() -> None:
    text = DOC.read_text(encoding="utf-8")
    start = text.index(BEGIN_MARKER) + len(BEGIN_MARKER)
    end = text.index(END_MARKER)
    assert text[start:end].strip() == render_catalogue_table()
    assert {code for code, _ in _table_rows()} >= set(ERROR_CODE_CATALOGUE)


def test_documented_codes_are_registered() -> None:
    documented = {code for code, _ in _table_rows()}
    assert documented, "no error-code tables found in docs/error-handling.md"
    missing = sorted(documented - set(ERROR_CODE_CATALOGUE))
    assert not missing, f"docs/error-handling.md lists unregistered error codes: {missing}"


@pytest.mark.parametrize(
    "code", sorted({entry[0] for entry in _HRESULT_MAP.values()} | SERVER_CODES | CLASSIFIER_CODES)
)
def test_code_is_documented(code: str) -> None:
    assert code in {documented for documented, _ in _table_rows()}, f"{code} is missing from docs/error-handling.md"


def test_retryable_column_matches_the_hresult_table() -> None:
    retryable_by_code: dict[str, set[bool]] = {}
    for code, _cls, retryable, _hint in _HRESULT_MAP.values():
        retryable_by_code.setdefault(code, set()).add(retryable)
    problems = []
    for code, row in _table_rows():
        if code not in retryable_by_code or "Retryable" not in row:
            continue
        documented = row["Retryable"] == "Yes"
        if retryable_by_code[code] != {documented}:
            problems.append(f"{code}: documented {row['Retryable']}, mapped {sorted(retryable_by_code[code])}")
    assert not problems, "\n".join(problems)
