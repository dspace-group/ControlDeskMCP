"""Generate or check the error-code catalogue table in docs/error-handling.md."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from controldesk_mcp.models.error_catalogue import ERROR_CODE_CATALOGUE

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "error-handling.md"
BEGIN_MARKER = "<!-- BEGIN GENERATED ERROR CODE CATALOGUE -->"
END_MARKER = "<!-- END GENERATED ERROR CODE CATALOGUE -->"


def render_catalogue_table() -> str:
    """Render the canonical code, category, retryability and summary table."""
    lines = [
        "| `error_code` | Category | Retryable | Summary |",
        "|---|---|:---:|---|",
    ]
    for error_code, definition in ERROR_CODE_CATALOGUE.items():
        categories = ", ".join(definition.categories)
        retryable = "Yes" if definition.retryable else "No"
        summary = definition.summary.replace("|", r"\|").replace("\n", " ")
        lines.append(f"| `{error_code}` | {categories} | {retryable} | {summary} |")
    return "\n".join(lines)


def render_document(source: str) -> str:
    """Return *source* with the generated table between its markers."""
    if source.count(BEGIN_MARKER) != 1 or source.count(END_MARKER) != 1:
        raise ValueError(f"{DOC.relative_to(ROOT)} must contain exactly one pair of catalogue markers")
    start = source.index(BEGIN_MARKER) + len(BEGIN_MARKER)
    end = source.index(END_MARKER)
    if end < start:
        raise ValueError("The error-catalogue markers are out of order")
    return f"{source[:start]}\n{render_catalogue_table()}\n{source[end:]}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Exit 1 if the generated table is stale.")
    arguments = parser.parse_args()

    original = DOC.read_text(encoding="utf-8")
    updated = render_document(original)
    if arguments.check:
        if original != updated:
            sys.stderr.write("docs/error-handling.md error catalogue is out of date.\n")
            sys.stderr.write("Run: python scripts/generate_error_code_docs.py\n")
            return 1
        sys.stdout.write("docs/error-handling.md error catalogue is up to date.\n")
        return 0

    DOC.write_text(updated, encoding="utf-8", newline="\n")
    sys.stdout.write(f"Updated {DOC.relative_to(ROOT)}.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
